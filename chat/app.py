"""ops-chat: the application on top of the platform's two doors.

- Keycloak sign-in (OIDC). The user's token opens the LLM door (model `auto` or a pinned tier) and the MCP gateway.
- Connections: MCP servers registered per user (the platform gateway is always there, under the user's own token;
  more Streamable-HTTP servers can be added), tools toggled per server; models discovered from the door's /v1/models.
- Conversations and messages persist in Postgres; every assistant message keeps its "under the hood" meta
  (guard verdicts, routing decision, tier, tokens, cost, latency, tool trail).
- /api/chat streams step events (guard → routing → tool call → tool result → answer) so the UI is live even though
  the model call itself is non-streaming (the response guard can only mask a complete answer).
"""
from __future__ import annotations

import asyncio
import base64
import json
import os
import time
import uuid
from typing import Any, AsyncIterator

import httpx
import psycopg
from authlib.integrations.starlette_client import OAuth
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from psycopg.rows import dict_row
from starlette.middleware.sessions import SessionMiddleware

ISSUER = os.environ["ISSUER"]
CLIENT_ID = os.environ.get("CLIENT_ID", "ops-chat")
CLIENT_SECRET = os.environ["CLIENT_SECRET"]
PUBLIC_URL = os.environ.get("PUBLIC_URL", "http://localhost:8090")
LLM_URL = os.environ.get("LLM_URL", "http://llm-gateway.llm.svc.cluster.local:4000/v1")
MCP_URL = os.environ.get("MCP_URL", "http://agentgateway.mcp.svc.cluster.local:3000/mcp")
MCP_PUBLIC_URL = os.environ.get("MCP_PUBLIC_URL", MCP_URL)
LLM_PUBLIC_URL = os.environ.get("LLM_PUBLIC_URL", LLM_URL)
PRESIDIO_URL = os.environ.get("PRESIDIO_URL", "http://presidio-guard.llm.svc.cluster.local:8000")
NEMO_URL = os.environ.get("NEMO_URL", "http://nemo-guard.llm.svc.cluster.local:8000")
DSN = os.environ["MCP_DSN"]
MAX_TOOL_ROUNDS = 6
PRICES = {"gemini-3.5-flash-lite": (0.10, 0.40), "gemini-3.5-flash": (0.30, 2.50), "gemini-3.8-flash": (0.50, 3.00)}
SYSTEM = ("You are the operations assistant of a small platform team. Tools reach the operations database, the Kubernetes "
          "cluster, the Google Cloud project and GitHub through an MCP gateway under the user's own identity. Use tools only when the "
          "question is about live platform state (pods, deployments, database rows, project resources, commits); writing tasks such "
          "as drafting an e-mail or a reply are answered directly, without tools. Placeholders like <PERSON> or <EMAIL_ADDRESS> are "
          "masked personal data: keep them as they are and never look them up. If a tool answers APPROVAL REQUIRED, tell the user the request "
          "id and that an admin must approve it in the console; do not retry. Answer in Markdown, concise, with code blocks for "
          "commands and identifiers.")

app = FastAPI(title="ops-chat")
app.add_middleware(SessionMiddleware, secret_key=os.environ["SESSION_SECRET"], https_only=PUBLIC_URL.startswith("https"), same_site="lax")
STATIC = os.path.join(os.path.dirname(os.path.abspath(__file__)), os.environ.get("STATIC_DIR", "static"))  # the built React UI (web/ -> Vite)
if os.path.isdir(os.path.join(STATIC, "assets")):
    app.mount("/assets", StaticFiles(directory=os.path.join(STATIC, "assets")), name="assets")
oauth = OAuth()
oauth.register("keycloak", client_id=CLIENT_ID, client_secret=CLIENT_SECRET, server_metadata_url=f"{ISSUER}/.well-known/openid-configuration",
               client_kwargs={"scope": "openid profile email"})


def db():
    return psycopg.connect(DSN, row_factory=dict_row, autocommit=True)


