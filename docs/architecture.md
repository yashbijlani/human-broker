# Architecture

## Runtime shape

```
React SPA (Vite)  ──HTTP/JSON──►  FastAPI (broker)
   Agent Chat                     /api/agent, /api/requests,
   Outgoing Requests              /api/profile, /api/account,
   Incoming Requests              /api/blocks, /api/reports
                                        │
                        ┌───────────────┴────────────────┐
                        │  PersonalAgentEngine           │
                        │  agent/engine.py  (no HTTP)    │
                        │  agent/wiki.py    (profile.md) │
                        │  agent/safety.py  (untrusted)  │
                        │  agent/storage.py (wiki mirror)│
                        └───────────────┬────────────────┘
                                        │
                    ┌───────────────────┴──────────────────┐
                    │ AIGateway → provider (opencode_go /  │
                    │ openai_compatible / mock)            │
                    │ Postgres: profiles, messages,        │
                    │ requests, blocks, reports, telemetry │
                    └──────────────────────────────────────┘
```

The agent engine depends on a database session, a request id and an optional provider — not on
FastAPI. It can be lifted behind a separate service without touching the UI.

## Data ownership

| State | Location | Authoritative |
|---|---|---|
| users, profiles, messages, requests, blocks, reports, telemetry | Postgres / Supabase | yes |
| profile embeddings (`profile_embeddings`, pgvector) | Postgres / Supabase | no — derived index |
| `profile.md`, `log.md`, `raw/*.jsonl` | `data/wiki/<user_id>/` (or disabled) | no — derived mirror |

## Memory model

`profile.md` is a **rendered view**, not the source of truth. Three layers back it:

1. **Raw turns** (`agent_messages` + `raw/conversations.jsonl`) — immutable.
2. **Fact ledger** (`profiles.structured_data.facts`) — append-only facts with `id`,
   `category`, `source_message_ids` (provenance), `confidence`, and `status`
   (`active` / `superseded` + `superseded_by`). Corrections supersede facts; history is kept.
3. **`profile.md`** — rendered from the active facts, capped at ~5.5k chars and 8 bullets per
   section, and the artifact the user approves and other agents receive.

`structured_data` also carries the typed matching index derived from the rendered document:
`location` (canonical metro) and `domains` (systems, ml_ai, design_frontend, investing_gtm,
biotech, climate_energy, security_crypto, hardware_robotics). Manual edits re-derive both, so
ranking never runs on stale fields.

Ingest is **non-lossy**: it parses the existing Markdown (custom headline, hand-written summary,
and non-canonical sections such as `## Availability` survive), merges new facts, and never
rebuilds from structured data alone. If the LLM path fails, the deterministic fallback follows
the same contract.

## Chat pipeline

`POST /api/agent/chat` (optionally with `Idempotency-Key`):

1. Load `profile.md` and recent history; persist the raw turn (DB + `raw/conversations.jsonl`).
2. Classify intent: `ask_memory`, `discover_people`, `manage_incoming`, `greeting`,
   `chat_and_learn`, `out_of_scope` (see **Scope** below).
3. `chat_and_learn` / new personal facts → `ingest_turn_into_wiki` reconciles the fact ledger,
   re-renders the wiki (dedupe, contradiction supersession) and appends to `log.md`.
4. Branch:
   - greeting or out-of-scope → a canned reply; nothing is ingested or written;
   - memory question → return the rendered wiki;
   - discovery → deterministic `SearchCriteria` (the model is only asked to expand a query
     when the first pass is thin) → hybrid recall (Postgres full-text prefilter with canonical
     stems/synonyms, fused via Reciprocal Rank Fusion with pgvector semantic recall) →
     deterministic hybrid scoring (normalized lexical overlap + structured sections + domain
     taxonomy + reciprocal `looking_for` + location) → LLM shortlist with reasons → approval
     gate (first request) or dispatch;
   - incoming instruction → rerank all requests, never dropping any;
   - otherwise → the reply produced during ingestion.

## Scope

The agent has two jobs: learn who its human is, and match them with people. Everything else is
declined, and declining is cheap — in the common case it costs no model call and no write.

