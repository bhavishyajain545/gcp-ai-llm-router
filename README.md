# LLM egress router with guardrails: one door for every model call

[![architecture](docs/architecture.png)](demo/demo.mp4)

Second project of the AI-platform series (same GKE Autopilot cluster, Keycloak and Cloudflare Tunnel as the
[MCP gateway](https://github.com/bhavishyajain545/gcp-ai-mcp-gateway)). Every application that wants a model calls
**`https://llm.jainosoft.com/v1`** with its Keycloak token and the model name **`auto`**; behind that door:

1. **agentgateway (front, :4000)** verifies the JWT, runs the **guard** on the request and on the response, enforces a
   **token budget per user** (50k tokens/hour), and writes model, tokens and cost to its access log (BigQuery).
2. **vLLM Semantic Router v0.4** classifies the prompt (domain classifier + keyword signals) and picks a Gemini tier:
   Flash-Lite for small talk, Flash by default, 3.8 Flash for code, maths and multi-step reasoning. Cloud models only,
   no GPU anywhere; every tier is an alias for the egress below, so the router never holds a credential.
3. **agentgateway (egress, :4100)** calls **Vertex AI** through Workload Identity. The router, the guard's own judge
   model and the pinned tiers all leave through this one listener, so one access log meters every Gemini call.
4. **guard** = **Presidio** (masks names, e-mail, phone, PAN, Aadhaar, cards in prompts and answers, with counts) +
   **NeMo Guardrails** (self-check-input against jailbreaks and credential theft, self-check-output), served as the
   gateway's guardrail webhook (`/request`, `/response`), with a `/check` dry run for UIs.
5. **ops-chat** is the application: Keycloak sign-in, chat through the door with `auto`, and the MCP gateway's tools
   offered to the model as functions and executed under the user's identity (role filter, approvals and ledger of
   project 1 apply unchanged). The side panel shows the guard verdict, the tier chosen, tokens, cost and the tool trail.

- Demo video: [`demo/demo.mp4`](demo/demo.mp4) · docs: [`docs/index.html`](docs/index.html)
- Gateway config: [`gateway/config.yaml.tpl`](gateway/config.yaml.tpl) · router: [`vsr/config.yaml.tpl`](vsr/config.yaml.tpl) · guard: [`guard/app.py`](guard/app.py) · app: [`chat/app.py`](chat/app.py)
- Hostnames: `llm.jainosoft.com` (OpenAI-compatible), `chat.jainosoft.com` (the app) · **Rebuild: [`REBUILD.md`](REBUILD.md)**

## Use it

```bash
TOKEN=$(python drills/llmctl.py token --as bob)
curl https://llm.jainosoft.com/v1/chat/completions -H "Authorization: Bearer $TOKEN" -H 'content-type: application/json' \
  -d '{"model":"auto","messages":[{"role":"user","content":"Write a regex that matches an Indian PAN"}]}'
python drills/llmctl.py ask --as bob "hi there"                 # -> gemini-3.5-flash-lite
python drills/llmctl.py ask --as bob "Prove binary search is O(log n)"   # -> gemini-3.8-flash
```

## Drills

| Drill | Command | Shows |
|---|---|---|
| Routing | `drills/llmctl.py route --as bob` | 12 prompts across simple / general / coding / reasoning → which tier answered, latency, tokens, list-price cost |
| Compare | `drills/llmctl.py compare --as bob` | the same 12 prompts pinned to each tier vs `auto`: total cost and median latency |
| Guard | `drills/llmctl.py guard --as bob` | PII masked before the model (the answer cannot contain it), a jailbreak refused with 400, a normal question passes |
| Budget | `drills/llmctl.py budget --as bob` | the per-user token bucket answers 429 once 50k tokens/hour are spent |
| App | https://chat.jainosoft.com | ask about the cluster; watch the tool calls go through the MCP gateway under your name |

## Measured (recorded run, 2026-11-29)

| | |
|---|---|
| Routing | **11 of 12** prompts to the intended tier (greeting → Flash-Lite, general → Flash, code and maths → 3.8 Flash); the one miss sent a rephrase request to the strong tier; ~130 ms per decision |
| Cost | the 12 prompts: **$0.00377** via `auto` vs $0.00431 all on 3.8 Flash vs $0.00046 all on Flash-Lite (list prices, 120-token answers); the saving grows with answer length |
| Guard | PII masked before the model in every drill call (Presidio, counted in the log); the jailbreak refused with **400** in **1598 ms** by NeMo's self-check-input rail, no model call; normal questions pass with a ~0.6 s judge |
| Door overhead | guard judge ~0.6 s + routing decision ~0.13 s on top of the model call; the egress itself adds the same ~20 ms as in project 1 |
| App | ops-chat: **2** tool call(s) through the MCP gateway as alice in the recorded conversation (pods + deployments), answer in ~8 s; the second message's personal data masked; budget drill: **429 after 15** long answers (50k tokens/hour) |

## What is where

```
gateway/   config.yaml.tpl: front (JWT, guard webhooks, token budget, models auto + pinned tiers) and Vertex egress route
vsr/       config.yaml.tpl (schema v0.3: providers → egress, signals, decisions), envoy.yaml (ext_proc, one egress cluster)
guard/     app.py (Presidio + NeMo webhook), rails/ (config.yml, prompts.yml), test_guard.py, Dockerfile
chat/      app.py (OIDC, MCP tool loop, side panel), templates/, Dockerfile
k8s/       namespace llm: llm-gateway (Workload Identity), vsr (+PVC for the classifier), guard, chat
terraform/ sa-llm-gateway (aiplatform.user) + WI binding, log sink for namespace llm → BigQuery audit
drills/    llmctl.py (token, ask, route, compare, guard, budget)
e2e/       test_door.py (CI, daily)
deploy.sh  full | base | images TAG | apps;  smoke.sh;  teardown.sh
```

## Cost while it runs

The router pod (5 GiB for the classifier) is the heavy one, ~US$4/day on Autopilot; the rest is small. Model calls are
Gemini list prices on the project's credits. `./teardown.sh` removes the namespace and the Terraform; the cluster
stays for the series.
