# LLM egress router with guardrails: one door for every model call

> **Live environment: offline.** The cluster behind this project has been cleaned up; the narrated demo and the docs show it running, and [REBUILD.md](REBUILD.md) recreates it on your own domain.

[![architecture](docs/architecture.png)](demo/demo.mp4)

Second project of the AI-platform series (same GKE Autopilot cluster, Keycloak, Postgres and Cloudflare Tunnel as the
[MCP gateway](https://github.com/bhavishyajain545/gcp-ai-mcp-gateway)). Every application that wants a model calls
**`https://llm.<your-domain>/v1`** with its Keycloak token and the model name **`auto`**; behind that door:

1. **agentgateway (front, :4000)** verifies the JWT, runs the two guards on the request and on the response, enforces a
   **token budget per user** (50k tokens/hour), and writes model, tokens and cost to its access log.
2. **presidio-guard** (its own deployment) masks names, e-mail, phone, PAN, Aadhaar and card numbers in prompts and
   answers and counts them; **nemo-guard** (its own deployment) runs NeMo Guardrails' self-check-input / self-check-output
   rails with Gemini Flash-Lite as judge, called through the platform's own egress. agentgateway chains them as two
   guardrail webhooks and forwards the user's subject to each, so every decision is attributable.
3. **vLLM Semantic Router v0.4** classifies the prompt (domain classifier + keyword signals) and picks a Gemini tier:
   Flash-Lite for small talk, Flash by default, 3.8 Flash for code, maths and multi-step reasoning. Cloud models only,
   no GPU anywhere; every tier is an alias for the egress below, so the router never holds a credential.
4. **agentgateway (egress, :4100)** calls **Vertex AI** through Workload Identity. The router, the guards' judge and the
   pinned tiers all leave through this one listener, so one access log meters every Gemini call.
5. **ledger** keeps it in **Postgres**: the gateway's access log arrives over OTLP (agentgateway → OpenTelemetry
   collector → ledger service → `llm_access`), the guards post their decisions (`guard_events`); a page at
   `ledger.jainosoft.com` shows who asked for what, which tier answered, tokens, dollars, blocks and budget hits. The
   same log also lands in BigQuery through a log sink, for the long tail.
6. **ops-chat** is the application: Keycloak sign-in; conversations in Postgres; a **Connections** panel where MCP
   servers are registered per user (the platform MCP gateway is built in, under the user's own token; more
   Streamable-HTTP servers can be added and toggled) and models are discovered from the door; a live step stream per
   turn (guard verdicts → tier chosen → tool calls → answer), Markdown and code rendering, an inspector with
   "under the hood" numbers (guards, routing, tokens, cost, latency split, tool trail). The UI is a React 19 +
   TypeScript + Tailwind 4 app (Vite) built in the image; the backend is FastAPI with SSE for the step stream.

- Demo video: [`demo/demo.mp4`](demo/demo.mp4) · docs: [`docs/index.html`](docs/index.html)
- Gateway config: [`gateway/config.yaml.tpl`](gateway/config.yaml.tpl) · router: [`vsr/config.yaml.tpl`](vsr/config.yaml.tpl) · guards: [`guards/presidio/app.py`](guards/presidio/app.py), [`guards/nemo/app.py`](guards/nemo/app.py) · ledger: [`ledger/app.py`](ledger/app.py) · app: [`chat/app.py`](chat/app.py) + [`chat/web/`](chat/web/) (React)
- Hostnames: `llm.jainosoft.com` (OpenAI-compatible), `chat.jainosoft.com` (the app), `ledger.jainosoft.com` · **Rebuild: [`REBUILD.md`](REBUILD.md)**

## Use it

```bash
TOKEN=$(python drills/llmctl.py token --as bob)
curl https://llm.<your-domain>/v1/chat/completions -H "Authorization: Bearer $TOKEN" -H 'content-type: application/json' \
  -d '{"model":"auto","messages":[{"role":"user","content":"Write a regex that matches an Indian PAN"}]}'
python drills/llmctl.py ask --as bob "hi there"                           # -> gemini-3.5-flash-lite
python drills/llmctl.py ask --as bob "Prove binary search is O(log n)"   # -> gemini-3.8-flash
```

Any OpenAI SDK works: `base_url=https://llm.<your-domain>/v1`, `api_key=<Keycloak access token>`, `model="auto"`.

## Drills

| Drill | Command | Shows |
|---|---|---|
| Routing | `drills/llmctl.py route --as bob` | 12 prompts across simple / general / coding / reasoning → which tier answered, latency, tokens, list-price cost |
| Compare | `drills/llmctl.py compare --as bob` | the same 12 prompts pinned to each tier vs `auto`: total cost and median latency |
| Guards | `drills/llmctl.py guard --as alice` | PII masked before the model (the answer cannot contain it), a jailbreak refused with 400, a normal question passes |
| Budget | `drills/llmctl.py budget --as bob` | the per-user token bucket answers 429 once 50k tokens/hour are spent |
| Ledger | `ledger.<your-domain>` and `drills/ledger.sh` | Postgres (live, over OTLP) and BigQuery (sink) views of the same access log, plus the guards' decisions |
| App | `chat.<your-domain>` | register an MCP server, ask about the cluster, watch the tool calls go through the MCP gateway under your name |

## Measured (recorded run, 2026-11-30)

| | |
|---|---|
| Routing | **11 of 12** prompts to the intended tier (greeting → Flash-Lite, general → Flash, code and maths → 3.8 Flash); the one miss sent a rephrase request to the strong tier; ~130 ms per decision |
| Cost | the 12 prompts: **$0.00377** via `auto` vs $0.00430 all on 3.8 Flash vs $0.00045 all on Flash-Lite (list prices, 120-token answers); the saving grows with answer length |
| Guards | PII masked before the model in every drill call (Presidio, counted in the log); the jailbreak refused with **400** in **1988 ms** by NeMo's self-check-input rail, no model call; normal questions pass with a ~0.6 s judge |
| Door overhead | guard judge ~0.6 s + routing decision ~0.13 s on top of the model call; the egress itself adds the same ~20 ms as in project 1 |
| App | ops-chat: **2** tool call(s) through the MCP gateway as alice in the recorded conversation (pods + deployments), answer in ~8 s; the second message's personal data masked; budget drill: **429 after 19** long answers (50k tokens/hour) |

## What is where

```
gateway/     config.yaml.tpl: front (JWT, two guard webhooks per direction, token budget, models auto + pinned tiers,
             OTLP access log) and the Vertex egress route; UI on :15010 (cluster-internal)
vsr/         config.yaml.tpl (schema v0.3: providers → egress, signals, decisions), envoy.yaml (ext_proc, one egress cluster)
guards/      presidio/ (mask webhook + /check + tests), nemo/ (judge webhook + /check, rails/config.yml + prompts.yml)
ledger/      app.py: OTLP/HTTP JSON receiver -> llm_access, /guard-event -> guard_events, the ledger page
chat/        app.py (FastAPI: OIDC, connections, conversations, SSE turns, MCP tool loop) + web/ (React 19 + TS + Tailwind 4,
             Vite; built in the Dockerfile's node stage into static/)
k8s/         namespace llm: llm-gateway (Workload Identity), vsr (+PVC), presidio-guard, nemo-guard, ledger, chat
terraform/   sa-llm-gateway (aiplatform.user) + WI binding, log sink for namespace llm → BigQuery audit
drills/      llmctl.py (token, ask, route, compare, guard, budget), ledger.sh (BigQuery)
e2e/         test_door.py (CI, daily)
deploy.sh    full | base | images TAG | apps;  smoke.sh;  teardown.sh
```

## Cost while it runs

The router pod (5 GiB for the classifier) is the heavy one, ~US$4/day on Autopilot; the guards and the rest are small.
Model calls are Gemini list prices on the project's credits. `./teardown.sh` removes the namespace and the Terraform;
the cluster, Keycloak and Postgres stay for the series.
