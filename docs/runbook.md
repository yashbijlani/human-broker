# Operations Runbook

## Environments

| Environment | Purpose | Configuration |
|---|---|---|
| Local | Development | `.env` with `DEBUG=true`, `DEMO_MODE=true` |
| Staging | Two-user QA, demos | Same image, `.env.staging` with `DEMO_MODE=true`, `DEBUG=true` |
| Production | Real users | `.env.prod` with `DEMO_MODE=false`, `DEBUG=false` |

`DEBUG=false` plus `DEMO_MODE=true` is rejected at boot by design; staging runs with
`DEBUG=true` so the demo switcher and seeded personas are available.

Staging is the **only** environment that seeds personas. Run it on a small VM with its own
Supabase project so production data is never touched:

```bash
cp .env.prod.example .env.staging
# set DEMO_MODE=true, DEBUG=true, a separate DATABASE_URL and a separate DOMAIN
npm run build
docker compose -f deploy/docker-compose.prod.yml --env-file .env.staging up -d --build
```

## Deploy

```bash
git pull
npm run build
docker compose -f deploy/docker-compose.prod.yml --env-file .env.prod up -d --build
```

The `migrate` service runs `alembic upgrade head` and must finish before `api` starts.
Migrations are idempotent, so a re-run is safe. Verify afterwards:

```bash
curl -fsS https://$DOMAIN/api/health
curl -fsS https://$DOMAIN/api/auth/demo-users   # must be {"demo_users":[]} in production
```

If the API container exits immediately, read `docker compose logs api`: with `DEBUG=false` it
refuses to start when `DEMO_MODE=true` or `JWT_SECRET` is shorter than 32 characters. That is
intentional; fix the environment rather than loosening the check.

## Backups and restore drill

Supabase takes daily backups; the wiki mirror on the Docker volume is **derived** and does
not need backing up. Once per quarter, prove the backup works:

1. Create a scratch Supabase project (or a local `pg_dump` restore target).
2. Restore the latest backup into it.
3. Point a throwaway API container at the restored `DATABASE_URL`:
   `docker run --rm -e DATABASE_URL=... -e DEMO_MODE=false human-broker-api:test`
4. Verify `/health` returns `{"status":"ok","database":"ok"}` and a known user can sign in
   and read their outgoing requests.
5. Rebuild the wiki mirror if needed (`WIKI_STORAGE_BACKEND=disk` and any `profile.md`
   edit will re-sync; the database copy is authoritative).
6. Record duration and result in this file.

An untested backup is not a backup.

### Drill log

| Date | Result | Notes |
|---|---|---|
| 2026-11-30 | **Pass** | `pg_dump` → restore into a scratch DB (1s, 10 users / 9 requests), prod-mode API container against it returned healthy, authenticated `/auth/me` and `/api/requests/incoming` with real data. Scratch DBs removed afterwards. |

## Cost and usage

```bash
npm run costs            # 7-day table from ai_invocations: calls, tokens, failures
```

Watch for: a spike in `failures` (provider incidents), one user dominating calls (raise
`LLM_DAILY_CALL_BUDGET` only deliberately), and p95 latency creeping past the 60s provider
timeout.

## Rate-limit and abuse tuning

| Setting | Effect |
|---|---|
| `OUTREACH_DAILY_CAP` | Introductions one user can send per 24h |
| `PENDING_PER_RECIPIENT_CAP` | Unanswered requests per sender→recipient pair |
| `DECLINED_COOLDOWN_DAYS` | How long a declined recipient is excluded from discovery |
| `LLM_DAILY_CALL_BUDGET` | Model calls per user per 24h |
| `CHAT_RATE_LIMIT_*` | Sliding window per process |

Limits are DB-backed and survive restarts. The in-memory rate limiter is per process — when
running more than one replica, replace `MemoryLimiter` with a Redis implementation.

## Incidents

| Symptom | Check | Action |
|---|---|---|
| `/health` returns 503 | Supabase status, connection limits | Suspend traffic, verify `DATABASE_URL` / pooler port |
| 502 `ai_provider_unavailable` | Provider status page, `ai_invocations.error_code` | Wait or switch provider env vars; users see an error banner, never fake scores |
| 429 storms | `rate_limited` buckets in logs | Confirm it's abuse, not a too-tight limit |
| Signups failing with 503 | API logs `database_error` | Inspect `error_type`; never echo SQL to clients |
| Emails not arriving | `notification_failed` logs, provider dashboard | Notifications are best-effort; the inbox remains the source of truth |

## Key rotation

1. Generate a new `JWT_SECRET` (`openssl rand -hex 32`).
2. Deploy, then note that existing sessions are invalidated (users re-authenticate).
3. Rotate the LLM key and Supabase service key in the provider dashboard, update `.env.prod`,
   and restart the API container.
