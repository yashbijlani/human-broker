# AI system

`AIProvider` defines chat, schema-constrained output, embeddings, and moderation. `AIGateway` is the sole application entry point: it requires explicit provider configuration, normalizes failures, and records model/operation/latency/token metadata without prompt bodies. OpenAI-compatible configuration is centralized. The deterministic provider is restricted to injected tests; user-facing Broker calls fail clearly when `AI_API_KEY` is missing rather than impersonating AI.

The Broker performs a structured planning model call for every message, validates the resulting `BrokerPlan`, then dispatches exactly one narrow, identity-bound tool. Tool output is already authorization-filtered. Search, profile, memory, connections, introductions, message ranking, conversation summaries, and reply drafts share this flow.

`OpenCodeGoProvider` supports both Go protocols behind the same interface. `glm-5.2` and `kimi-k2.6` route to `chat/completions`; `gpt-5.6-luna` routes to `responses`. Requests include an opaque `x-opencode-session` routing header and never include the API key in logs. Since GLM-5.2 does not need to support native JSON Schema response mode, structured calls append a JSON schema instruction, extract a balanced JSON value, and validate it with Pydantic before any tool runs.

Prompts are versioned under `packages/ai/prompts`. The instruction order is platform policy, application policy, tool policy, request, then delimited untrusted content. AI tools are narrow and permission-aware; SQL, contact dumps, and private person models are never tools. AI drafts are never automatically sent.
