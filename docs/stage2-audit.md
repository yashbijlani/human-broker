# Stage 2 audit

Date: 2026-09-18

## Existing system

The repository is a monorepo with a Next.js 15 client (`apps/web`), FastAPI/SQLAlchemy API (`apps/api`), PostgreSQL + optional Redis compose services, deterministic seed generator, unit tests, and a small evaluation runner.

### Frontend routes

- `/`: active Broker-like people search UI.
- `/ask`: redundant route, already redirected to `/` during the initial UI consolidation.
- `/inbox`: static placeholder copy; no data loading or actions.
- `/introductions`: static placeholder copy; no data loading or actions.
- `/me`: four static cards; profile, memory, and privacy controls are not wired.
- `/onboarding`: calls the onboarding API and shows newly extracted facts.
- `/api/[...path]`: same-origin proxy to FastAPI.

### Backend routes

- Auth: signup/login.
- Me: account/profile read, profile update, person model read, fact update/delete, policy read/update.
- Onboarding: message ingestion with deterministic sentence extraction.
- People search: structured state, projection selection, deterministic policy filtering and ranking.
- Introductions: create/list/accept/decline/request-more-context.
- Conversations: list/read/send with membership checks.
- AI helpers: summary/draft/triage endpoints, but summary and draft are templates rather than model calls.
- Feedback: contextual introduction events.

### Data model

Strong existing separation exists between users, profiles, private person models, provenance facts, interaction policies, privacy grants, projections, search sessions, relationships, introductions, conversations/messages, reputation, blocks/reports, and product events. Search embeddings are currently JSON, not a native pgvector column. There was no durable Broker transcript/state, dedicated memory entity, or AI operation telemetry entity.

### AI implementation

A useful provider interface (`chat`, `structured_output`, `embed`, `moderate`) and OpenAI-compatible implementation existed. It was not wired into user-facing workflows. A deterministic provider returned generic text, while intent parsing, onboarding extraction, summaries, drafts, and triage were deterministic or hard-coded. No provider telemetry or evaluator-model role existed.

## What worked before Stage 2

- Deterministic seed of 120 fictional people.
- Server-side policy primitives and separate policy dimensions.
- Context-specific search projection records.
- Structured search intent and follow-up session IDs.
- Deterministic candidate filters/scoring and evidence-grounded reasons.
- Basic introduction acceptance creating a conversation and message grant.
- Conversation membership authorization.
- Own fact correction/deletion and policy persistence APIs.
- Contact privacy and prompt-injection projection unit tests.
- Development auth bypass, guarded by both debug and explicit bypass flags.

## Broken or incomplete

- Broker did not call an LLM and was only a people-search form.
- Candidate actions in the UI did nothing.
- `can_request_introduction` was initially presented optimistically in search results rather than computed per target (subsequently corrected).
- No Broker tool registry or durable Broker state/transcript.
- Inbox AI returned string templates and did not classify/action messages robustly.
- No seeded inbox conversations, making inbox behavior impossible to demo.
- `/me`, `/inbox`, and `/introductions` were mostly placeholders.
- Memory was conflated with person facts; no proposal/approval lifecycle.
- Privacy PATCH accepted a raw dictionary and lacked enum/schema validation.
- Search queried stored projections but did not execute PostgreSQL FTS ranking or native pgvector similarity.
- No AI usage/latency/error records.
- No AI Lab.
- Browser/API host differences caused CORS failures; a same-origin proxy now addresses this.
- PostgreSQL being offline previously surfaced as a generic 500; it now returns an actionable 503.

## Reuse plan

Keep the domain policy engine, entity separation, introduction/message workflows, projection model, deterministic scorer, provider abstraction, seed identities, and evidence objects. Add a Broker orchestration layer over narrow tools; make AI configuration mandatory for Broker model operations; persist Broker state, memory proposals/items, and AI telemetry; wire existing APIs into functional Me and Connections surfaces; expose message functionality through Broker rather than primary Inbox navigation.

## Stage 2 changes completed

- The main UI now calls `/broker/message`; `/ask` and `/inbox` redirect to the Broker.
- Added schema-constrained Broker planning, server-owned candidate/conversation references, and an identity-bound tool registry.
- Added durable Broker sessions, memory proposals, AI operation telemetry, and native `vector(64)` projections with HNSW indexing.
- Replaced template conversation summaries/drafts with real AI Gateway calls.
- Added functional AI profile editing, memory approval/removal, privacy controls, and introduction handling.
- Added a development-only AI Lab, JSON metrics, evaluator-model runner, and red-team case generator.
- Added a seeded inbox and product events for searches, introductions, message opens/replies, and model corrections.

## OpenCode Go validation

The configured `opencode_go` provider was tested against the live service. `glm-5.2` returned exactly `BROKER TEST OK` through `/chat/completions`, and the browser proxy → FastAPI → Broker → AI Gateway flow returned five ranked candidates for “Find me an investor interested in AI infrastructure.” Protocol routing tests also cover the Responses endpoint selected for `gpt-5.6-luna`.

## Remaining limitations

Geographic radius filtering remains city-based. The 64-dimensional deterministic seed embedding enables reproducible pgvector retrieval without requiring OpenCode Go to provide embeddings, but production should migrate to a dedicated embedding model and its native dimension. Mutual-connection path calculation and generated projection refresh jobs remain incomplete. The evaluator-model runner requires cases containing captured Broker responses.
