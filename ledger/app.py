"""ledger: the LLM door's record in Postgres.

- POST /v1/logs      OTLP/HTTP JSON from the OpenTelemetry collector (agentgateway's access log exported over OTLP):
                     every LLM request becomes an llm_access row (user, model asked, tier answered, tokens, cost, status).
- POST /guard-event  the guards' decisions -> guard_events.
- GET  /             a small page: last calls, totals per user and tier, guard decisions.  GET /api/stats for machines.
"""
from __future__ import annotations

import json
import os
from typing import Any

import psycopg
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse
from psycopg.rows import dict_row

DSN = os.environ["MCP_DSN"]
app = FastAPI(title="llm-ledger")


def db():
    return psycopg.connect(DSN, row_factory=dict_row, autocommit=True)


def _val(v: dict[str, Any]) -> Any:
    for k in ("stringValue", "intValue", "doubleValue", "boolValue"):
        if k in v:
            x = v[k]
            return int(x) if k == "intValue" else x
    if "kvlistValue" in v:
        return {kv["key"]: _val(kv["value"]) for kv in v["kvlistValue"].get("values", [])}
    if "arrayValue" in v:
        return [_val(x) for x in v["arrayValue"].get("values", [])]
    return None


def _attrs(rec: dict[str, Any]) -> dict[str, Any]:
    a = {kv["key"]: _val(kv.get("value", {})) for kv in rec.get("attributes", [])}
    body = rec.get("body")
    if isinstance(body, dict):
        b = _val(body)
        if isinstance(b, dict):
            a = {**b, **a}
        elif isinstance(b, str):
            try:
                a = {**json.loads(b), **a}
            except Exception:
                a["message"] = b
    return a


def _num(a: dict[str, Any], *keys: str) -> Any:
    for k in keys:
        if a.get(k) not in (None, ""):
            try:
                return float(a[k])
            except Exception:
                pass
    return None


@app.get("/health")
def health():
    return {"ok": True}


@app.post("/v1/logs")
async def otlp_logs(req: Request):
    raw = await req.body()
    if raw[:2] == b"\x1f\x8b" or req.headers.get("content-encoding") == "gzip":  # the collector compresses by default
        import gzip
        raw = gzip.decompress(raw)
    payload = json.loads(raw or b"{}")
    rows = []
    for rl in payload.get("resourceLogs", []):
        for sl in rl.get("scopeLogs", []):
            for rec in sl.get("logRecords", []):
                a = _attrs(rec)
                if a.get("protocol") != "llm" and not a.get("gen_ai.operation.name"):
                    continue
                dur = a.get("duration")
                if isinstance(dur, str) and dur.endswith("ms"):
                    dur = dur[:-2]
                rows.append((a.get("listener"), a.get("route"), a.get("jwt.sub"), int(_num(a, "http.status") or 0), int(float(dur or 0)) if dur not in (None, "") else None,
                             a.get("gen_ai.request.model") or a.get("agw.ai.original_model"), a.get("gen_ai.response.model"), a.get("gen_ai.provider.name"),
                             int(_num(a, "gen_ai.usage.input_tokens", "input_tokens") or 0), int(_num(a, "gen_ai.usage.output_tokens") or 0),
                             _num(a, "agw.ai.usage.cost.total", "cost_usd"), (a.get("error") or None), json.dumps(a, default=str)))
    if rows:
        with db() as conn:
            conn.cursor().executemany(
                "INSERT INTO llm_access(listener, route, user_sub, status, duration_ms, request_model, response_model, provider, input_tokens, output_tokens, cost_usd, error, attrs) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb)", rows)
    return {"accepted": len(rows)}


@app.post("/guard-event")
async def guard_event(req: Request):
    e = await req.json()
    with db() as conn:
        conn.execute("INSERT INTO guard_events(guard, phase, decision, user_sub, pii, reason, ms) VALUES (%s,%s,%s,%s,%s::jsonb,%s,%s)",
                     (e.get("guard"), e.get("phase"), e.get("decision"), e.get("user_sub") or None, json.dumps(e.get("pii") or {}), (e.get("reason") or "")[:300], e.get("ms")))
    return {"ok": True}


