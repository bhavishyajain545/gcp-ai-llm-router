"""presidio-guard: agentgateway guardrail webhook that masks personal data (Presidio) in prompts and answers.

POST /request  {"body":{"messages":[…]}}  -> mask action with the masked messages (role+content only), or pass
POST /response {"body":{"choices":[…]}}   -> mask action with the masked choices, or pass
POST /check    {"messages":[…]}           -> dry run for UIs (decision, entities, masked text)
Every decision becomes a guard_events row in Postgres (through the ledger service) and a JSON log line.
"""
from __future__ import annotations

import json
import os
import re
import time
from collections import Counter
from typing import Any

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from presidio_analyzer import AnalyzerEngine, Pattern, PatternRecognizer
from presidio_anonymizer import AnonymizerEngine
from presidio_anonymizer.entities import OperatorConfig

ENTITIES = [e for e in os.environ.get("GUARD_ENTITIES", "PERSON,EMAIL_ADDRESS,PHONE_NUMBER,IN_PHONE,CREDIT_CARD,IN_PAN,IN_AADHAAR,IBAN_CODE,US_SSN").split(",") if e]
SCORE = float(os.environ.get("GUARD_SCORE_THRESHOLD", "0.5"))
LEDGER_URL = os.environ.get("LEDGER_URL", "")

app = FastAPI(title="presidio-guard")
analyzer = AnalyzerEngine()
analyzer.registry.add_recognizer(PatternRecognizer(
    supported_entity="IN_PHONE", name="IN_PHONE",
    patterns=[Pattern("in_mobile", r"(?<!\d)(?:\+91[\s-]?|0)?[6-9]\d{4}[\s-]?\d{5}(?!\d)", 0.6)],
    context=["phone", "mobile", "call", "whatsapp", "contact"]))
anonymizer = AnonymizerEngine()
stats: Counter = Counter()


# Platform vocabulary the NER model mistakes for names in ops text (measured: "Keycloak", namespace "mcp" and the
# Kubernetes event reason "FailedScheduling" came back as <PERSON> in an ops digest). Exact words, case-insensitive.
ALLOW = [w.strip() for w in os.environ.get("GUARD_ALLOW_LIST", "mcp,llm,n8n,keycloak,agentgateway,cloudflared,headlamp,presidio,"
         "nemo,postgres,redis,gemini,vertex,kube-system,demo-apps,shop-web,ops-chat,autopilot,grafana,prometheus").split(",") if w.strip()]
_ALLOW_RE = re.compile(r"^(?:" + "|".join(re.escape(w) for w in ALLOW) + r")$", re.IGNORECASE) if ALLOW else None
# a CamelCase identifier or event reason (FailedScheduling, BackOff…); first hump >= 3 letters so McDonald stays a name
_CAMEL = re.compile(r"^[A-Z][a-z]{2,}(?:[A-Z][a-z0-9]+)+$")


def _not_a_person(text: str, r) -> bool:
    """A PERSON span that contains platform vocabulary or a CamelCase identifier is not a person."""
    if r.entity_type != "PERSON":
        return False
    tokens = re.findall(r"[\w-]+", text[r.start:r.end])
    return any((_ALLOW_RE and _ALLOW_RE.match(t)) or _CAMEL.match(t) for t in tokens)


def analyze(text: str) -> list:
    if not text or not text.strip():
        return []
    return [r for r in analyzer.analyze(text=text, language="en", entities=ENTITIES)
            if r.score >= SCORE and not _not_a_person(text, r)]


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
    """True when the messages can be replaced by role+content copies without losing anything.

    agentgateway hands the webhook role+content only, so a tool-calling round arrives looking simple: a `tool` message
    or an assistant turn with empty content gives it away. Rewriting that round would drop tool_calls / tool_call_id
    and Vertex answers 400 (function_response.name missing), so such rounds are never rewritten."""
    for m in messages:
        if set(m.keys()) - {"role", "content"} or not isinstance(m.get("content"), str):
            return False
        if m.get("role") in ("tool", "function") or (m.get("role") == "assistant" and not m["content"].strip()):
            return False
    return True