1. **Deterministic rejection** (`classify_user_message`). A greeting or opening question
   ("what can you do") is labelled `greeting`. A general-task or artifact request ("write me a
   poem", "find me a joke", "explain how TLS works") is labelled `out_of_scope` *before*
   discovery runs, so it never triggers a pointless recall. A knowledge question with no
   personal context ("why is the sky blue?") is rejected after discovery phrases have had their
   chance. Rejection requires positive evidence of a general request, so a terse
   self-description ("backend engineer, modular synths") falls through to the model instead of
   being turned away, and a question about the user or about meeting people ("why am I bad at
   meeting people?") stays in scope.
2. **Model triage.** Ambiguous turns go to the classifier, which can also answer `out_of_scope`.
   It runs on `AI_FAST_MODEL`.
3. **Persistence gate** (`profile_gained_facts`). An ingest that reports `should_update=true`
   but returns the same document — or one with no new bullets and unchanged prose — is
   discarded. This is the gate that protects `profile.md`, the artifact other agents read, and
   it is the only one that assumes the model may be wrong.

A rejected turn is still persisted and answered, so the conversation never dead-ends; it simply
does not teach the agent anything. There is no topical refusal wall — the guard is on what gets
written, not on what may be said.

## Semantic recall

Discovery fuses two recall channels with Reciprocal Rank Fusion:

- **Lexical**: Postgres full-text search over a generated `search_vector` column
  (`to_tsvector('simple', headline || ' ' || profile_markdown)`) with a GIN index, and query
  terms expanded by the canonical stem/synonym vocabulary. It is a generated column rather
  than an expression index because the ORM sends the regconfig and the separator as bound
  parameters, which Postgres cannot match to an expression index — queries silently fell back
  to a sequential scan.
- **Semantic**: pgvector cosine search over `profile_embeddings`, one row per user, refreshed
  when a profile changes and backfilled on demand (`EMBEDDING_BACKFILL_ON_SEARCH`, or
  `npm run embeddings:backfill`).

Embeddings are optional. With no `AI_EMBEDDING_MODEL` configured, or if pgvector/the table is
unavailable, the semantic channel returns nothing and discovery runs lexically — there is no
mock-vector fallback into a real index. `GET /health` reports `semantic_recall:
enabled|disabled` and startup logs a warning when the model is missing, so a lexical-only
deployment is never a silent surprise. Final ranking always runs through the deterministic
scorer, so an embedding can widen recall but never invent a match. `npm run eval:semantic`
measures lexical vs semantic vs hybrid top-1 against the configured model on lexically
disjoint queries.

## Agent-to-agent protocol

`AgentIntroductionPacket` (`human-broker-a2a/1.0`) carries sender identity, intent, criteria,
an approved **and redacted** `profile.md` snapshot, and the sender agent's reason. The receiving
agent returns `CompatibilityEvaluation` (score, explanation, breakdown). The backend stores both
sides on `introduction_requests`; there is no autonomous negotiation.

The recipient's evaluation runs *after* the request is created: dispatch writes a deterministic
provisional score (`compatibility_status=provisional`) so the sender's search returns in seconds,
then a background task evaluates the request with the recipient's own models and upgrades it to
`evaluated`. A failed or budget-limited evaluation leaves the provisional row in place.

## Request lifecycle

`pending → accepted | declined` by the human only. A partial unique index enforces one pending
request per sender→recipient pair, so concurrent approvals cannot double-send. On acceptance,
optional contact details are revealed to both sides and notification emails are sent. A decline
starts a cooldown that keeps the sender from re-approaching.

Unread indicators are derived from `incoming_seen_at` / `outgoing_seen_at`, updated when the
owner opens the relevant section.

## Trust boundaries

- **Incoming profile text** is untrusted: delimited, sanitized, labelled in prompts, and its
  influence on scores is clamped against a deterministic overlap baseline.
- **Discovery uses only shareable text**: candidate sections are redacted before scoring and
  before they enter a ranking prompt, and a recipient's own sections are redacted in evaluation.
- **Score clamping** means a model can refine a rank but not invent one.
- **Sharing** is per-section redacted before an agent ever sees it.
- **External packets** are rebuilt from server-side identity/profile state.

## Deployment

See [runbook.md](runbook.md). Option C: Caddy (TLS + SPA) → single API container → Supabase.
`migrate` runs Alembic before the API starts; the API refuses production defaults at boot.
