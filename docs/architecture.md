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
| `profile.md`, `log.md`, `raw/*.jsonl` | `data/wiki/<user_id>/` (or disabled) | no — derived mirror |

## Chat pipeline

`POST /api/agent/chat` (optionally with `Idempotency-Key`):

1. Load `profile.md` and recent history; persist the raw turn (DB + `raw/conversations.jsonl`).
2. Classify intent: `ask_memory`, `discover_people`, `manage_incoming`, `chat_and_learn`.
3. `chat_and_learn` / new personal facts → `ingest_turn_into_wiki` rewrites the wiki
   (dedupe, contradiction replacement) and appends to `log.md`.
4. Branch:
   - memory question → return the rendered wiki;
   - discovery → `SearchCriteria` → Postgres full-text prefilter (GIN, `simple` config, cap 50)
     → lexical scoring → LLM shortlist with reasons → approval gate (first request) or dispatch;
   - incoming instruction → rerank all requests, never dropping any;
   - otherwise → the reply produced during ingestion.

## Agent-to-agent protocol

`AgentIntroductionPacket` (`human-broker-a2a/1.0`) carries sender identity, intent, criteria,
an approved **and redacted** `profile.md` snapshot, and the sender agent's reason. The receiving
agent returns `CompatibilityEvaluation` (score, explanation, breakdown). The backend stores both
sides on `introduction_requests`; there is no autonomous negotiation.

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
- **Score clamping** means a model can refine a rank but not invent one.
- **Sharing** is per-section redacted before an agent ever sees it.
- **External packets** are rebuilt from server-side identity/profile state.

## Deployment

See [runbook.md](runbook.md). Option C: Caddy (TLS + SPA) → single API container → Supabase.
`migrate` runs Alembic before the API starts; the API refuses production defaults at boot.
