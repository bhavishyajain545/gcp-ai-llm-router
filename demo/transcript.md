# Demo transcript: demo

## 00:00  Architecture

Project two of the series: one door for every model call. Applications send an OpenAI-compatible request with their Keycloak token and the model name auto. agentgateway checks the token, runs the guard on the request, enforces a token budget per user, and logs model, tokens and cost. The semantic router classifies the prompt and picks a Gemini tier: Flash-Lite for small talk, Flash by default, 3.8 Flash for code, maths and reasoning. Cloud models only, no GPU anywhere. Every tier is an alias for the gateway's own Vertex AI egress, so the router never holds a credential, and one listener meters every Gemini call on the platform. On the way back the guard masks personal data the model produced. The guard is Presidio and NeMo Guardrails; its judge model goes through the same egress.

## 00:56  The door

The door first. Without a token, four-oh-one. With bob's token and model auto, a coding question comes back from Gemini 3.8 Flash, and the response headers say why: decision coding, selected model, and the hundred-odd milliseconds the router needed. This is agentgateway's own UI, port-forwarded from the cluster: the two listeners, the models behind the front, the guard webhooks and the token budget as policies, and the egress route to Vertex AI. Nothing in it is hand-made; it is the YAML in the repository.

## 01:39  Routing

Twelve prompts across four kinds: small talk, general questions, code, and reasoning. The router sends the greeting to Flash-Lite, the general questions to Flash, and every code and maths prompt to 3.8 Flash. One miss: a rephrase request landed in the coding bucket, an expensive choice, not a wrong answer. Pinned to each tier, the same twelve prompts cost less on Flash-Lite and more on 3.8 Flash; auto sits in between, spending the strong model only where it mattered.

## 02:14  Guard

The guard, three ways. A prompt with a customer's name, e-mail, phone and card: Presidio masks them before the model sees anything, and the guard's log counts what it masked. A jailbreak: NeMo's self-check-input rail answers yes, block, and the door returns four hundred with a guardrail error; no model was called, no tokens were spent. And a normal operations question passes with a judge call of under a second.

## 02:44  ops-chat

Now the application. ops-chat signs in with Keycloak, once. The same token opens the LLM door and the MCP gateway from project one, so the model gets the user's own tools, and every tool call runs under alice's identity, through the same approvals and the same ledger. I ask about the cluster. The model asks for the pods, the gateway answers, and the reply arrives with the panel showing the guard verdict, the tier that answered, tokens, cost and the tool trail. Then a message with personal data: the preview shows exactly what the guard replaced.

## 03:22  Budget

Budgets are enforced, not reported. Each user has fifty thousand tokens an hour at the door, prompt and completion counted. A client asking for long answers in a loop gets a few dozen of them, and then four-twenty-nine until the bucket refills. The limit is keyed on the token's subject, so one noisy agent cannot spend the team's share.

## 03:44  Ledger

Two ledgers, no database to run. The front door's access log in BigQuery says who asked for which model, which tier answered, tokens and dollars; the egress log lists every Gemini call on the platform by model, including the guard's own judge calls; and the guard's decisions sit next to them. The MCP gateway from project one has the same UI; here is its playground listing the tools a signed-in user would get.

## 04:11  Wrap-up

In the repository: the gateway configuration with both listeners, the router's decisions, the guard with its rails and tests, the app, the drills with their numbers, the conformance pipeline, and the teardown. Next in the series: n8n on the same platform, entering through both doors. Thanks for watching.
