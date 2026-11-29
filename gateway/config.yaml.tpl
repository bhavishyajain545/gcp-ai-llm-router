# yaml-language-server: $schema=https://agentgateway.dev/schema/config
# agentgateway as the LLM door (port 4000) and the Vertex AI egress (port 4100).
#   front : OpenAI-compatible /v1 for people and apps. Keycloak JWT, guard webhook (Presidio + NeMo) on request and
#           response, token budget per user, cost + tokens in the access log. model "auto" hands the request to the
#           semantic router; the Gemini tiers can also be pinned by name.
#   egress: no auth, cluster-internal. The semantic router, the guard's judge model and the front's pinned models all
#           reach Vertex AI through it, so every Gemini call in the platform is metered in one place.
config:
  logging:
    format: json

frontendPolicies:
  tracing:
    host: otel.mcp.svc.cluster.local:4317
    protocol: grpc
    randomSampling: true
    resources:
      service.name: '"llm-gateway"'
  accessLog:
    add:
      input_tokens: 'string(llm.inputTokens)'
      total_tokens: 'string(llm.totalTokens)'
    # the same access log also leaves over OTLP: collector -> ledger service -> Postgres (llm_access)
    otlp:
      host: otel.mcp.svc.cluster.local:4317

gateways:
  front:
    port: 4000
  egress:
    port: 4100
  ui:
    port: 15010   # agentgateway's own UI (config, playground); never exposed through the tunnel

ui:
  gateways: [ui]

llm:
  gateways: [front]
  policies:
    jwtAuth:
      mode: strict
      issuer: https://auth.${DOMAIN}/realms/mcp
      audiences: [agentgateway]
      jwks:
        url: http://keycloak.mcp.svc.cluster.local:8080/realms/mcp/protocol/openid-connect/certs
    cors:
      allowOrigins: ["*"]
      allowHeaders: [authorization, content-type]
    guardrails:
      # two separate deployments, called in order; the user's subject travels with each call for the ledger
      request:
      - webhook:
          target:
            host: presidio-guard.llm.svc.cluster.local:8000
            policies:
              http:
                requestTimeout: 15s
          headers:
            x-user-sub: jwt.sub
          failureMode: failClosed
      - webhook:
          target:
            host: nemo-guard.llm.svc.cluster.local:8000
            policies:
              http:
                requestTimeout: 20s
          headers:
            x-user-sub: jwt.sub
          failureMode: failClosed
      response:
      - webhook:
          target:
            host: presidio-guard.llm.svc.cluster.local:8000
            policies:
              http:
                requestTimeout: 15s
          headers:
            x-user-sub: jwt.sub
          failureMode: failOpen
      - webhook:
          target:
            host: nemo-guard.llm.svc.cluster.local:8000
            policies:
              http:
                requestTimeout: 20s
          headers:
            x-user-sub: jwt.sub
          failureMode: failOpen
    # token budget: 50k tokens per user per hour (prompt + completion); 429 beyond that
    localRateLimit:
    - type: tokens
      maxTokens: 50000
      tokensPerFill: 50000
      fillInterval: 1h
      key: jwt.sub
  models:
  # the semantic router decides the tier; it comes back through the egress below
  - name: auto
    provider: openAI
    params:
      baseUrl: http://vsr.llm.svc.cluster.local:8801/v1
  # pinned tiers, for comparison drills and for callers that know what they want
  - name: gemini-3.5-flash-lite
    provider: vertex
    params:
      model: google/gemini-3.5-flash-lite
      vertexProject: ${PROJECT_ID}
      vertexRegion: global
  - name: gemini-3.5-flash
    provider: vertex
    params:
      model: google/gemini-3.5-flash
      vertexProject: ${PROJECT_ID}
      vertexRegion: global
  - name: gemini-3.8-flash
    provider: vertex
    params:
      model: google/gemini-3.8-flash
      vertexProject: ${PROJECT_ID}
      vertexRegion: global

routes:
# egress: whatever model name arrives goes to Vertex AI as-is (the router and the guard send Gemini ids)
- name: vertex-egress
  gateways: [egress]
  matches:
  - path:
      pathPrefix: /v1
  backends:
  - ai:
      name: vertex
      provider:
        vertex:
          projectId: ${PROJECT_ID}
          region: global
