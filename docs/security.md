# Security and privacy

## Identity

- Local accounts: Argon2 password hashes (`pwdlib`), HS256 JWT (72h) minted with `JWT_SECRET`
  and an `iss` marker so a deleted account is never re-provisioned from its own token.
- Supabase Auth: HS256 legacy secrets or asymmetric keys verified through JWKS
  (`SUPABASE_URL`). An account is keyed on the token `sub` (`users.auth_subject`), never on the
  email address shown in it.
- Email is only used to link a *first* external identity to a pre-existing local account, and
  only when that account has no password and the mailbox is verified. Verified means
  `email_confirmed_at` from the Supabase Admin API (`SUPABASE_SERVICE_ROLE_KEY`); without that
  key the only accepted evidence is an `email_verified` claim, which access tokens do not carry,
  so the link is refused. A password account is never claimed by a second identity — the request
  fails with `409 email_already_registered`.
- Deletion writes a tombstone (`deleted_identities`: subject plus a SHA-256 email fingerprint,
  never the address). A still-valid Supabase session for a deleted account gets
  `401 account_deleted` instead of being re-provisioned.
- HS256 tokens must carry a known issuer: the local marker or a Supabase project URL.
- Seeded demo and synthetic accounts are refused by password login; only the demo entry
  point may use them.
- Local accounts must confirm their mailbox (single-use, hashed, 24h token) before they
  can send or accept an introduction; Supabase identities arrive verified. Password reset
  uses a 30-minute single-use token and never reveals whether an address exists.
- Signup requires a date of birth and records an 18+ attestation; Google accounts are asked
  once on first sign-in. The date is used for the gate only and is never shared.
- Session persistence: the local JWT (72h) is kept in `localStorage` so sign-in survives
  a browser restart; the Supabase refresh token lives only in the httpOnly `nb_refresh`
  cookie. In production the API is reached same-origin via the `/api` rewrite on
  `nameone.ai`, so that cookie is first-party (not subject to cross-site blocking).
- Every data access is filtered by the authenticated user id. RLS policies exist for
  owner-scoped tables as defense in depth; the API itself uses a service role. Alembic
  revision `0008_security_hardening` and the `supabase/migrations` SQL mirror enable the same
  policies, including read-only RLS on `profile_embeddings`, and the API's `create_all` path is
  not the source of truth for them.

## Startup posture

When `DEBUG=false` the settings validator refuses to boot if `DEMO_MODE` is still true,
`JWT_SECRET` is shorter than 32 characters, `LLM_PROVIDER` is `mock`, or no `LLM_API_KEY` is
set. Silent production hazards — demo surfaces, weak signing, fabricated compatibility scores
from the mock model — become a crash at deploy time rather than a discovery at incident time.

## Authorization

- Incoming requests are readable and actionable only by their recipient.
- Outgoing requests are readable only by their sender.
- Blocks are one-directional to create, symmetric in effect, close the conversation, and hide
  the pair from each other's lists. They are enforced on every path that
  can create a request — including the agent-to-agent packet endpoint, which never passes
  through dispatch.
- `DELETE /api/account` and `GET /api/account/export` operate only on the caller.
- Intent consent: dating introductions reach only recipients with `dating_open` on, and
  recruiter-to-candidate searches only candidates with `open_to_recruiter_contact` on.
  Both default off, are enforced at discovery, at dispatch, and on the external packet
  endpoint, and can be withdrawn at any time. Find-job outreach stays open (the
  recipient can decline). Dating searches also hard-filter on stated gender and age
  band when the query names them and the profile states them.
- Responding to a request is a compare-and-set on `status = 'pending'`, so a double click or a
  retry cannot re-decide it or send a second pair of emails.
- One serializer, scoped by viewer: the recipient's evaluation (`compatibility_score`,
  `compatibility_explanation`, `compatibility_breakdown`, `agent_rank`, `agent_custom_note`,
  `matches_active_filter`) is attached only when the caller is the recipient. The sender sees
  what they wrote, the frozen snapshot of their own profile, and a client-safe snapshot of the
  recipient captured at dispatch — not the other agent's assessment of them.
- The raw search query (`search_intent`, `search_criteria`) is returned only to the sender who
  typed it. The recipient sees the reason their counterpart's agent wrote, so a private search
  ("women in Berlin", a salary floor) is not exposed as data or as a hint in the UI.

## Scope

The agent has two jobs: learn about its human, and match them with people. Messages outside
that are declined, and declining is cheap.

- Deterministic gates run first (no model call): greetings and opening questions get a canned
  reply; general tasks, artifacts and knowledge questions are labelled `out_of_scope` before
  any discovery or ingestion work.
- Ambiguous turns go to the model classifier, which may also answer `out_of_scope`.
- Rejection requires positive evidence of a general request. A terse self-description
  ("backend engineer, modular synths") is never turned away for lack of personal markers.
- Reports can quote a specific message; the text is frozen into the report row so later
  deletion cannot erase the evidence.
- The last gate is on persistence, not conversation: an ingest that reports `should_update`
  without adding a fact is discarded, so `profile.md` — the artifact other agents read — cannot
  be polluted by an off-topic turn. Rejected turns are still stored as messages and answered.

## Untrusted content

Other users' shared summaries and reasons are attacker-controlled text. Defenses:

1. Delimited in `<untrusted_*_data>` blocks with an explicit instruction contract. This
   applies to `sender_reason` and `search_intent` in evaluation prompts, not only to profiles.
