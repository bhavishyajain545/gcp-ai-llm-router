# vLLM Semantic Router v0.4 (config schema v0.3): classifies each prompt (domain classifier + keyword signals) and picks
# a Gemini tier. Every "backend" is the platform's own LLM gateway egress, so the router never holds a cloud credential.
version: v0.3

listeners:
  - name: grpc-50051
    address: 0.0.0.0
    port: 50051
    timeout: 300s
  - name: http-8080
    address: 0.0.0.0
    port: 8080
    timeout: 300s

providers:
  defaults:
    model: gemini-flash
  models:
    - name: gemini-lite
      provider_model_id: gemini-3.5-flash-lite
      api_format: openai
      backend_refs:
        - name: egress
          provider: vllm
          endpoint: llm-gateway.llm.svc.cluster.local:4100
          protocol: http
          weight: 100
    - name: gemini-flash
      provider_model_id: gemini-3.5-flash
      api_format: openai
      backend_refs:
        - name: egress
          provider: vllm
          endpoint: llm-gateway.llm.svc.cluster.local:4100
          protocol: http
          weight: 100
    - name: gemini-38
      provider_model_id: gemini-3.8-flash
      api_format: openai
      backend_refs:
        - name: egress
          provider: vllm
          endpoint: llm-gateway.llm.svc.cluster.local:4100
          protocol: http
          weight: 100

routing:
  modelCards:
    - name: gemini-lite
      description: Gemini 3.5 Flash-Lite. Cheapest tier, for greetings, simple questions and short rewrites.
    - name: gemini-flash
      description: Gemini 3.5 Flash. Default tier, general questions and summaries.
    - name: gemini-38
      description: Gemini 3.8 Flash. Strongest tier, for code, maths, science and multi-step reasoning.
  signals:
    keywords:
      - name: code_keywords
        operator: OR
        keywords: ["code", "function", "debug", "bug", "python", "java", "sql", "script", "compile", "stack trace", "regex", "refactor", "kubectl", "terraform", "yaml", "dockerfile"]
        case_sensitive: false
      - name: reasoning_keywords
        operator: OR
        keywords: ["step by step", "prove", "derive", "calculate", "analyze", "analyse", "root cause", "compare", "trade-off", "design"]
        case_sensitive: false
      - name: simple_keywords
        operator: OR
        keywords: ["hello", "hi there", "thanks", "thank you", "good morning", "what time", "translate", "rephrase", "shorter"]
        case_sensitive: false
    domains:
      - name: math
        description: Mathematics and quantitative reasoning.
        mmlu_categories: [math]
      - name: physics
        description: Physics.
        mmlu_categories: [physics]
      - name: chemistry
        description: Chemistry.
        mmlu_categories: [chemistry]
      - name: engineering
        description: Engineering.
        mmlu_categories: [engineering]
      - name: "computer science"
        description: Programming and computer science.
        mmlu_categories: ["computer science"]
      - name: other
        description: General chat and miscellaneous.
        mmlu_categories: [other]
  decisions:
    - name: coding
      description: Code writing, debugging, infrastructure as code.
      priority: 50
      rules:
        operator: OR
        conditions:
          - type: domain
            name: "computer science"
          - type: keyword
            name: code_keywords
      modelRefs:
        - model: gemini-38
          use_reasoning: false
    - name: reasoning
      description: Maths, science and multi-step reasoning.
      priority: 40
      rules:
        operator: OR
        conditions:
          - type: domain
            name: math
          - type: domain
            name: physics
          - type: domain
            name: chemistry
          - type: domain
            name: engineering
          - type: keyword
            name: reasoning_keywords
      modelRefs:
        - model: gemini-38
          use_reasoning: false
    - name: simple_chat
      description: Greetings, small talk, trivial questions.
      priority: 30
      rules:
        operator: OR
        conditions:
          - type: keyword
            name: simple_keywords
      modelRefs:
        - model: gemini-lite
          use_reasoning: false
    - name: general
      description: Everything the classifier calls "other".
      priority: 10
      rules:
        operator: OR
        conditions:
          - type: domain
            name: other
      modelRefs:
        - model: gemini-flash
          use_reasoning: false
    - name: default
      description: Fallback.
      priority: 1
      rules:
        operator: AND
        conditions: []
      modelRefs:
        - model: gemini-flash
          use_reasoning: false

global:
  router:
    strategy: priority
    auto_model_names: [auto, jainosoft-router]
    include_config_models_in_list: true
  services:
    response_api:
      enabled: false
      store_backend: memory
    observability:
      tracing:
        enabled: false
  stores:
    response_cache:
      enabled: true
      backend_type: memory
  integrations:
    tools:
      enabled: false
