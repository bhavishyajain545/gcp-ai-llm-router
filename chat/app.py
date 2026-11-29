"""ops-chat: a small application that uses the platform the way an internal tool would.

- Signs the user in with Keycloak (OIDC); the same token then opens two doors: the LLM router (model "auto", the
  semantic router picks the Gemini tier, the guard masks/blocks) and the MCP gateway (the user's own tools, role-filtered).
- Tool calling: the MCP tools are offered to the model as OpenAI functions; tool calls are executed through the MCP
  gateway under the user's identity (so approvals and the ledger apply exactly as for Claude Code).
- The right-hand panel shows what happened under the hood: guard verdict, chosen model, tokens, cost, tool trail.
"""
from __future__ import annotations

import json
import os
import time
import uuid
from typing import Any

import httpx
from authlib.integrations.starlette_client import OAuth
from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from starlette.middleware.sessions import SessionMiddleware

ISSUER = os.environ["ISSUER"]
CLIENT_ID = os.environ.get("CLIENT_ID", "ops-chat")
CLIENT_SECRET = os.environ["CLIENT_SECRET"]
PUBLIC_URL = os.environ.get("PUBLIC_URL", "http://localhost:8090")
LLM_URL = os.environ.get("LLM_URL", "http://llm-gateway.llm.svc.cluster.local:4000/v1")
MCP_URL = os.environ.get("MCP_URL", "http://agentgateway.mcp.svc.cluster.local:3000/mcp")
GUARD_URL = os.environ.get("GUARD_URL", "http://guard.llm.svc.cluster.local:8000")
LLM_PUBLIC_URL = os.environ.get("LLM_PUBLIC_URL", "")
MCP_PUBLIC_URL = os.environ.get("MCP_PUBLIC_URL", "")
MAX_TOOL_ROUNDS = 5
# list prices per 1M tokens (USD), for the panel's cost estimate
PRICES = {"gemini-3.5-flash-lite": (0.10, 0.40), "gemini-3.5-flash": (0.30, 2.50), "gemini-3.8-flash": (0.50, 3.00)}
SYSTEM = ("You are the operations assistant of a small platform team. You can call tools that read the operations database, the "
          "Kubernetes cluster, the Google Cloud project and GitHub, all through an MCP gateway under the user's own identity. "
          "Use tools when the question is about live state; answer directly otherwise. If a tool answers APPROVAL REQUIRED, "
          "tell the user the request id and that an admin must approve it in the console, and do not retry. Be concise.")

app = FastAPI(title="ops-chat")
app.add_middleware(SessionMiddleware, secret_key=os.environ["SESSION_SECRET"], https_only=PUBLIC_URL.startswith("https"), same_site="lax")
templates = Jinja2Templates(directory="templates")
oauth = OAuth()
oauth.register("keycloak", client_id=CLIENT_ID, client_secret=CLIENT_SECRET, server_metadata_url=f"{ISSUER}/.well-known/openid-configuration",
               client_kwargs={"scope": "openid profile email"})
CONVOS: dict[str, dict[str, Any]] = {}  # per session id: messages + trail (demo scale; a real app would persist)


# ---------------------------------------------------------------------------
# MCP (Streamable HTTP, plain JSON-RPC) under the user's token
# ---------------------------------------------------------------------------
class MCP:
    def __init__(self, token: str):
        self.sid = None
        self._id = 0
        self.http = httpx.Client(timeout=httpx.Timeout(60, read=120), headers={
            "Authorization": f"Bearer {token}", "Accept": "application/json, text/event-stream", "Content-Type": "application/json",
            "MCP-Protocol-Version": "2025-06-18"})

    def _post(self, payload: dict[str, Any]) -> dict[str, Any] | None:
        h = {"Mcp-Session-Id": self.sid} if self.sid else {}
        r = self.http.post(MCP_URL, json=payload, headers=h)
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
        self.rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "ops-chat", "version": "1.0"}})
        self._post({"jsonrpc": "2.0", "method": "notifications/initialized"})
        return self

    def __exit__(self, *a):
        try:
            if self.sid:
                self.http.delete(MCP_URL, headers={"Mcp-Session-Id": self.sid})
        finally:
            self.http.close()

    def tools(self) -> list[dict[str, Any]]:
        return self.rpc("tools/list").get("tools", [])

    def call(self, name: str, args: dict[str, Any]) -> str:
        res = self.rpc("tools/call", {"name": name, "arguments": args})
        return "\n".join(c.get("text", "") for c in res.get("content", []) if isinstance(c, dict))