def event(phase: str, decision: str, user: str, pii: dict[str, int], ms: float, reason: str = "") -> None:
    row = {"guard": "presidio", "phase": phase, "decision": decision, "user_sub": user, "pii": pii, "reason": reason, "ms": round(ms)}
    print(json.dumps({"event": "guard", **row}), flush=True)
    if LEDGER_URL:
        try:
            httpx.post(f"{LEDGER_URL}/guard-event", json=row, timeout=3)
        except Exception as exc:
            print(json.dumps({"event": "ledger_error", "error": str(exc)[:120]}), flush=True)


def mask_messages(messages: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], dict[str, int]]:
    out, counts = [], {}
    for m in messages:
        if m.get("role") in ("user", "system") and isinstance(m.get("content"), str):
            txt, c = mask(m["content"])
            for k, v in c.items():
                counts[k] = counts.get(k, 0) + v
            out.append({**m, "content": txt})
        else:
            out.append(m)
    return out, counts


@app.get("/health")
def health():
    return {"ok": True, "guard": "presidio", "entities": ENTITIES}


@app.get("/stats")
def get_stats():
    return dict(stats)


@app.post("/request")
async def guard_request(req: Request):
    t0 = time.perf_counter()
    payload = await req.json()
    user = req.headers.get("x-user-sub", "")
    messages = (payload.get("body") or {}).get("messages") or []
    masked, counts = mask_messages(messages)
    stats["requests"] += 1
    if counts and _simple(messages):
        stats["masked"] += 1
        for k, v in counts.items():
            stats[f"pii_{k}"] += v
        event("request", "mask", user, counts, (time.perf_counter() - t0) * 1000)
        return {"action": {"body": {"messages": [{"role": m["role"], "content": m["content"]} for m in masked]},
                           "reason": "personal data masked: " + ", ".join(f"{k}×{v}" for k, v in counts.items())}}
    if counts:  # personal data in a tool-calling round: cannot be rewritten here; the app pre-masks with /mask
        event("request", "unmasked", user, counts, (time.perf_counter() - t0) * 1000, "tool-calling round: not rewritable")
        return {"action": {"reason": "tool-calling round with personal data: not rewritable"}}
    event("request", "pass", user, counts, (time.perf_counter() - t0) * 1000)
    return {"action": {"reason": "no personal data"}}


@app.post("/mask")
async def mask_endpoint(req: Request):
    """For applications: mask user/system messages and keep every other field (tool_calls, tool_call_id), so a whole
    tool loop can be sent already masked. {"messages":[…]} -> {"messages":[…], "pii":{TYPE:n}}"""
    payload = await req.json()
    masked, counts = mask_messages(payload.get("messages") or [])
    return {"messages": masked, "pii": counts}


@app.post("/response")
async def guard_response(req: Request):
    t0 = time.perf_counter()
    payload = await req.json()
    user = req.headers.get("x-user-sub", "")
    choices = (payload.get("body") or {}).get("choices") or []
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
    if counts:
        stats["responses_masked"] += 1
        event("response", "mask", user, counts, (time.perf_counter() - t0) * 1000)
        return {"action": {"body": {"choices": new_choices}, "reason": "personal data masked in the answer"}}
    event("response", "pass", user, {}, (time.perf_counter() - t0) * 1000)
    return {"action": {"reason": "no personal data"}}


@app.post("/check")
async def check(req: Request):
    t0 = time.perf_counter()
    payload = await req.json()
    messages = payload.get("messages") or (payload.get("body") or {}).get("messages") or []
    masked, counts = mask_messages(messages)
    latest = next((m["content"] for m in reversed(masked) if m.get("role") == "user"), "")
    return JSONResponse({"guard": "presidio", "decision": "mask" if counts else "pass", "pii": counts, "masked_user_message": latest,
                         "ms": round((time.perf_counter() - t0) * 1000)})
