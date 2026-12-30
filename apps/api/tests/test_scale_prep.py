"""Scale-prep slice: atomic quota counters, SQL query filters, retention sweep."""

import uuid
from datetime import date, datetime, timedelta, timezone

import pytest
from sqlalchemy import delete, select

from app.agent.discovery import lexical_recall
from app.agent.text import build_search_criteria
from app.api.deps import provision_user_records
from app.core.abuse import (
    consume_outreach_slot,
    enforce_discovery_quota,
    enforce_llm_budget,
    record_ai_usage,
)
from app.core.database import SessionLocal, engine as db_engine
from app.core.errors import AppError
from app.models.entities import (
    AIInvocation,
    EmailToken,
    IdempotencyKey,
    Profile,
    ProfileImpression,
    SearchEvent,
    UsageCounter,
    User,
)
from app.services.retention import run_retention_cleanup


async def _provision(db, name: str) -> User:
    user = await provision_user_records(
        db, f"scale-{uuid.uuid4().hex[:10]}@test.local", name, password_hash="x"
    )
    user.email_verified_at = datetime.now(timezone.utc)
    user.date_of_birth = date(1992, 3, 1)
    user.adult_attested_at = datetime.now(timezone.utc)
    await db.flush()
    return user


async def _complete_profile(db, user: User, markdown: str) -> Profile:
    from app.agent.engine import PersonalAgentEngine

    engine = PersonalAgentEngine(db=db)
    profile = await engine.ensure_profile(user)
    profile.profile_markdown = markdown
    profile.headline = markdown.splitlines()[0].lstrip("# ")[:120]
    profile.profile_approved = True
    await db.flush()
    return profile


@pytest.mark.asyncio
async def test_atomic_usage_counters_and_window_reset():
    await db_engine.dispose()
    async with SessionLocal() as db:
        user = await _provision(db, "Counter User")
        try:
            await enforce_discovery_quota(db, user)
            counter = await db.scalar(
                select(UsageCounter)
                .where(UsageCounter.user_id == user.id)
                .execution_options(populate_existing=True)
            )
            assert counter is not None and counter.searches_used == 1

            now = datetime.now(timezone.utc)
            counter.searches_used = 25
            counter.intros_used = 4
            counter.calls_used = 2
            counter.monthly_tokens_used = 3_000_000
            counter.day_start = now
            counter.month_start = now
            await db.flush()
            with pytest.raises(AppError) as exc:
                await enforce_discovery_quota(db, user)
            assert exc.value.code == "discovery_quota_exceeded"

            # Expired windows reset lazily on the next counter touch.
            counter.day_start = now - timedelta(days=2)
            counter.month_start = now - timedelta(days=40)
            await db.flush()
            await enforce_llm_budget(db, user)
            counter = await db.scalar(
                select(UsageCounter)
                .where(UsageCounter.user_id == user.id)
                .execution_options(populate_existing=True)
            )
            assert counter.searches_used == 0
            assert counter.intros_used == 0
            assert counter.monthly_tokens_used == 0

            await record_ai_usage(db, user.id, 1000, 500)
            counter = await db.scalar(
                select(UsageCounter)
                .where(UsageCounter.user_id == user.id)
                .execution_options(populate_existing=True)
            )
            assert counter.calls_used == 1
            assert counter.monthly_tokens_used == 1500

            counter.intros_used = 4
            await db.flush()
            assert await consume_outreach_slot(db, user) is True
            assert await consume_outreach_slot(db, user) is False
        finally:
            await db.rollback()
            await db.execute(delete(User).where(User.id == user.id))
            await db.commit()


@pytest.mark.asyncio
async def test_lexical_recall_pushes_typed_query_filters_to_sql():
    await db_engine.dispose()
    async with SessionLocal() as db:
        searcher = await _provision(db, "Filter Searcher")
        junior = await _provision(db, "Filter Junior")
        hybrid = await _provision(db, "Filter Hybrid")
        unknown = await _provision(db, "Filter Unknown")
        ids = [searcher.id, junior.id, hybrid.id, unknown.id]
        try:
            await _complete_profile(
                db, searcher, "# Filter Searcher\n\nProduct designer in Berlin."
            )
            base = (
                "# {name}\n\nZygomorphic systems engineer building "
                "quantumfrobnicator backends."
            )
            await _complete_profile(db, junior, base.format(name="Filter Junior"))
            await _complete_profile(db, hybrid, base.format(name="Filter Hybrid"))
            await _complete_profile(db, unknown, base.format(name="Filter Unknown"))
            p_junior = await db.scalar(
                select(Profile).where(Profile.user_id == junior.id)
            )
            p_junior.seniority = "junior"
            p_hybrid = await db.scalar(
                select(Profile).where(Profile.user_id == hybrid.id)
            )
            p_hybrid.remote_preference = "hybrid"
            query = "senior remote zygomorphic quantumfrobnicator"
            criteria = build_search_criteria(query)
            assert criteria.seniority == "senior"
            assert criteria.remote == "remote"
            await db.flush()
            rows = await lexical_recall(
                db, query, searcher.id, criteria=criteria
            )
            found = {u.id for u, _ in rows}
            assert unknown.id in found
            assert junior.id not in found
            assert hybrid.id not in found
            # Without criteria both typed mismatches are still recalled (Python gate).
            rows_unfiltered = await lexical_recall(
                db, query, searcher.id
            )
            found_unfiltered = {u.id for u, _ in rows_unfiltered}
            assert junior.id in found_unfiltered
            assert hybrid.id in found_unfiltered
        finally:
            await db.rollback()
            await db.execute(delete(User).where(User.id.in_(ids)))
            await db.commit()


