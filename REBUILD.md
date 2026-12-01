# Rebuild from scratch

Prerequisite: project 1 ([gcp-ai-mcp-gateway](https://github.com/bhavishyajain545/gcp-ai-mcp-gateway)) is up: the
`ai-platform` Autopilot cluster, Keycloak realm `mcp`, the Cloudflare tunnel, Secret Manager `platform-secrets`.
Time: ~15 minutes (the guard image build is the slow part: spaCy's large English model + NeMo Guardrails).

```bash
git clone https://github.com/bhavishyajain545/gcp-ai-llm-router && cd gcp-ai-llm-router
# 1. a confidential Keycloak client for the app (secret stored into platform-secrets as OPS_CHAT_CLIENT_SECRET)
#    kcadm: create clients -r mcp -s clientId=ops-chat -s secret=… -s 'redirectUris=["https://chat.<domain>/auth/callback"]' -s fullScopeAllowed=true
# 2. everything
./deploy.sh            # terraform -> gateway + router -> images -> guard + chat -> smoke
# 3. add llm.<domain> and chat.<domain> to project 1's k8s/70-cloudflared.yaml and run its ./deploy.sh tunnel
# 4. GitHub secret CI_CLIENT_SECRET (same value as project 1)
```

## Gotchas

- **Two agentgateway modes in one file.** The front is the simplified `llm:` block (it is the only way to pick a
  backend by the request's `model`); the egress is a routing-form `routes[]` entry with an `ai` backend and *no*
  model set, so whatever model name arrives is passed through to Vertex. `llm.gateways: [front]` and
  `routes[].gateways: [egress]` keep the two listeners apart. Validate offline with
  `docker run --rm -v $PWD/cfg.yaml:/c.yaml cr.agentgateway.dev/agentgateway:v1.7.0 --validate-only -f /c.yaml`.
- **`params.baseUrl`, not `host`.** The openAI provider's custom endpoint field is `baseUrl` (also `hostOverride`,
  `pathOverride`); the validator lists the accepted keys when you get one wrong.
- **Vertex model ids on this project.** `gemini-3.5-flash-lite`, `gemini-3.5-flash`, `gemini-3.8-flash` answer on the
  `global` location; `gemini-3.8-pro`, `gemini-3.5-pro`, `gemini-2.5-pro` are not available to this project.
- **vLLM Semantic Router version drift.** The current docs describe a v0.5 schema with a 7 GB built-in model; the
  shipped release is v0.4.0 (`ghcr.io/vllm-project/semantic-router/extproc:v0.4.0`, config `version: v0.3`,
  `providers`/`routing`/`global` blocks). The config here follows the v0.4.0 schema; `providers.models[].backend_refs`
  take `host:port`, so cloud models are reached through the gateway's egress listener.
- **The router downloads its classifier on first start** (`Vela-1.0-Encoder-307M-Domain`, ~2.4 GB) into
  `/app/models` (HF cache): give it a PVC, 5 GiB of memory and a 30-minute startup probe. Autopilot sets
  limits = requests, so request what it needs.
- **`kubectl port-forward` to the gateway hangs**; test from inside the cluster (`kubectl run curl …`). Vertex egress
  answered in-cluster on the first try (Workload Identity → `sa-llm-gateway`, `roles/aiplatform.user`).
- **Guard webhook contract** (agentgateway 1.7): `POST /request {"body":{"messages":[…]}}`, `POST /response
  {"body":{"choices":[…]}}`; reply `{"action":{}}` (pass), `{"action":{"body":{"messages":[…]}}}` (mask; messages may
  carry only `role` and `content`, so tool-calling turns cannot be masked, only passed or rejected) or
  `{"action":{"status_code":400,"body":"<string>","reason":"…"}}` (reject). `reason` goes to the access log only.
- **Two guards, one chain.** `llm.policies.guardrails.request` / `.response` are lists: presidio-guard first (mask),
  nemo-guard second (reject). `webhook.headers: {x-user-sub: jwt.sub}` forwards the caller to each guard, which is
  what makes `guard_events` attributable. Each guard is its own image (spaCy large model vs NeMo + an LLM client).
- **Ledger from the access log.** `frontendPolicies.accessLog.otlp.host` sends every access-log line over OTLP gRPC to
  the platform's OpenTelemetry collector; a `logs` pipeline with the `otlphttp` exporter (`encoding: json`) posts it
  to the ledger service's `/v1/logs`, which parses `attributes[]` (keys like `gen_ai.response.model`,
  `gen_ai.usage.input_tokens`, `agw.ai.usage.cost.total`, `jwt.sub`, `listener`) into Postgres `llm_access`. Tables
  are created once in the platform Postgres (`mcp` db); see the SQL in the deploy notes. The `otlphttp` exporter
  gzips by default: the collector sets `compression: none` and the ledger also gunzips, so either side alone works.
- **Gemini 3 tool-call ids are long.** Vertex's OpenAI-compatible API embeds the thought signature in the tool-call
  id (`call_<n>__thought__<base64>`, 460-580 characters), and the id must round-trip unchanged. The semantic router's
  response codec rejects ids over ~512 (`neutral_response_decode_failed … tool_call_limit`, the client sees 502 "The
  selected model returned an invalid response"). ops-chat lets the router decide the first round only and pins the
  rest of a tool loop to the tier that answered; if the first answer itself trips the limit it retries once on
  `gemini-3.5-flash` and records `decision: fallback`. Pinned tiers never go through the router, so they are unaffected.
- **Presidio false positives on ops text.** spaCy's NER read "Keycloak", the namespace "mcp" and the event reason
  "FailedScheduling" as PERSON (an ops digest came back with `namespace <PERSON>`). presidio-guard drops a PERSON span
  that contains a word from `GUARD_ALLOW_LIST` (platform vocabulary, case-insensitive) or a CamelCase identifier whose
  first hump has 3+ letters (so "McDonald" is still a name). Tests cover both directions.
- **Webhooks see role+content only.** agentgateway hands the guard webhook a simplified message list, so a tool round
  (assistant turn with tool_calls, `tool` result) arrives as plain role+content. A mask action replaces the messages
  with role+content copies, which drops tool_calls / tool_call_id, and Vertex answers 400 `function_response.name:
  REQUIRED_FIELD_MISSING`. presidio-guard therefore never rewrites a round that has a `tool` message or an empty
  assistant turn (it logs `unmasked` with the counts instead), and ops-chat masks the whole conversation through
  presidio-guard's `/mask` before every round, so personal data never reaches the model in a tool loop either.
- **ops-chat** keeps conversations, messages (with per-turn meta) and registered MCP servers in Postgres
  (`chat_conversations`, `chat_messages`, `chat_servers`); the built-in server is the platform MCP gateway under the
  user's own token, extra servers carry their own bearer token. The UI is a React app in `chat/web/` (Vite +
  TypeScript + Tailwind 4): the Dockerfile's node stage runs `tsc --noEmit` and `vite build` into `static/`, which
  FastAPI serves (`/` → index.html, `/assets` hashed files); for local UI work run `npm run dev` in `chat/web/` (it
  proxies `/api`, `/login`, `/auth`, `/logout` to a backend on :8090). `/api/chat` streams step events as SSE from a POST
  (parsed with `fetch` + `ReadableStream`); the model call itself is non-streaming so the response guards can mask.
- **NeMo's judge through the egress.** `engine: openai` + `parameters.base_url: http://llm-gateway…:4100/v1` with a
  dummy `OPENAI_API_KEY`: the guard's own LLM calls are metered like everyone else's, and no Gemini key exists anywhere.
