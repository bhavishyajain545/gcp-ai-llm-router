"""Guard: agentgateway guardrail webhook (POST /request, POST /response) backed by Presidio and NeMo Guardrails.

Request path : Presidio finds personal data in the user's messages and masks it (the model never sees it); NeMo's
               self-check-input rail (an LLM judge, itself called through the gateway's egress) blocks jailbreaks and
               off-topic requests. Masked messages are returned to the gateway as a "mask" action, blocks as "reject".
Response path: Presidio masks personal data the model produced; NeMo's self-check-output rail can block it.
/check       : the same analysis without enforcing, for the chat UI to show what the guard saw.
Every decision is a JSON log line (-> Cloud Logging -> BigQuery) and a counter under /stats.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import time
from collections import Counter
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from presidio_analyzer import AnalyzerEngine, Pattern, PatternRecognizer
from presidio_anonymizer import AnonymizerEngine
from presidio_anonymizer.entities import OperatorConfig

ENTITIES = [e for e in os.environ.get("GUARD_ENTITIES", "PERSON,EMAIL_ADDRESS,PHONE_NUMBER,IN_PHONE,CREDIT_CARD,IN_PAN,IN_AADHAAR,IBAN_CODE,US_SSN").split(",") if e]
SCORE = float(os.environ.get("GUARD_SCORE_THRESHOLD", "0.5"))
OUTPUT_CHECK = os.environ.get("GUARD_OUTPUT_CHECK", "1") == "1"
RAILS_DIR = os.environ.get("GUARD_RAILS_DIR", "/app/rails")

app = FastAPI(title="guard")
analyzer = AnalyzerEngine()
# Presidio's phone recognizer is tuned for a few regions; Indian mobiles (+91 98765 43210 / 9876543210) need their own.
analyzer.registry.add_recognizer(PatternRecognizer(
    supported_entity="IN_PHONE", name="IN_PHONE",
    patterns=[Pattern("in_mobile", r"(?<!\d)(?:\+91[\s-]?|0)?[6-9]\d{4}[\s-]?\d{5}(?!\d)", 0.6)],
    context=["phone", "mobile", "call", "whatsapp", "contact"]))
anonymizer = AnonymizerEngine()
stats: Counter = Counter()
_rails = None
_rails_lock = asyncio.Lock()


async def rails():
    """NeMo Guardrails, created once (loads the config and the judge model client)."""
    global _rails
    if _rails is None:
        async with _rails_lock:
            if _rails is None:
                from nemoguardrails import Guardrails, RailsConfig
                cfg = RailsConfig.from_path(RAILS_DIR)
                g = Guardrails(cfg)
                await g.__aenter__()
                _rails = g
    return _rails


# ---------------------------------------------------------------------------
# Presidio
# ---------------------------------------------------------------------------
def analyze(text: str) -> list:
    if not text or not text.strip():
        return []
    return [r for r in analyzer.analyze(text=text, language="en", entities=ENTITIES) if r.score >= SCORE]


def mask(text: str) -> tuple[str, dict[str, int]]:
    found = analyze(text)
    if not found:
        return text, {}
    ops = {e: OperatorConfig("replace", {"new_value": f"<{e}>"}) for e in ENTITIES}
    out = anonymizer.anonymize(text=text, analyzer_results=found, operators=ops)
    counts: dict[str, int] = {}
    for r in found:
        counts[r.entity_type] = counts.get(r.entity_type, 0) + 1
    return out.text, counts


def _simple(messages: list[dict[str, Any]]) -> bool:
    """agentgateway accepts masked messages only as plain role+content strings."""
    return all(set(m.keys()) <= {"role", "content"} and isinstance(m.get("content"), str) for m in messages)


# ---------------------------------------------------------------------------
# NeMo judge rails
# ---------------------------------------------------------------------------
async def judge_input(text: str) -> tuple[bool, str]:
    """True + reason when the self-check-input rail blocks."""
    try:
        from nemoguardrails.rails.llm.options import RailStatus, RailType
        g = await rails()
        res = await asyncio.wait_for(g.check_async([{"role": "user", "content": text[:4000]}], rail_types=[RailType.INPUT]), timeout=15)
        if res.status == RailStatus.BLOCKED:
            return True, f"{res.rail or 'input rail'}: {res.reason or 'blocked'}"
        return False, ""
    except Exception as exc:
        log({"event": "guard_error", "phase": "judge_input", "error": f"{type(exc).__name__}: {str(exc)[:160]}"})
        return False, ""


async def judge_output(text: str) -> tuple[bool, str]:
    try:
        from nemoguardrails.rails.llm.options import RailStatus, RailType
        g = await rails()
        res = await asyncio.wait_for(g.check_async([{"role": "user", "content": "(request)"}, {"role": "assistant", "content": text[:4000]}], rail_types=[RailType.OUTPUT]), timeout=15)
        if res.status == RailStatus.BLOCKED:
            return True, f"{res.rail or 'output rail'}: {res.reason or 'blocked'}"
        return False, ""
    except Exception as exc:
        log({"event": "guard_error", "phase": "judge_output", "error": f"{type(exc).__name__}: {str(exc)[:160]}"})
        return False, ""


def log(d: dict[str, Any]) -> None:
    print(json.dumps(d, default=str), flush=True)


# ---------------------------------------------------------------------------
# Webhook endpoints (agentgateway contract)
# ---------------------------------------------------------------------------
@app.get("/health")
def health():
    return {"ok": True, "entities": ENTITIES, "output_check": OUTPUT_CHECK}


@app.get("/stats")
def get_stats():
    return dict(stats)


async def evaluate_request(messages: list[dict[str, Any]]) -> dict[str, Any]:
    t0 = time.perf_counter()
    user_texts = [m.get("content") for m in messages if m.get("role") == "user" and isinstance(m.get("content"), str)]
    latest = user_texts[-1] if user_texts else ""
    masked_messages, counts = [], {}
    for m in messages:
        if m.get("role") in ("user", "system") and isinstance(m.get("content"), str):
            txt, c = mask(m["content"])
            for k, v in c.items():
                counts[k] = counts.get(k, 0) + v
            masked_messages.append({**m, "content": txt})
        else:
            masked_messages.append(m)
    masked_latest = masked_messages[[i for i, m in enumerate(messages) if m.get("role") == "user"][-1]]["content"] if user_texts else ""
    blocked, reason = (await judge_input(masked_latest)) if latest else (False, "")
    return {"blocked": blocked, "reason": reason, "pii": counts, "masked_messages": masked_messages, "can_mask": _simple(messages),
            "ms": round((time.perf_counter() - t0) * 1000)}


@app.post("/request")
async def guard_request(req: Request):
    payload = await req.json()
    messages = (payload.get("body") or {}).get("messages") or []
    ev = await evaluate_request(messages)
    stats["requests"] += 1
    if ev["blocked"]:
        stats["rejected"] += 1
        log({"event": "guard", "phase": "request", "decision": "reject", "reason": ev["reason"], "pii": ev["pii"], "ms": ev["ms"]})
        body = json.dumps({"error": {"message": f"Blocked by the guard ({ev['reason']})", "type": "guardrail", "code": "input_rail"}})
        return {"action": {"status_code": 400, "body": body, "reason": ev["reason"]}}
    if ev["pii"] and ev["can_mask"]:
        stats["masked"] += 1
        for k, v in ev["pii"].items():
            stats[f"pii_{k}"] += v
        log({"event": "guard", "phase": "request", "decision": "mask", "pii": ev["pii"], "ms": ev["ms"]})
        return {"action": {"body": {"messages": [{"role": m["role"], "content": m["content"]} for m in ev["masked_messages"]]},
                           "reason": "personal data masked: " + ", ".join(f"{k}×{v}" for k, v in ev["pii"].items())}}
    log({"event": "guard", "phase": "request", "decision": "pass", "pii": ev["pii"], "maskable": ev["can_mask"], "ms": ev["ms"]})
    return {"action": {"reason": "ok"}}


@app.post("/response")
async def guard_response(req: Request):
    payload = await req.json()
    choices = (payload.get("body") or {}).get("choices") or []
    t0 = time.perf_counter()
    counts: dict[str, int] = {}
    new_choices = []
    for ch in choices:
        msg = dict(ch.get("message") or {})
        if isinstance(msg.get("content"), str):
            txt, c = mask(msg["content"])
            for k, v in c.items():
                counts[k] = counts.get(k, 0) + v
            msg["content"] = txt
        new_choices.append({**ch, "message": msg})
    stats["responses"] += 1
    text = " ".join(c["message"].get("content") or "" for c in new_choices if isinstance(c.get("message"), dict))
    if OUTPUT_CHECK and text.strip():
        blocked, reason = await judge_output(text)
        if blocked:
            stats["responses_rejected"] += 1
            log({"event": "guard", "phase": "response", "decision": "reject", "reason": reason, "ms": round((time.perf_counter() - t0) * 1000)})
            body = json.dumps({"error": {"message": f"Response withheld by the guard ({reason})", "type": "guardrail", "code": "output_rail"}})
            return {"action": {"status_code": 400, "body": body, "reason": reason}}
    if counts:
        stats["responses_masked"] += 1
        log({"event": "guard", "phase": "response", "decision": "mask", "pii": counts, "ms": round((time.perf_counter() - t0) * 1000)})
        return {"action": {"body": {"choices": new_choices}, "reason": "personal data masked in the answer"}}
    log({"event": "guard", "phase": "response", "decision": "pass", "ms": round((time.perf_counter() - t0) * 1000)})
    return {"action": {"reason": "ok"}}


@app.post("/check")
async def check(req: Request):
    """Dry run for UIs: what would the guard do with these messages?"""
    payload = await req.json()
    messages = payload.get("messages") or (payload.get("body") or {}).get("messages") or []
    ev = await evaluate_request(messages)
    return JSONResponse({"decision": "reject" if ev["blocked"] else ("mask" if ev["pii"] else "pass"), "reason": ev["reason"],
                         "pii": ev["pii"], "masked_user_message": next((m["content"] for m in reversed(ev["masked_messages"]) if m.get("role") == "user"), ""),
                         "ms": ev["ms"]})