@pytest.mark.asyncio
async def test_retention_sweep_drops_old_rows_and_keeps_recent():
    await db_engine.dispose()
    max_days = 400
    async with SessionLocal() as db:
        user = await _provision(db, "Retention User")
        other = await _provision(db, "Retention Other")
        ids = [user.id, other.id]
        now = datetime.now(timezone.utc)
        old = now - timedelta(days=max_days)
        try:
            db.add_all(
                [
                    ProfileImpression(
                        viewer_id=user.id,
                        profile_user_id=other.id,
                        created_at=old,
                    ),
                    ProfileImpression(
                        viewer_id=user.id,
                        profile_user_id=other.id,
                        created_at=now,
                    ),
                    SearchEvent(
                        user_id=user.id,
                        query_hash="a" * 64,
                        created_at=old,
                    ),
                    SearchEvent(
                        user_id=user.id,
                        query_hash="b" * 64,
                        created_at=now,
                    ),
                    AIInvocation(
                        user_id=user.id,
                        provider="mock",
                        model="m",
                        operation="chat",
                        latency_ms=1,
                        success=True,
                        metadata_={},
                        created_at=old,
                    ),
                    AIInvocation(
                        user_id=user.id,
                        provider="mock",
                        model="m",
                        operation="chat",
                        latency_ms=1,
                        success=True,
                        metadata_={},
                        created_at=now,
                    ),
                    EmailToken(
                        user_id=user.id,
                        purpose="verify",
                        token_hash="c" * 64,
                        expires_at=now - timedelta(days=3),
                    ),
                    EmailToken(
                        user_id=user.id,
                        purpose="verify",
                        token_hash="d" * 64,
                        expires_at=now + timedelta(days=1),
                    ),
                    IdempotencyKey(
                        user_id=user.id,
                        endpoint="agent.chat",
                        key="old-key",
                        created_at=old,
                    ),
                    IdempotencyKey(
                        user_id=user.id,
                        endpoint="agent.chat",
                        key="new-key",
                        created_at=now,
                    ),
                ]
            )
            await db.commit()
            await run_retention_cleanup()
            await db.rollback()
            async with SessionLocal() as check:
                impressions = (
                    await check.scalars(
                        select(ProfileImpression).where(
                            ProfileImpression.viewer_id == user.id
                        )
                    )
                ).all()
                assert (
                    len(impressions) == 1
                    and (now - impressions[0].created_at).days < 1
                )
                events = (
                    await check.scalars(
                        select(SearchEvent).where(SearchEvent.user_id == user.id)
                    )
                ).all()
                assert len(events) == 1 and events[0].query_hash == "b" * 64
                invocations = (
                    await check.scalars(
                        select(AIInvocation).where(AIInvocation.user_id == user.id)
                    )
                ).all()
                assert (
                    len(invocations) == 1
                    and (now - invocations[0].created_at).days < 1
                )
                tokens = (
                    await check.scalars(
                        select(EmailToken).where(EmailToken.user_id == user.id)
                    )
                ).all()
                assert [t.token_hash for t in tokens] == ["d" * 64]
                keys = (
                    await check.scalars(
                        select(IdempotencyKey.key).where(
                            IdempotencyKey.user_id == user.id
                        )
                    )
                ).all()
                assert keys == ["new-key"]
        finally:
            await db.rollback()
            await db.execute(
                delete(AIInvocation).where(AIInvocation.user_id.in_(ids))
            )
            await db.execute(
                delete(ProfileImpression).where(
                    ProfileImpression.viewer_id.in_(ids)
                    | ProfileImpression.profile_user_id.in_(ids)
                )
            )
            await db.execute(delete(SearchEvent).where(SearchEvent.user_id.in_(ids)))
            await db.execute(delete(EmailToken).where(EmailToken.user_id.in_(ids)))
            await db.execute(
                delete(IdempotencyKey).where(IdempotencyKey.user_id.in_(ids))
            )
            await db.execute(delete(User).where(User.id.in_(ids)))
            await db.commit()
