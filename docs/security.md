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
- Blocks are one-directional to create, symmetric in effect, and enforced on every path that
  can create a request — including the agent-to-agent packet endpoint, which never passes
  through dispatch.
- `DELETE /api/account` and `GET /api/account/export` operate only on the caller.
- Responding to a request is a compare-and-set on `status = 'pending'`, so a double click or a
  retry cannot re-decide it or send a second pair of emails.
- One serializer, scoped by viewer: the recipient's evaluation (`compatibility_score`,
  `compatibility_explanation`, `compatibility_breakdown`, `agent_rank`, `agent_custom_note`,
  `matches_active_filter`) is attached only when the caller is the recipient. The sender sees
  what they wrote and the frozen snapshot, not the other agent's assessment of them.

## Scope

The agent has two jobs: learn about its human, and match them with people. Messages outside
that are declined, and declining is cheap.

- Deterministic gates run first (no model call): greetings and opening questions get a canned
  reply; general tasks, artifacts and knowledge questions are labelled `out_of_scope` before
  any discovery or ingestion work.
- Ambiguous turns go to the model classifier, which may also answer `out_of_scope`.
- Rejection requires positive evidence of a general request. A terse self-description
  ("backend engineer, modular synths") is never turned away for lack of personal markers.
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
  marked private. Raw Markdown, the fact ledger and the wiki log never leave the server.
- Contact details are optional and revealed only after an introduction is accepted.
- Agent-to-agent payloads carry no email addresses, tokens, or internal ids beyond display
  identity.
- Account deletion removes rows (cascades) and the wiki mirror directory, and leaves only a
  tombstone holding an email fingerprint, not the address.

## Abuse

DB-backed: daily outreach cap, one pending request per pair (partial unique index), decline
cooldown, daily model-call budget. In-process (or Redis) sliding windows on
auth/chat/outreach/respond. Blocks remove a pair from discovery and inbox. Reports are
token-gated for operator review.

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
bearer tokens are ever moved into cookies.