def stats(hours: int = 24) -> dict[str, Any]:
    with db() as conn:
        per = conn.execute("""SELECT COALESCE(user_sub,'(internal)') AS user_sub, request_model AS asked, response_model AS answered, COUNT(*) calls,
                                     SUM(input_tokens) in_tok, SUM(output_tokens) out_tok, ROUND(SUM(cost_usd)::numeric, 5) usd,
                                     COUNT(*) FILTER (WHERE status=400) blocked, COUNT(*) FILTER (WHERE status=429) over_budget
                              FROM llm_access WHERE listener='front' AND ts > now() - make_interval(hours => %s) GROUP BY 1,2,3 ORDER BY calls DESC LIMIT 30""", (hours,)).fetchall()
        egress = conn.execute("""SELECT response_model AS model, COUNT(*) calls, SUM(input_tokens+output_tokens) tokens, ROUND(SUM(cost_usd)::numeric,5) usd, ROUND(AVG(duration_ms)) avg_ms
                                 FROM llm_access WHERE listener='egress' AND ts > now() - make_interval(hours => %s) GROUP BY 1 ORDER BY calls DESC""", (hours,)).fetchall()
        guards = conn.execute("""SELECT guard, phase, decision, COUNT(*) n, ROUND(AVG(ms)) avg_ms FROM guard_events WHERE ts > now() - make_interval(hours => %s)
                                 GROUP BY 1,2,3 ORDER BY 1,2,4 DESC""", (hours,)).fetchall()
        recent = conn.execute("SELECT ts, listener, user_sub, status, duration_ms, request_model, response_model, input_tokens, output_tokens, cost_usd FROM llm_access ORDER BY id DESC LIMIT 25").fetchall()
        totals = conn.execute("SELECT COUNT(*) calls, ROUND(COALESCE(SUM(cost_usd),0)::numeric,5) usd FROM llm_access WHERE listener='egress' AND ts > now() - make_interval(hours => %s)", (hours,)).fetchone()
    return {"hours": hours, "front": per, "egress": egress, "guards": guards, "recent": recent, "totals": totals}


@app.get("/api/stats")
def api_stats(hours: int = 24):
    return JSONResponse(json.loads(json.dumps(stats(hours), default=str)))


@app.get("/", response_class=HTMLResponse)
def index(hours: int = 24):
    s = stats(hours)
    def table(rows, cols):
        if not rows:
            return "<div class='mut'>nothing yet</div>"
        h = "".join(f"<th>{c}</th>" for c in cols)
        b = "".join("<tr>" + "".join(f"<td>{'' if r.get(c) is None else (r[c].strftime('%H:%M:%S') if hasattr(r[c], 'strftime') else r[c])}</td>" for c in cols) + "</tr>" for r in rows)
        return f"<table><tr>{h}</tr>{b}</table>"
    return f"""<!doctype html><html><head><meta charset="utf-8"><title>LLM ledger</title><style>
    body{{margin:0;font:14px ui-sans-serif,system-ui,sans-serif;background:#0b1020;color:#e8ecf5}}header{{padding:12px 20px;border-bottom:1px solid #223055;background:#0e1529}}header b{{font-size:16px}}
    main{{max-width:1200px;margin:0 auto;padding:16px 20px}}h2{{font-size:12px;color:#8b97b8;text-transform:uppercase;letter-spacing:.6px;margin:20px 0 8px}}
    table{{width:100%;border-collapse:collapse;background:#121a2f;border:1px solid #223055;border-radius:10px;overflow:hidden}}th,td{{padding:6px 10px;text-align:left;border-bottom:1px solid #223055;font-size:13px}}th{{color:#8b97b8;font-weight:500;font-size:12px}}
    .mut{{color:#8b97b8}}.kpi{{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:10px}}.kpi div{{background:#121a2f;border:1px solid #223055;border-radius:10px;padding:10px 14px}}.kpi .v{{font-size:24px;font-weight:600}}
    </style></head><body><header><b>LLM ledger</b> <span class="mut">· Postgres · fed by agentgateway's access log over OTLP and by the guards · last {s['hours']} h</span></header><main>
    <div class="kpi"><div><div class="mut">Gemini calls (egress)</div><div class="v">{s['totals']['calls']}</div></div><div><div class="mut">spent (USD, list)</div><div class="v">${s['totals']['usd']}</div></div></div>
    <h2>front door · who asked for what, which tier answered</h2>{table(s['front'], ['user_sub','asked','answered','calls','in_tok','out_tok','usd','blocked','over_budget'])}
    <h2>egress · every Gemini call on the platform (router, pinned tiers, the guard's judge)</h2>{table(s['egress'], ['model','calls','tokens','usd','avg_ms'])}
    <h2>guards · decisions</h2>{table(s['guards'], ['guard','phase','decision','n','avg_ms'])}
    <h2>recent</h2>{table(s['recent'], ['ts','listener','user_sub','status','duration_ms','request_model','response_model','input_tokens','output_tokens','cost_usd'])}
    </main></body></html>"""
