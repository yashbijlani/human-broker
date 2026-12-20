"""Idempotency for expensive write endpoints.

A retried POST (network blip, double click, client retry) must not create a duplicate
request or a duplicate LLM charge. Callers pass an `Idempotency-Key` header; the first
response is stored and replayed for the TTL window.
"""

import asyncio
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.errors import AppError
from app.models.entities import IdempotencyKey


def normalize_key(raw: str | None) -> str | None:
    if not raw:
        return None
    key = raw.strip()[:200]
    return key or None


def _now() -> datetime:
    return datetime.now(timezone.utc)


# A NULL-response claim older than this belongs to a crashed owner; take it over.
_STALE_CLAIM_AGE = timedelta(minutes=5)


async def fetch_cached_response(
    db: AsyncSession, user_id, endpoint: str, key: str | None
) -> dict | None:
    """Claim-or-replay: returns the cached response, or None with the key claimed.

    The claim is an INSERT ... ON CONFLICT DO NOTHING with a NULL response, committed
    in its own short transaction before any work. Committing matters: Postgres
    speculatively waits on a concurrent *uncommitted* insert of the same key, so a
    claim left open inside the LLM work transaction blocks the retry inside the INSERT
    itself — long enough to hit the statement timeout (20s < 60s provider timeout) and
    surface a DB error instead of the polling path below. A committed claim lets
    concurrent retries see the row and poll for the winner's stored response (409 if
    it never lands). A check-then-store pair let concurrent retries both execute —
    duplicate LLM charges and side effects.

    A claim whose owner crashed mid-work stays NULL-response forever; a retry may take
    over a claim older than _STALE_CLAIM_AGE (the original owner is presumed dead —
    an LLM turn never legitimately runs that long uncommitted).
    """
    if not key:
        return None
    ttl = timedelta(hours=get_settings().idempotency_ttl_hours)
    for _ in range(100):
        row = await db.scalar(
            select(IdempotencyKey).where(
                IdempotencyKey.user_id == user_id,
                IdempotencyKey.endpoint == endpoint,
                IdempotencyKey.key == key,
            )
        )
        if row is not None and row.created_at < _now() - ttl:
            await db.delete(row)
            await db.flush()
            row = None
        if (
            row is not None
            and row.response is None
            and row.created_at < _now() - _STALE_CLAIM_AGE
        ):
            # Owner crashed mid-work (claim committed, response never stored).
            await db.delete(row)
            await db.flush()
            row = None
        if row is not None:
            if row.response is not None:
                return row.response
            await db.rollback()
            await asyncio.sleep(0.1)
            continue
        inserted = (
            await db.execute(
                pg_insert(IdempotencyKey)
                .values(
                    user_id=user_id,
                    endpoint=endpoint,
                    key=key,
                    status_code=0,
                    response=None,
                )
                .on_conflict_do_nothing(
                    index_elements=["user_id", "endpoint", "key"]
                )
                .returning(IdempotencyKey.id)
            )
        ).scalar_one_or_none()
        if inserted is not None:
            # Commit the claim in its own transaction (see docstring): concurrent
            # retries must find the committed row and poll, not block inside the
            # INSERT on our uncommitted one. store_response fills it in later.
            await db.commit()
            return None
        await db.rollback()
        await asyncio.sleep(0.1)
    raise AppError(
        409,
        "idempotency_in_progress",
        "A request with this idempotency key is still in progress. Please retry.",
    )


async def store_response(
    db: AsyncSession,
    user_id,
    endpoint: str,
    key: str | None,
    response: dict,
    status_code: int = 200,
) -> None:
    if not key:
        return
    # The claim row carries JSONB 'null' (loaded as Python None), not SQL NULL, so the
    # triple alone identifies it; only the claiming caller ever stores.
    updated = await db.execute(
        update(IdempotencyKey)
        .where(
            IdempotencyKey.user_id == user_id,
            IdempotencyKey.endpoint == endpoint,
            IdempotencyKey.key == key,
        )
        .values(response=response, status_code=status_code)
    )
    if not updated.rowcount:
        db.add(
            IdempotencyKey(
                user_id=user_id,
                endpoint=endpoint,
                key=key,
                status_code=status_code,
                response=response,
            )
        )
    await db.flush()
    # Opportunistic cleanup so the table cannot grow without bound.
    ttl_hours = get_settings().idempotency_ttl_hours
    await db.execute(
        delete(IdempotencyKey).where(
            IdempotencyKey.created_at < _now() - timedelta(hours=ttl_hours * 2)
        )
    )