def openai_tools(mcp_tools: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for t in mcp_tools:
        if t["name"].startswith("github_") and t["name"] not in ("github_list_commits", "github_list_issues", "github_search_repositories", "github_get_file_contents"):
            continue  # keep the prompt small: 4 of the 20 GitHub tools
        schema = t.get("inputSchema") or {"type": "object", "properties": {}}
        schema.pop("$schema", None)
        out.append({"type": "function", "function": {"name": t["name"], "description": (t.get("description") or "")[:300], "parameters": schema}})
    return out


# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------
def user_of(request: Request) -> dict[str, Any] | None:
    return request.session.get("user")


def access_token(request: Request) -> str:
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
    return u["access_token"]


@app.get("/login")
async def login(request: Request):
    return await oauth.keycloak.authorize_redirect(request, f"{PUBLIC_URL}/auth/callback")


@app.get("/auth/callback")
async def callback(request: Request):
    tok = await oauth.keycloak.authorize_access_token(request)
    info = tok.get("userinfo") or {}
    import base64
    p = tok["access_token"].split(".")[1]
    p += "=" * (-len(p) % 4)
    claims = json.loads(base64.urlsafe_b64decode(p))
    request.session["user"] = {"name": info.get("preferred_username", "?"), "email": info.get("email", ""),
                               "roles": sorted(r for r in claims.get("realm_access", {}).get("roles", []) if r.startswith("mcp-")),
                               "access_token": tok["access_token"], "refresh_token": tok.get("refresh_token"),
                               "expires_at": time.time() + tok.get("expires_in", 300)}
    request.session["cid"] = uuid.uuid4().hex
    return RedirectResponse("/", status_code=303)


@app.get("/logout")
def logout(request: Request):
    CONVOS.pop(request.session.get("cid", ""), None)
    request.session.clear()
    return RedirectResponse("/", status_code=303)


# ---------------------------------------------------------------------------
# Pages
# ---------------------------------------------------------------------------
@app.get("/health")
def health():
    return {"ok": True}


def convo(request: Request) -> dict[str, Any]:
    cid = request.session.get("cid") or uuid.uuid4().hex
    request.session["cid"] = cid
    return CONVOS.setdefault(cid, {"messages": [], "turns": []})


@app.get("/", response_class=HTMLResponse)
def index(request: Request):
    u = user_of(request)
    tools = []
    if u:
        try:
            with MCP(access_token(request)) as m:
                tools = [t["name"] for t in m.tools()]
        except Exception as exc:
            tools = [f"(tools unavailable: {str(exc)[:80]})"]
    return templates.TemplateResponse(request, "index.html", {"request": request, "user": u, "tools": tools, "turns": convo(request)["turns"],
                                                               "llm_url": LLM_PUBLIC_URL or LLM_URL, "mcp_url": MCP_PUBLIC_URL or MCP_URL,
                                                               "models": ["auto"] + list(PRICES)})


@app.post("/reset")
def reset(request: Request):
    CONVOS.pop(request.session.get("cid", ""), None)
    return RedirectResponse("/", status_code=303)


def cost_of(model: str, usage: dict[str, Any]) -> float:
    key = next((k for k in PRICES if k in (model or "")), None)
    if not key:
        return 0.0
    pi, po = PRICES[key]
    return (usage.get("prompt_tokens", 0) * pi + usage.get("completion_tokens", 0) * po) / 1e6


@app.post("/ask", response_class=HTMLResponse)
def ask(request: Request, message: str = Form(...), model: str = Form("auto"), use_tools: str = Form("on")):
    token = access_token(request)
    c = convo(request)
    turn: dict[str, Any] = {"user": message, "guard": None, "model": model, "answered_by": "", "tools": [], "usage": {}, "cost": 0.0, "ms": {}, "error": ""}
    t0 = time.perf_counter()
    # 1. what will the guard see? (dry run for the panel; the gateway enforces the real one)
    try:
        g = httpx.post(f"{GUARD_URL}/check", json={"messages": [{"role": "user", "content": message}]}, timeout=30).json()
        turn["guard"] = g
    except Exception as exc:
        turn["guard"] = {"decision": "unknown", "reason": str(exc)[:80]}
    turn["ms"]["guard_preview"] = round((time.perf_counter() - t0) * 1000)
    # 2. tools from the MCP gateway, under this user
    tools, mcp = [], None
    if use_tools == "on":
        try:
            mcp = MCP(token).__enter__()
            tools = openai_tools(mcp.tools())
        except Exception as exc:
            turn["tools"].append({"name": "(tools/list)", "args": {}, "result": f"unavailable: {str(exc)[:120]}", "ms": 0})
    # 3. the model loop through the LLM door
    msgs = [{"role": "system", "content": SYSTEM}] + c["messages"] + [{"role": "user", "content": message}]
    headers = {"Authorization": f"Bearer {token}", "content-type": "application/json"}
    try:
        for _ in range(MAX_TOOL_ROUNDS):
            body: dict[str, Any] = {"model": model, "messages": msgs, "temperature": 0.2}
            if tools:
                body["tools"] = tools
                body["tool_choice"] = "auto"
            t1 = time.perf_counter()
            r = httpx.post(f"{LLM_URL}/chat/completions", json=body, headers=headers, timeout=120)
            turn["ms"].setdefault("llm", 0)
            turn["ms"]["llm"] += round((time.perf_counter() - t1) * 1000)
            if r.status_code != 200:
                turn["error"] = f"LLM door {r.status_code}: {r.text[:300]}"
                break
            data = r.json()
            turn["answered_by"] = data.get("model") or r.headers.get("x-vsr-selected-model") or ""
            turn["decision"] = r.headers.get("x-vsr-selected-decision") or r.headers.get("x-selected-model") or ""
            usage = data.get("usage") or {}
            for k in ("prompt_tokens", "completion_tokens", "total_tokens"):
                turn["usage"][k] = turn["usage"].get(k, 0) + usage.get(k, 0)
            turn["cost"] += cost_of(turn["answered_by"], usage)
            choice = (data.get("choices") or [{}])[0]
            amsg = choice.get("message") or {}
            calls = amsg.get("tool_calls") or []
            if not calls or not mcp:
                turn["answer"] = amsg.get("content") or ""
                break
            msgs.append({"role": "assistant", "content": amsg.get("content"), "tool_calls": calls})
            for call in calls:
                fn = call.get("function") or {}
                try:
                    args = json.loads(fn.get("arguments") or "{}")
                except Exception:
                    args = {}
                t2 = time.perf_counter()
                try:
                    result = mcp.call(fn.get("name", ""), args)
                except HTTPException as exc:
                    result = f"tool error: {exc.detail}"
                turn["tools"].append({"name": fn.get("name"), "args": args, "result": result[:1500], "ms": round((time.perf_counter() - t2) * 1000)})
                msgs.append({"role": "tool", "tool_call_id": call.get("id"), "content": result[:8000]})
        else:
            turn["answer"] = turn.get("answer") or "(stopped after too many tool rounds)"
    finally:
        if mcp:
            mcp.__exit__(None, None, None)
    turn["ms"]["total"] = round((time.perf_counter() - t0) * 1000)
    if not turn["error"]:
        c["messages"] += [{"role": "user", "content": message}, {"role": "assistant", "content": turn.get("answer", "")}]
        c["messages"] = c["messages"][-12:]
    c["turns"].append(turn)
    return templates.TemplateResponse(request, "_turn.html", {"request": request, "t": turn, "i": len(c["turns"])})


@app.get("/api/turns")
def api_turns(request: Request):
    return JSONResponse(json.loads(json.dumps(convo(request)["turns"], default=str)))
