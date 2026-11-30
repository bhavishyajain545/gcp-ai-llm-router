# Demo transcript: demo

## 00:00  Architecture

Project two of the series: one door for every model call. Applications send an OpenAI-compatible request with their Keycloak token and the model name auto. agentgateway checks the token, runs the guard on the request, enforces a token budget per user, and logs model, tokens and cost. The semantic router classifies the prompt and picks a Gemini tier: Flash-Lite for small talk, Flash by default, 3.8 Flash for code, maths and reasoning. Cloud models only, no GPU anywhere. Every tier is an alias for the gateway's own Vertex AI egress, so the router never holds a credential, and one listener meters every Gemini call on the platform. On the way back the guards mask personal data the model produced. The guards are two deployments, Presidio and NeMo Guardrails, chained by the gateway; the judge model goes through the same egress; and the whole access log lands in Postgres as a ledger. On top sits ops-chat, a React app: one Keycloak sign-in, MCP servers registered per user, and the tools run through the MCP gateway from project one under the user's own role. Next: the door, routing, both guards, the chat, the budget, and the ledger.

## 01:21  The door

The door first. Without a token, four-oh-one. With bob's token and model auto, a coding question comes back from Gemini 3.8 Flash, and the response headers say why: decision coding, selected model, and the hundred-odd milliseconds the router needed. This is agentgateway's own UI, port-forwarded from the cluster: the two listeners, the models behind the front, the guard webhooks and the token budget as policies, and the egress route to Vertex AI. Nothing in it is hand-made; it is the YAML in the repository.

## 01:57  Routing

Twelve prompts across four kinds: small talk, general questions, code, and reasoning. The router sends the greeting to Flash-Lite, the general questions to Flash, and every code and maths prompt to 3.8 Flash. One miss: a rephrase request landed in the coding bucket, an expensive choice, not a wrong answer. Pinned to each tier, the same twelve prompts cost less on Flash-Lite and more on 3.8 Flash; auto sits in between, spending the strong model only where it mattered.

## 02:31  Guard

The guards, three ways. They are two deployments, presidio-guard and nemo-guard, called one after the other by agentgateway, each with the user's identity. A prompt with a customer's name, e-mail, phone and card: Presidio masks them before the model sees anything, and counts what it masked. A jailbreak: NeMo's self-check-input rail answers yes, block, and the door returns four hundred with a guardrail error; no model was called, no tokens were spent. And a normal operations question passes with a judge call of under a second.

## 03:07  ops-chat

Now the application, a React front end on a FastAPI back end. ops-chat signs in with Keycloak, once. Conversations live in Postgres; the Connections tab lists the MCP servers registered for this user, the platform gateway built in under her own token, and more can be probed and added. I ask about the cluster. The steps stream in: both guards pass, the router picks a tier, the model calls the pod tools through the MCP gateway as alice, and the answer renders with tokens, cost and the trail; the inspector switches to what happened under the hood. Then a message with personal data: Presidio masks it before the model, and the reply comes back with placeholders.

## 03:48  Budget

Budgets are enforced, not reported. Each user has fifty thousand tokens an hour at the door, prompt and completion counted. A client asking for long answers in a loop gets a few dozen of them, and then four-twenty-nine until the bucket refills. The limit is keyed on the token's subject, so one noisy agent cannot spend the team's share.

## 04:10  Ledger

The ledger is Postgres. agentgateway's access log leaves over OpenTelemetry, the collector hands it to the ledger service, and every request becomes a row: who asked for which model, which tier answered, tokens, dollars, blocks, budget hits; the guards post their decisions next to it, and the same log also lands in BigQuery for the long tail. The MCP gateway from project one has the same UI; here are its route, its four MCP targets, and the policies in front of them.

## 04:49  Wrap-up

In the repository: the gateway configuration with both listeners, the router's decisions, the two guards with their rails and tests, the ledger, the app, the drills with their numbers, the conformance pipeline, and the teardown. Next in the series: n8n on the same platform, entering through both doors. Thanks for watching.