# ---------------------------------------------------------------------------
# MCP client (Streamable HTTP, JSON-RPC)
# ---------------------------------------------------------------------------
class MCP:
    def __init__(self, url: str, token: str | None):
        self.url, self.sid, self._id = url, None, 0
        headers = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json", "MCP-Protocol-Version": "2025-06-18"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        self.http = httpx.Client(timeout=httpx.Timeout(60, read=120), headers=headers)

    def _post(self, payload: dict[str, Any]) -> dict[str, Any] | None:
        h = {"Mcp-Session-Id": self.sid} if self.sid else {}
        r = self.http.post(self.url, json=payload, headers=h)
        if r.status_code >= 400:
            raise HTTPException(502, f"MCP {r.status_code}: {r.text[:200]}")
        if "mcp-session-id" in r.headers:
            self.sid = r.headers["mcp-session-id"]
        if r.status_code == 202 or not r.content:
            return None
        if r.headers.get("content-type", "").startswith("text/event-stream"):
            for line in r.text.splitlines():
                if line.startswith("data:"):
                    try:
                        msg = json.loads(line[5:].strip())
                    except Exception:
                        continue
                    if msg.get("id") == payload.get("id") and ("result" in msg or "error" in msg):
                        return msg
            raise HTTPException(502, "no MCP response in stream")
        return r.json()

    def rpc(self, method: str, params: dict[str, Any] | None = None) -> Any:
        self._id += 1
        msg = self._post({"jsonrpc": "2.0", "id": self._id, "method": method, "params": params or {}})
        if msg and "error" in msg:
            raise HTTPException(502, json.dumps(msg["error"])[:200])
        return msg["result"] if msg else None

    def __enter__(self):
        self.rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "ops-chat", "version": "2.0"}})
        self._post({"jsonrpc": "2.0", "method": "notifications/initialized"})
        return self

    def __exit__(self, *a):
        try:
            if self.sid:
                self.http.delete(self.url, headers={"Mcp-Session-Id": self.sid})
        finally:
            self.http.close()

    def tools(self) -> list[dict[str, Any]]:
        return self.rpc("tools/list").get("tools", [])

    def call(self, name: str, args: dict[str, Any]) -> str:
        res = self.rpc("tools/call", {"name": name, "arguments": args})
        return "\n".join(c.get("text", "") for c in res.get("content", []) if isinstance(c, dict))


# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------
def user_of(request: Request) -> dict[str, Any] | None:
    return request.session.get("user")


def require(request: Request) -> dict[str, Any]:
    u = user_of(request)
    if not u:
        raise HTTPException(401, "sign in")
    if time.time() > u.get("expires_at", 0) - 30 and u.get("refresh_token"):
        r = httpx.post(f"{ISSUER}/protocol/openid-connect/token", data={"grant_type": "refresh_token", "client_id": CLIENT_ID, "client_secret": CLIENT_SECRET,
                                                                      "refresh_token": u["refresh_token"]}, timeout=30)
        if r.status_code == 200:
            tok = r.json()
            u.update(access_token=tok["access_token"], refresh_token=tok.get("refresh_token", u["refresh_token"]), expires_at=time.time() + tok.get("expires_in", 300))
            request.session["user"] = u
    return u


@app.get("/login")
async def login(request: Request):
    return await oauth.keycloak.authorize_redirect(request, f"{PUBLIC_URL}/auth/callback")


@app.get("/auth/callback")
async def callback(request: Request):
    tok = await oauth.keycloak.authorize_access_token(request)
    info = tok.get("userinfo") or {}
    p = tok["access_token"].split(".")[1]
    p += "=" * (-len(p) % 4)
    claims = json.loads(base64.urlsafe_b64decode(p))
    request.session["user"] = {"sub": claims.get("sub", ""), "name": info.get("preferred_username", "?"), "email": info.get("email", ""),
                               "roles": sorted(r for r in claims.get("realm_access", {}).get("roles", []) if r.startswith("mcp-")),
                               "access_token": tok["access_token"], "refresh_token": tok.get("refresh_token"),
                               "expires_at": time.time() + tok.get("expires_in", 300)}
    return RedirectResponse("/", status_code=303)


@app.get("/logout")
def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/", status_code=303)


@app.get("/health")
def health():
    return {"ok": True}


@app.get("/")
def index():
    return FileResponse(os.path.join(STATIC, "index.html"), headers={"Cache-Control": "no-cache"})


