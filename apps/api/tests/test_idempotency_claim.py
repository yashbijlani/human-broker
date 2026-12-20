"""Idempotency claim semantics: committed claim, stale takeover, replay.

Regression coverage for the claim-commit fix: the claim row must be visible to
other sessions BEFORE the (long) work transaction runs, so a concurrent retry
polls instead of blocking inside the INSERT until the statement timeout.
"""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import delete, select, update

from app.api.deps import provision_user_records
from app.core.database import SessionLocal, engine
from app.core.idempotency import fetch_cached_response, store_response
from app.models.entities import IdempotencyKey, Profile, User

ENDPOINT = "agent.chat"


async def _provision(db, name: str) -> User:
    user = await provision_user_records(
        db,
        f"idem-{uuid.uuid4().hex[:10]}@test.local",
        name,
        password_hash="x",
    )
    await db.commit()
    return user


async def _cleanup(db, user_id) -> None:
    await db.execute(delete(IdempotencyKey).where(IdempotencyKey.user_id == user_id))
    await db.execute(delete(Profile).where(Profile.user_id == user_id))
    user = await db.get(User, user_id)
    if user:
        await db.delete(user)
    await db.commit()


async def _row(db, user_id, key: str) -> IdempotencyKey | None:
    return await db.scalar(
        select(IdempotencyKey).where(
            IdempotencyKey.user_id == user_id,
            IdempotencyKey.endpoint == ENDPOINT,
            IdempotencyKey.key == key,
        )
    )


@pytest.mark.asyncio
async def test_claim_is_committed_before_work():
    await engine.dispose()
    key = f"claim-{uuid.uuid4()}"
    async with SessionLocal() as db:
        user = await _provision(db, "Claim Tester")
        try:
            # First caller claims and proceeds (None = do the work).
            assert await fetch_cached_response(db, user.id, ENDPOINT, key) is None
            # A separate session must already see the committed claim row,
            # before any store_response/work commit happens.
            async with SessionLocal() as other:
                row = await _row(other, user.id, key)
                assert row is not None
                assert row.response is None
        finally:
            await _cleanup(db, user.id)


@pytest.mark.asyncio
async def test_stale_null_claim_is_taken_over():
    await engine.dispose()
    key = f"stale-{uuid.uuid4()}"
    async with SessionLocal() as db:
        user = await _provision(db, "Stale Tester")
        try:
            assert await fetch_cached_response(db, user.id, ENDPOINT, key) is None
            # Owner "crashed": backdate the claim past the stale horizon.
            await db.execute(
                update(IdempotencyKey)
                .where(IdempotencyKey.user_id == user.id, IdempotencyKey.key == key)
                .values(created_at=datetime.now(timezone.utc) - timedelta(minutes=10))
            )
            await db.commit()
            # A retry takes over instead of polling forever on a dead claim.
            assert await fetch_cached_response(db, user.id, ENDPOINT, key) is None
            async with SessionLocal() as other:
                row = await _row(other, user.id, key)
                assert row is not None
                assert row.created_at > datetime.now(timezone.utc) - timedelta(minutes=1)
        finally:
            await _cleanup(db, user.id)


@pytest.mark.asyncio
async def test_completed_response_replays():
    await engine.dispose()
    key = f"done-{uuid.uuid4()}"
    async with SessionLocal() as db:
        user = await _provision(db, "Replay Tester")
        try:
            assert await fetch_cached_response(db, user.id, ENDPOINT, key) is None
            await store_response(db, user.id, ENDPOINT, key, {"ok": True})
            await db.commit()
            async with SessionLocal() as other:
                assert await fetch_cached_response(other, user.id, ENDPOINT, key) == {
                    "ok": True
                }
        finally:
            await _cleanup(db, user.id)
