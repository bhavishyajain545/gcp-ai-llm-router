#!/usr/bin/env bash
# The cost ledger: the front door's access log (who asked for what, which tier answered, tokens, USD) in BigQuery,
# plus the guard's decisions from its own log lines. Everything here is Cloud Logging -> BigQuery, no database to run.
set -uo pipefail
PROJECT_ID="${PROJECT_ID:-bj-ai-platform}"
HOURS="${1:-6}"
echo "--- front door: per user × tier (last $HOURS h)"
bq query --project_id="$PROJECT_ID" --use_legacy_sql=false --format=pretty "
SELECT COALESCE(jsonPayload.jwt_sub, '(anon)') AS user_sub, jsonPayload.gen_ai_request_model AS asked,
       jsonPayload.gen_ai_response_model AS answered, COUNT(*) AS calls,
       SUM(CAST(jsonPayload.gen_ai_usage_input_tokens AS INT64)) AS in_tok, SUM(CAST(jsonPayload.gen_ai_usage_output_tokens AS INT64)) AS out_tok,
       ROUND(SUM(CAST(jsonPayload.agw_ai_usage_cost_total AS FLOAT64)), 5) AS usd,
       COUNTIF(jsonPayload.http_status = 400) AS blocked, COUNTIF(jsonPayload.http_status = 429) AS over_budget
FROM \`$PROJECT_ID.audit.stdout\`
WHERE resource.labels.namespace_name = 'llm' AND jsonPayload.protocol = 'llm' AND jsonPayload.listener = 'front'
  AND timestamp > TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL $HOURS HOUR)
GROUP BY 1, 2, 3 ORDER BY calls DESC LIMIT 20" 2>&1 | grep -v "^$"
echo "--- egress: every Gemini call of the platform, by model (router, pinned, guard's judge)"
bq query --project_id="$PROJECT_ID" --use_legacy_sql=false --format=pretty "
SELECT jsonPayload.gen_ai_response_model AS model, COUNT(*) AS calls,
       SUM(CAST(jsonPayload.gen_ai_usage_input_tokens AS INT64) + CAST(jsonPayload.gen_ai_usage_output_tokens AS INT64)) AS tokens,
       ROUND(SUM(CAST(jsonPayload.agw_ai_usage_cost_total AS FLOAT64)), 5) AS usd, ROUND(AVG(CAST(REGEXP_EXTRACT(jsonPayload.duration, r'^(\\d+)ms') AS INT64))) AS avg_ms
FROM \`$PROJECT_ID.audit.stdout\`
WHERE resource.labels.namespace_name = 'llm' AND jsonPayload.protocol = 'llm' AND jsonPayload.listener = 'egress'
  AND timestamp > TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL $HOURS HOUR)
GROUP BY 1 ORDER BY calls DESC" 2>&1 | grep -v "^$"
echo "--- guard decisions"
bq query --project_id="$PROJECT_ID" --use_legacy_sql=false --format=pretty "
SELECT jsonPayload.phase, jsonPayload.decision, COUNT(*) AS n, ROUND(AVG(jsonPayload.ms)) AS avg_ms
FROM \`$PROJECT_ID.audit.stdout\`
WHERE resource.labels.namespace_name = 'llm' AND resource.labels.container_name = 'guard' AND jsonPayload.event = 'guard'
  AND timestamp > TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL $HOURS HOUR)
GROUP BY 1, 2 ORDER BY 1, 3 DESC" 2>&1 | grep -v "^$"