@app.get("/api/session")
def api_session(request: Request):
    """Who is signed in (or null) plus the two doors; the UI decides between the sign-in page and the app."""
    u = user_of(request)
    return {"user": {"sub": u["sub"], "name": u["name"], "email": u["email"], "roles": u["roles"]} if u else None, "llm_url": LLM_PUBLIC_URL, "mcp_url": MCP_PUBLIC_URL}


# ---------------------------------------------------------------------------
# Connections: models from the door, MCP servers per user
# ---------------------------------------------------------------------------
def servers_for(u: dict[str, Any]) -> list[dict[str, Any]]:
    with db() as conn:
        extra = conn.execute("SELECT id, name, url, enabled, (token IS NOT NULL AND token <> '') AS has_token, created_at FROM chat_servers WHERE user_sub=%s ORDER BY id", (u["sub"],)).fetchall()
    default = {"id": 0, "name": "platform MCP gateway", "url": MCP_PUBLIC_URL, "enabled": True, "has_token": True, "builtin": True, "note": "your own Keycloak token"}
    return [default] + [dict(r, builtin=False) for r in extra]


def mcp_clients(u: dict[str, Any], enabled_ids: set[int] | None = None) -> list[tuple[dict[str, Any], str | None, str]]:
    out = []
    for s in servers_for(u):
        if not s["enabled"] or (enabled_ids is not None and s["id"] not in enabled_ids):
            continue
        if s.get("builtin"):
            out.append((s, u["access_token"], MCP_URL))
        else:
            with db() as conn:
                row = conn.execute("SELECT token FROM chat_servers WHERE id=%s AND user_sub=%s", (s["id"], u["sub"])).fetchone()
            out.append((s, (row or {}).get("token"), s["url"]))
    return out


@app.get("/api/me")
def api_me(request: Request):
    u = require(request)
    return {"sub": u["sub"], "name": u["name"], "email": u["email"], "roles": u["roles"]}


@app.get("/api/models")
def api_models(request: Request):
    u = require(request)
    try:
        r = httpx.get(f"{LLM_URL}/models", headers={"Authorization": f"Bearer {u['access_token']}"}, timeout=20)
        ids = [m.get("id") for m in (r.json().get("data") or []) if m.get("id")] if r.status_code == 200 else []
    except Exception:
        ids = []
    ids = [i for i in ids if i in ("auto",) or i.startswith("gemini")] or ["auto"] + list(PRICES)
    ids = ["auto"] + [i for i in ids if i != "auto"]
    return {"models": ids, "door": LLM_PUBLIC_URL}


@app.get("/api/servers")
def api_servers(request: Request):
    return servers_for(require(request))


@app.post("/api/servers")
async def api_add_server(request: Request):
    u = require(request)
    body = await request.json()
    url, name, token = (body.get("url") or "").strip(), (body.get("name") or "").strip() or "mcp server", (body.get("token") or "").strip() or None
    if not url.startswith(("http://", "https://")):
        raise HTTPException(400, "url must be http(s)")
    try:  # probe it before saving
        with MCP(url, token) as m:
            n = len(m.tools())
    except Exception as exc:
        raise HTTPException(400, f"could not list tools: {str(exc)[:160]}")
    with db() as conn:
        row = conn.execute("INSERT INTO chat_servers(user_sub, name, url, token) VALUES (%s,%s,%s,%s) RETURNING id", (u["sub"], name, url, token)).fetchone()
    return {"id": row["id"], "tools": n}


@app.delete("/api/servers/{sid}")
def api_del_server(request: Request, sid: int):
    u = require(request)
    with db() as conn:
        conn.execute("DELETE FROM chat_servers WHERE id=%s AND user_sub=%s", (sid, u["sub"]))
    return {"ok": True}


@app.post("/api/servers/{sid}/toggle")
def api_toggle_server(request: Request, sid: int):
    u = require(request)
    with db() as conn:
        row = conn.execute("UPDATE chat_servers SET enabled = NOT enabled WHERE id=%s AND user_sub=%s RETURNING enabled", (sid, u["sub"])).fetchone()
    return {"enabled": row["enabled"] if row else None}


