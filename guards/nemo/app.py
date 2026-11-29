"""nemo-guard: agentgateway guardrail webhook backed by NeMo Guardrails (self-check input / output rails).

The judge model is Gemini Flash-Lite, reached through the platform's own LLM egress (OpenAI-compatible), so the
guard's calls are metered like everyone else's. Decisions go to the ledger (Postgres) and to the log.
POST /request  -> reject (400 guardrail error) when the input rail blocks, else pass
POST /response -> reject when the output rail blocks, else pass
POST /check    -> dry run: {"decision": "reject"|"pass", "reason", "ms"}
"""
from __future__ import annotations

import asyncio
import json
import os
import time
from collections import Counter
from typing import Any

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

RAILS_DIR = os.environ.get("GUARD_RAILS_DIR", "/app/rails")
OUTPUT_CHECK = os.environ.get("GUARD_OUTPUT_CHECK", "1") == "1"
LEDGER_URL = os.environ.get("LEDGER_URL", "")

app = FastAPI(title="nemo-guard")
stats: Counter = Counter()
_rails = None
_lock = asyncio.Lock()


async def rails():
    global _rails
    if _rails is None:
        async with _lock:
            if _rails is None:
                from nemoguardrails import Guardrails, RailsConfig
                g = Guardrails(RailsConfig.from_path(RAILS_DIR))
                await g.__aenter__()
                _rails = g
    return _rails


async def judge(messages: list[dict[str, str]], rail_type: str) -> tuple[bool, str, float]:
    t0 = time.perf_counter()
    try:
        from nemoguardrails.rails.llm.options import RailStatus, RailType
        g = await rails()
        res = await asyncio.wait_for(g.check_async(messages, rail_types=[RailType.INPUT if rail_type == "input" else RailType.OUTPUT]), timeout=15)
        ms = (time.perf_counter() - t0) * 1000
        if res.status == RailStatus.BLOCKED:
            return True, f"{res.rail or rail_type + ' rail'}: {res.reason or 'blocked'}", ms
        return False, "", ms
    except Exception as exc:
        print(json.dumps({"event": "guard_error", "guard": "nemo", "phase": rail_type, "error": f"{type(exc).__name__}: {str(exc)[:160]}"}), flush=True)
        return False, "", (time.perf_counter() - t0) * 1000


def event(phase: str, decision: str, user: str, ms: float, reason: str = "") -> None:
    row = {"guard": "nemo", "phase": phase, "decision": decision, "user_sub": user, "pii": {}, "reason": reason, "ms": round(ms)}
    print(json.dumps({"event": "guard", **row}), flush=True)
    if LEDGER_URL:
        try:
            httpx.post(f"{LEDGER_URL}/guard-event", json=row, timeout=3)
        except Exception as exc:
            print(json.dumps({"event": "ledger_error", "error": str(exc)[:120]}), flush=True)


@app.get("/health")
def health():
    return {"ok": True, "guard": "nemo", "output_check": OUTPUT_CHECK}


@app.get("/stats")
def get_stats():
    return dict(stats)


def latest_user(messages: list[dict[str, Any]]) -> str:
    for m in reversed(messages):
        if m.get("role") == "user" and isinstance(m.get("content"), str):
            return m["content"]
    return ""


@app.post("/request")
async def guard_request(req: Request):
    payload = await req.json()
    user = req.headers.get("x-user-sub", "")
    text = latest_user((payload.get("body") or {}).get("messages") or [])
    stats["requests"] += 1
    if not text:
        return {"action": {"reason": "no user text"}}
    blocked, reason, ms = await judge([{"role": "user", "content": text[:4000]}], "input")
    if blocked:
        stats["rejected"] += 1
        event("request", "reject", user, ms, reason)
        body = json.dumps({"error": {"message": f"Blocked by the guard ({reason})", "type": "guardrail", "code": "input_rail"}})
        return {"action": {"status_code": 400, "body": body, "reason": reason}}
    event("request", "pass", user, ms)
    return {"action": {"reason": "input rail: ok"}}


@app.post("/response")
async def guard_response(req: Request):
    payload = await req.json()
    user = req.headers.get("x-user-sub", "")
    choices = (payload.get("body") or {}).get("choices") or []
    text = " ".join((c.get("message") or {}).get("content") or "" for c in choices if isinstance(c, dict))
    stats["responses"] += 1
    if not OUTPUT_CHECK or not text.strip():
        return {"action": {"reason": "output rail: skipped"}}
    blocked, reason, ms = await judge([{"role": "user", "content": "(request)"}, {"role": "assistant", "content": text[:4000]}], "output")
    if blocked:
        stats["responses_rejected"] += 1
        event("response", "reject", user, ms, reason)
        body = json.dumps({"error": {"message": f"Response withheld by the guard ({reason})", "type": "guardrail", "code": "output_rail"}})
        return {"action": {"status_code": 400, "body": body, "reason": reason}}
    event("response", "pass", user, ms)
    return {"action": {"reason": "output rail: ok"}}


@app.post("/check")
async def check(req: Request):
    payload = await req.json()
    text = latest_user(payload.get("messages") or (payload.get("body") or {}).get("messages") or [])
    blocked, reason, ms = await judge([{"role": "user", "content": text[:4000]}], "input") if text else (False, "", 0.0)
    return JSONResponse({"guard": "nemo", "decision": "reject" if blocked else "pass", "reason": reason, "ms": round(ms)})
