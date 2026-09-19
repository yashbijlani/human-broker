# Architecture

## Shape

Human Broker is a modular monolith: a Next.js web client, FastAPI application, PostgreSQL 16 + pgvector, and an optional Redis-backed job boundary. HTTP handlers only validate transport concerns; application services own workflows; domain modules own deterministic policy and scoring; repositories own persistence.

```text
Browser → Next.js → FastAPI
                    ├─ auth/session
                    ├─ application services
                    │  ├─ onboarding/person model
                    │  ├─ matching pipeline
                    │  ├─ introductions
                    │  └─ messaging/inbox
                    ├─ deterministic PolicyEngine
                    ├─ repositories → PostgreSQL/pgvector
                    └─ AIProvider → OpenAI-compatible API
```

## Security boundaries

1. Authenticated identity is derived from the signed bearer token.
2. `PolicyEngine` is authoritative and executes before retrieval projection, disclosure, introductions, or messages.
3. Search indexes only context-specific public projections, never private person models.
4. AI receives narrow, already-authorized evidence. Retrieved text is delimited as untrusted data.
5. Explanations are rendered from fact IDs and stored values; generated claims are rejected unless evidence-backed.
6. Contact data is a separate resource and requires an explicit grant.

## Data and projections

Identity, profile, private model, provenance facts, policies, grants, relationships, reputation events, and embeddings are separate tables. Projection types are `public`, `professional`, `service`, `dating`, and `introduction`. Rebuilding a projection creates a searchable document and embedding from facts whose visibility and category permit inclusion.

## Matching

`intent parse → deterministic constraints → authorized projection retrieval → hybrid lexical/vector recall → deterministic scoring → optional structured AI rerank → evidence-grounded explanation`.

Hard constraints and policy decisions cannot be altered by reranking. Ranking weights are configuration. Search sessions persist structured state so follow-ups update constraints without relying only on transcript text.

## AI

`AIProvider` exposes `chat`, `structured_output`, `embed`, and `moderate`. `OpenAICompatibleProvider` and a deterministic local provider implement it. Prompt templates are versioned outside handlers. Large-model work is optional; deterministic fallbacks keep the demo usable without an API key.

## Decisions

- **Modular monolith:** easiest robust prototype; module boundaries permit later extraction.
- **JWT bearer auth:** practical local prototype; replaceable behind `AuthService`.
- **PostgreSQL graph:** indexed relationship edges and recursive/second-degree queries; no graph database yet.
- **Polling messaging:** simpler than WebSockets and adequate for prototype.
- **Redis optional:** jobs execute inline in development behind a dispatcher interface.
- **No public scores:** contextual reputation events remain internal signals.
