"""Idempotency for expensive write endpoints.

A retried POST (network blip, double click, client retry) must not create a duplicate
request or a duplicate LLM charge. Callers pass an `Idempotency-Key` header; the first
response is stored and replayed for the TTL window.
"""

from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.models.entities import IdempotencyKey


def normalize_key(raw: str | None) -> str | None:
    if not raw:
        return None
    key = raw.strip()[:200]
    return key or None


def _now() -> datetime:
    return datetime.now(timezone.utc)


async def fetch_cached_response(
    db: AsyncSession, user_id, endpoint: str, key: str | None
) -> dict | None:
    if not key:
        return None
    ttl = timedelta(hours=get_settings().idempotency_ttl_hours)
    row = await db.scalar(
        select(IdempotencyKey).where(
            IdempotencyKey.user_id == user_id,
            IdempotencyKey.endpoint == endpoint,
            IdempotencyKey.key == key,
        )
    )
    if not row:
        return None
    if row.created_at < _now() - ttl:
        await db.delete(row)
        await db.flush()
        return None
    return row.response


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