2. Sanitizer strips instruction-like lines, delimiter escapes, and code fences; bounds length.
   `sender_reason` and `search_intent` are sanitized when they are written (dispatch and the
   external packet endpoint), so the stored row is already the version every reader sees.
3. Compatibility/match scores are blended 50/50 with a deterministic keyword-overlap baseline
   and hard-capped (±20 compatibility, ±15 match).
4. External packets ignore client-supplied profile text entirely.

## Sharing and privacy

- A client-safe profile summary is shared only after explicit approval, and only the sections not
  marked private. Raw Markdown, the fact ledger and the wiki log never leave the server. The
  document itself is capped at 5,500 characters in code, so a model that ignores the prompt
  budget cannot widen what is shared.
- Outreach is a draft until the human sends it. Auto-send is opt-in per account, and a chat
  instruction can only trim or send the shortlist the human was shown.
- Contact details are optional and revealed only after an introduction is accepted.
- Human-to-human threads exist only for accepted introductions, are readable and writable
  only by the two participants, and close when either side blocks the other. Blocked pairs
  disappear from outgoing lists and the chat inbox, and their threads stop accepting reads
  or writes. Streams are capped per account and release their database connection first.
- Agent-to-agent payloads carry no email addresses, tokens, or internal ids beyond display
  identity.
- Account deletion removes rows (cascades) and the wiki mirror directory, and leaves only a
  tombstone holding an email fingerprint, not the address.

## Abuse

DB-backed: daily outreach cap, one pending request per pair (partial unique index), decline
cooldown, daily model-call budget. In-process (or Redis) sliding windows on
auth/chat/outreach/respond/read, plus a per-address daily signup cap. Blocks remove a pair from
discovery and inbox. Reports are token-gated for operator review (constant-time comparison).

## Availability

The cheapest attack on this product is not theft — it is making the agent unavailable. Model
calls and password hashing are the two operations that cost real money and CPU, so both are
bounded.

- **Request size.** A body larger than `MAX_REQUEST_BYTES` (256 KiB) is refused with `413
  request_too_large` by an ASGI middleware that answers before the framework buffers it, for
  both declared `Content-Length` and chunked uploads. There is no upload endpoint: every
  legitimate body is a small JSON document.
- **Model concurrency.** Every provider call takes a process-wide slot (`LLM_MAX_CONCURRENCY`)
  and a per-user slot (`LLM_MAX_CONCURRENCY_PER_USER`). A request that cannot acquire one within
  `LLM_QUEUE_TIMEOUT_S` gets `503 ai_busy` instead of queueing without a bound. The same
  per-address limiter that slows login also caps Argon2 work; the auth bucket additionally has
  a single global ceiling, so rotating or spoofing addresses does not multiply capacity.
- **Database.** Connections carry `statement_timeout` (20s) and
  `idle_in_transaction_session_timeout` (180s, above the 60s provider timeout so a slow
  model call is not killed mid-transaction); the pool acquires with a 10s timeout. A pathological
  query or a stalled request fails instead of pinning a connection and a worker forever.
- **Client address.** `X-Forwarded-For` is read from the right-most hop (the one the edge
  appended) when `TRUST_PROXY_HEADERS=true`. Set it to false when the API is reachable
  directly, otherwise a client can choose its own limiter key.
- **Bounded prompts.** Inbox re-ranking sends at most 25 requests (2k characters of profile
  each) to the model; every request past that page keeps a deterministic rank, so nothing is
  hidden. Discovery scores a prefiltered pool and never re-tokenises the query per candidate.
- **Ranking writes.** Re-numbering an inbox is one window-function `UPDATE`, not a read of
  every row plus one write per row on every dispatch.
- **Health checks.** `/health` is cached for two seconds and its probe is time-boxed, so polling
  it cannot drain the pool.
- **Retention.** Growth is bounded where it is written, not by a cron: a human thread keeps
  its newest `CONVERSATION_MESSAGE_RETENTION` messages (500), a second open report about the
  same person is refused (`409 already_reported`), and expired or spent email tokens are
  deleted when a new one is issued. Closed reports older than `REPORT_RETENTION_DAYS` (180)
  and model-call records older than `AI_INVOCATION_RETENTION_DAYS` (30) are pruned on write,
  so no table grows without a ceiling on a free-tier database.
- **Container.** The image runs as an unprivileged user and `.dockerignore` keeps `.env`,
  virtualenvs and `node_modules` out of the build context.

## Read state

`incoming_seen_at` / `outgoing_seen_at` drive unread indicators. They are bookkeeping
timestamps only — no content is derived from them and they are never exposed to other users.

## Concurrency

Dispatch writes inside a savepoint and treats a unique violation as "already contacted", so a
double-submit or two concurrent approvals cannot duplicate outreach.

## Email

Notifications are opt-in per account and include a signed, expiring unsubscribe link plus
`List-Unsubscribe` / `List-Unsubscribe-Post` headers, so one click from a mail client disables
them without a session. `PUBLIC_BASE_URL` must be set for the links to appear; without it the
preference toggle in Account is the only path.

## Secrets and logs

- Keys live in `.env`/`.env.prod` (gitignored); the browser receives no provider credentials.
- Logs carry request id, route, status, duration, and error type — never prompt or profile content.
- `SENTRY_DSN` enables error reporting with PII disabled.

## Known gaps

Email verification/password reset (to be delegated to Supabase Auth), moderation of profile
content beyond reporting, per-field contact consent granularity, and CSRF/cookie hardening if
bearer tokens are ever moved into cookies. Rate limits are per process: running more than one
worker without `REDIS_URL` multiplies every ceiling by the worker count.
