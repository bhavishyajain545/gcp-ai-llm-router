#!/usr/bin/env bash
# The LLM door must refuse anonymous calls, answer authenticated ones (pinned tier and "auto"), the guard and the chat
# app must be up.
set -uo pipefail
cd "$(dirname "$0")"
DOMAIN="$(grep -E '^domain' terraform/terraform.tfvars | cut -d'"' -f2)"
PY="${PY:-python3}"
fail=0
code() { curl -s -o /dev/null -w '%{http_code}' --max-time 60 "$@"; }
c="$(code -X POST "https://llm.$DOMAIN/v1/chat/completions" -H 'content-type: application/json' -d '{"model":"auto","messages":[{"role":"user","content":"hi"}]}')"
printf '%-58s %s (want 401)\n' "POST https://llm.$DOMAIN/v1/chat/completions (no token)" "$c"; [ "$c" = 401 ] || fail=1
TOK="$(DOMAIN=$DOMAIN $PY drills/llmctl.py token --as bob 2>/dev/null | tail -1)"
for M in gemini-3.5-flash-lite auto; do
  c="$(code -X POST "https://llm.$DOMAIN/v1/chat/completions" -H "authorization: Bearer $TOK" -H 'content-type: application/json' -d "{\"model\":\"$M\",\"messages\":[{\"role\":\"user\",\"content\":\"Reply with the single word ok\"}],\"max_tokens\":8}")"
  printf '%-58s %s (want 200)\n' "POST /v1/chat/completions model=$M (bob)" "$c"; [ "$c" = 200 ] || fail=1
done
c="$(code "https://chat.$DOMAIN/health")"; printf '%-58s %s (want 200)\n' "https://chat.$DOMAIN/health" "$c"; [ "$c" = 200 ] || fail=1
[ $fail = 0 ] && echo "SMOKE OK" || { echo "SMOKE FAILED"; exit 1; }