@app.get("/api/tools")
def api_tools(request: Request):
    u = require(request)
    out = []
    for s, token, url in mcp_clients(u):
        try:
            with MCP(url, token) as m:
                tools = m.tools()
            groups: dict[str, list[str]] = {}
            for t in tools:
                g = t["name"].split("_", 1)[0] if "_" in t["name"] else "tools"
                groups.setdefault(g, []).append(t["name"])
            out.append({"server": s["name"], "id": s["id"], "count": len(tools), "groups": groups})
        except Exception as exc:
            out.append({"server": s["name"], "id": s["id"], "count": 0, "error": str(exc)[:120]})
    return out


# ---------------------------------------------------------------------------
# Conversations
# ---------------------------------------------------------------------------
@app.get("/api/conversations")
def api_convs(request: Request):
    u = require(request)
    with db() as conn:
        rows = conn.execute("SELECT id, title, model, updated_at FROM chat_conversations WHERE user_sub=%s ORDER BY updated_at DESC LIMIT 50", (u["sub"],)).fetchall()
    return JSONResponse(json.loads(json.dumps(rows, default=str)))


@app.post("/api/conversations")
async def api_new_conv(request: Request):
    u = require(request)
    cid = str(uuid.uuid4())
    with db() as conn:
        conn.execute("INSERT INTO chat_conversations(id, user_sub, title, model) VALUES (%s,%s,%s,%s)", (cid, u["sub"], "New conversation", "auto"))
    return {"id": cid}


@app.delete("/api/conversations/{cid}")
def api_del_conv(request: Request, cid: str):
    u = require(request)
    with db() as conn:
        conn.execute("DELETE FROM chat_conversations WHERE id=%s AND user_sub=%s", (cid, u["sub"]))
    return {"ok": True}


@app.get("/api/conversations/{cid}/messages")
def api_messages(request: Request, cid: str):
    u = require(request)
    with db() as conn:
        own = conn.execute("SELECT 1 FROM chat_conversations WHERE id=%s AND user_sub=%s", (cid, u["sub"])).fetchone()
        if not own:
            raise HTTPException(404)
        rows = conn.execute("SELECT id, role, content, meta, created_at FROM chat_messages WHERE conversation_id=%s ORDER BY id", (cid,)).fetchall()
    return JSONResponse(json.loads(json.dumps(rows, default=str)))


# ---------------------------------------------------------------------------
# Chat: streamed steps, non-streaming model calls (so the response guard can mask)
# ---------------------------------------------------------------------------
def openai_tools(mcp_tools: list[dict[str, Any]], prefix: str) -> list[dict[str, Any]]:
    out = []
    for t in mcp_tools:
        if t["name"].startswith("github_") and t["name"] not in ("github_list_commits", "github_list_issues", "github_search_repositories", "github_get_file_contents", "github_list_pull_requests"):
            continue
        schema = t.get("inputSchema") or {"type": "object", "properties": {}}
        schema.pop("$schema", None)
        out.append({"type": "function", "function": {"name": prefix + t["name"], "description": (t.get("description") or "")[:300], "parameters": schema}})
    return out


def cost_of(model: str, usage: dict[str, Any]) -> float:
    key = next((k for k in PRICES if k in (model or "")), None)
    if not key:
        return 0.0
    pi, po = PRICES[key]
    return (usage.get("prompt_tokens", 0) * pi + usage.get("completion_tokens", 0) * po) / 1e6


def sse(obj: dict[str, Any]) -> str:
    return "data: " + json.dumps(obj, default=str) + "\n\n"


async def run_turn(u: dict[str, Any], cid: str, message: str, model: str, use_tools: bool) -> AsyncIterator[str]:
    t0 = time.perf_counter()
    meta: dict[str, Any] = {"model": model, "answered_by": "", "decision": "", "guard": {}, "tools": [], "usage": {}, "cost": 0.0, "ms": {}, "error": ""}
    headers = {"Authorization": f"Bearer {u['access_token']}", "content-type": "application/json"}

    # 1. guard preview (both guards answer /check; the gateway enforces the real thing on the way)
    async def preview(name: str, url: str) -> dict[str, Any]:
        try:
            async with httpx.AsyncClient(timeout=30) as c:
                r = await c.post(f"{url}/check", json={"messages": [{"role": "user", "content": message}]})
                return r.json()
        except Exception as exc:
            return {"guard": name, "decision": "unknown", "reason": str(exc)[:80]}
    pres, nemo = await asyncio.gather(preview("presidio", PRESIDIO_URL), preview("nemo", NEMO_URL))
    meta["guard"] = {"presidio": pres, "nemo": nemo}
    yield sse({"type": "guard", "presidio": pres, "nemo": nemo})
    meta["ms"]["guard_preview"] = round((time.perf_counter() - t0) * 1000)

    # 2. tools from the enabled MCP servers (each under its own credentials)
    tools, clients = [], []
    if use_tools:
        for s, token, url in mcp_clients(u):
            try:
                m = MCP(url, token).__enter__()
                prefix = "" if s.get("builtin") else f"s{s['id']}__"
                tl = openai_tools(m.tools(), prefix)
                clients.append((prefix, m))
                tools += tl
                yield sse({"type": "tools", "server": s["name"], "count": len(tl)})
            except Exception as exc:
                yield sse({"type": "tools", "server": s["name"], "count": 0, "error": str(exc)[:120]})

    # 3. history + the model loop through the door
    with db() as conn:
        hist = conn.execute("SELECT role, content FROM chat_messages WHERE conversation_id=%s AND role IN ('user','assistant') ORDER BY id DESC LIMIT 12", (cid,)).fetchall()
    msgs = [{"role": "system", "content": SYSTEM}] + [{"role": h["role"], "content": h["content"] or ""} for h in reversed(hist)] + [{"role": "user", "content": message}]
    # The gateway's mask can only rewrite role+content messages, so a tool round carrying personal data could not be
    # masked there. Mask the conversation here first (presidio-guard /mask); every round of the tool loop is then clean.
    try:
        async with httpx.AsyncClient(timeout=30) as c:
            pm = (await c.post(f"{PRESIDIO_URL}/mask", json={"messages": msgs})).json()
        if pm.get("pii"):
            msgs = pm["messages"]
            meta["premasked"] = pm["pii"]
    except Exception as exc:
        meta["error"] = f"pre-mask failed: {str(exc)[:80]}"
        yield sse({"type": "error", "status": 503, "message": "presidio-guard unavailable; not sending personal data unmasked"})
        yield sse({"type": "answer", "content": "", "meta": meta})
        return
    answer = ""
    # Gemini 3 carries its thought signature inside the tool-call id (460-580 chars); the semantic router's codec rejects
    # ids over ~512. So the router decides the first round, and a tool loop stays pinned to the tier that answered it
    # (also the right behaviour: one model sees its own tool calls). If the router's first answer is rejected for that
    # reason, retry once on the default tier and say so in the meta.
    use_model = model
    try:
        for round_no in range(MAX_TOOL_ROUNDS):
            body: dict[str, Any] = {"model": use_model, "messages": msgs, "temperature": 0.2}
            if tools:
                body["tools"] = tools
                body["tool_choice"] = "auto"
            yield sse({"type": "status", "text": "asking the model" if round_no == 0 else f"{use_model} is reading the tool results"})
            t1 = time.perf_counter()
            async with httpx.AsyncClient(timeout=150) as c:
                r = await c.post(f"{LLM_URL}/chat/completions", json=body, headers=headers)
                if r.status_code == 502 and use_model == "auto" and tools and "invalid response" in r.text:
                    use_model = "gemini-3.5-flash"
                    meta["decision"] = "fallback: router codec limit on tool-call id"
                    yield sse({"type": "status", "text": "router rejected a long tool-call id; retrying on gemini-3.5-flash"})
                    body["model"] = use_model
                    r = await c.post(f"{LLM_URL}/chat/completions", json=body, headers=headers)
            meta["ms"]["llm"] = meta["ms"].get("llm", 0) + round((time.perf_counter() - t1) * 1000)
            if r.status_code != 200:
                try:
                    err = r.json().get("error", {}).get("message") or r.text[:300]
                except Exception:
                    err = r.text[:300]
                meta["error"] = f"{r.status_code}: {err}"
                yield sse({"type": "error", "status": r.status_code, "message": err})
                break
            data = r.json()
            meta["answered_by"] = data.get("model") or ""
            if r.headers.get("x-vsr-selected-decision"):
                meta["decision"] = r.headers["x-vsr-selected-decision"]
            if use_model == "auto" and meta["answered_by"].startswith("gemini"):
                use_model = meta["answered_by"].split("/")[-1]  # pin the rest of a tool loop to the routed tier
            usage = data.get("usage") or {}
            for k in ("prompt_tokens", "completion_tokens", "total_tokens"):
                meta["usage"][k] = meta["usage"].get(k, 0) + usage.get(k, 0)
            meta["cost"] += cost_of(meta["answered_by"], usage)
            yield sse({"type": "routing", "answered_by": meta["answered_by"], "decision": meta["decision"], "usage": usage})
            choice = (data.get("choices") or [{}])[0]
            amsg = choice.get("message") or {}
            calls = amsg.get("tool_calls") or []
            if not calls or not clients:
                answer = amsg.get("content") or ""
                break
            msgs.append({"role": "assistant", "content": amsg.get("content"), "tool_calls": calls})
            for call in calls:
                fn = call.get("function") or {}
                name = fn.get("name", "")
                try:
                    args = json.loads(fn.get("arguments") or "{}")
                except Exception:
                    args = {}
                yield sse({"type": "tool_call", "name": name, "args": args})
                prefix, m = next(((p, mm) for p, mm in clients if p and name.startswith(p)), ("", clients[0][1]))
                t2 = time.perf_counter()
                try:
                    result = m.call(name[len(prefix):], args)
                except HTTPException as exc:
                    result = f"tool error: {exc.detail}"
                ms = round((time.perf_counter() - t2) * 1000)
                meta["tools"].append({"name": name, "args": args, "result": result[:2000], "ms": ms})
                yield sse({"type": "tool_result", "name": name, "ms": ms, "result": result[:1200]})
                msgs.append({"role": "tool", "tool_call_id": call.get("id"), "content": result[:8000]})
        else:  # too many tool rounds: one last call without tools, so the user still gets an answer from what was found
            yield sse({"type": "status", "text": "enough tool calls; writing the answer"})
            async with httpx.AsyncClient(timeout=150) as c:
                r = await c.post(f"{LLM_URL}/chat/completions", json={"model": use_model, "messages": msgs, "temperature": 0.2}, headers=headers)
            if r.status_code == 200:
                data = r.json()
                usage = data.get("usage") or {}
                for k in ("prompt_tokens", "completion_tokens", "total_tokens"):
                    meta["usage"][k] = meta["usage"].get(k, 0) + usage.get(k, 0)
                meta["cost"] += cost_of(data.get("model") or "", usage)
                answer = ((data.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
            answer = answer or "(stopped after too many tool rounds)"
    finally:
        for _, m in clients:
            m.__exit__(None, None, None)
    meta["ms"]["total"] = round((time.perf_counter() - t0) * 1000)
    # 4. persist
    with db() as conn:
        conn.execute("INSERT INTO chat_messages(conversation_id, role, content) VALUES (%s,'user',%s)", (cid, message))
        conn.execute("INSERT INTO chat_messages(conversation_id, role, content, meta) VALUES (%s,'assistant',%s,%s::jsonb)", (cid, answer if not meta["error"] else "", json.dumps(meta, default=str)))
        conn.execute("UPDATE chat_conversations SET updated_at=now(), model=%s, title=CASE WHEN title='New conversation' THEN left(%s, 60) ELSE title END WHERE id=%s", (model, message, cid))
    yield sse({"type": "answer", "content": answer, "meta": meta})


@app.post("/api/chat")
async def api_chat(request: Request):
    u = require(request)
    body = await request.json()
    cid, message = body.get("conversation_id"), (body.get("message") or "").strip()
    if not message:
        raise HTTPException(400, "empty message")
    with db() as conn:
        own = conn.execute("SELECT 1 FROM chat_conversations WHERE id=%s AND user_sub=%s", (cid, u["sub"])).fetchone()
    if not own:
        raise HTTPException(404, "conversation")
    return StreamingResponse(run_turn(u, cid, message, body.get("model") or "auto", bool(body.get("tools", True))), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
