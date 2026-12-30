"""DB-backed abuse and cost controls that survive restarts and worker restarts.

Quota state lives in one ``usage_counters`` row per user so checks are a single-row
lock/update instead of aggregate scans over audit tables, and concurrent requests
cannot both spend the same remaining slot.
"""

from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.billing import caps_for_user
from app.core.config import get_settings
from app.core.errors import AppError
from app.models.entities import (
    AIInvocation,
    IntroductionRequest,
    SearchEvent,
    UsageCounter,
    User,
)


def _since(hours: int) -> datetime:
    return datetime.now(timezone.utc) - timedelta(hours=hours)


async def _ensure_counter(db: AsyncSession, user_id: UUID) -> UsageCounter:
    """Create the counter row (bootstrapping from legacy rows once) and reset windows."""
    now = datetime.now(timezone.utc)
    exists = await db.scalar(select(UsageCounter.user_id).where(UsageCounter.user_id == user_id))
    if exists is None:
        day_cutoff = now - timedelta(hours=24)
        month_cutoff = now - timedelta(days=30)
        searches = await db.scalar(
            select(func.count())
            .select_from(SearchEvent)
            .where(SearchEvent.user_id == user_id, SearchEvent.created_at >= day_cutoff)
        ) or 0
        intros = await db.scalar(
            select(func.count())
            .select_from(IntroductionRequest)
            .where(
                IntroductionRequest.sender_id == user_id,
                IntroductionRequest.created_at >= day_cutoff,
            )
        ) or 0
        calls = await db.scalar(
            select(func.count())
            .select_from(AIInvocation)
            .where(AIInvocation.user_id == user_id, AIInvocation.created_at >= day_cutoff)
        ) or 0
        daily_tokens = await db.scalar(
            select(
                func.coalesce(func.sum(AIInvocation.input_tokens), 0)
                + func.coalesce(func.sum(AIInvocation.output_tokens), 0)
            ).where(AIInvocation.user_id == user_id, AIInvocation.created_at >= day_cutoff)
        ) or 0
        monthly_tokens = await db.scalar(
            select(
                func.coalesce(func.sum(AIInvocation.input_tokens), 0)
                + func.coalesce(func.sum(AIInvocation.output_tokens), 0)
            ).where(AIInvocation.user_id == user_id, AIInvocation.created_at >= month_cutoff)
        ) or 0
        await db.execute(
            pg_insert(UsageCounter)
            .values(
                user_id=user_id,
                day_start=now,
                month_start=now,
                searches_used=int(searches),
                intros_used=int(intros),
                calls_used=int(calls),
                daily_tokens_used=int(daily_tokens),
                monthly_tokens_used=int(monthly_tokens),
            )
            .on_conflict_do_nothing(index_elements=["user_id"])
        )
    await db.execute(
        text(
            """
            UPDATE usage_counters
            SET searches_used = CASE WHEN day_start <= :day_cutoff THEN 0 ELSE searches_used END,
                intros_used = CASE WHEN day_start <= :day_cutoff THEN 0 ELSE intros_used END,
                calls_used = CASE WHEN day_start <= :day_cutoff THEN 0 ELSE calls_used END,
                daily_tokens_used = CASE WHEN day_start <= :day_cutoff THEN 0 ELSE daily_tokens_used END,
                day_start = CASE WHEN day_start <= :day_cutoff THEN :now ELSE day_start END,
                monthly_tokens_used = CASE WHEN month_start <= :month_cutoff THEN 0 ELSE monthly_tokens_used END,
                month_start = CASE WHEN month_start <= :month_cutoff THEN :now ELSE month_start END,
                updated_at = :now
            WHERE user_id = :uid
            """
        ),
        {
            "uid": user_id,
            "now": now,
            "day_cutoff": now - timedelta(hours=24),
            "month_cutoff": now - timedelta(days=30),
        },
    )
    row = await db.scalar(
        select(UsageCounter)
        .where(UsageCounter.user_id == user_id)
        .execution_options(populate_existing=True)
    )
    assert row is not None
    return row


async def record_ai_usage(
    db: AsyncSession, user_id: UUID | None, input_tokens: int | None, output_tokens: int | None
) -> None:
    """Account one model invocation against daily/monthly counters (atomic increment)."""
    if user_id is None:
        return
    await _ensure_counter(db, user_id)
    tokens = int(input_tokens or 0) + int(output_tokens or 0)
    await db.execute(
        text(
            """
            UPDATE usage_counters
            SET calls_used = calls_used + 1,
                daily_tokens_used = daily_tokens_used + :tok,
                monthly_tokens_used = monthly_tokens_used + :tok,
                updated_at = :now
            WHERE user_id = :uid
            """
        ),
        {"uid": user_id, "tok": tokens, "now": datetime.now(timezone.utc)},
    )


async def enforce_outreach_daily_cap(db: AsyncSession, sender: User) -> None:
    if sender.unlimited_outreach:
        return
    cap = caps_for_user(sender).intros_per_day
    if cap <= 0:
        return
    row = await _ensure_counter(db, sender.id)
    if row.intros_used >= cap:
        raise AppError(
            429,
            "outreach_daily_limit",
            f"You've reached the daily limit of {cap} introduction requests. Try again tomorrow, or upgrade for a higher limit: https://nameone.ai/pricing",
        )


async def consume_outreach_slot(db: AsyncSession, sender: User) -> bool:
    """Atomically reserve one daily introduction slot; False when the cap is reached."""
    if sender.unlimited_outreach:
        return True
    cap = caps_for_user(sender).intros_per_day
    if cap <= 0:
        return True
    await _ensure_counter(db, sender.id)
    result = await db.execute(
        text(
            """
            UPDATE usage_counters SET intros_used = intros_used + 1, updated_at = :now
            WHERE user_id = :uid AND intros_used < :cap
            RETURNING intros_used
            """
        ),
        {"uid": sender.id, "cap": cap, "now": datetime.now(timezone.utc)},
    )
    return result.scalar_one_or_none() is not None


async def release_outreach_slot(db: AsyncSession, sender: User) -> None:
    """Return a reserved intro slot when the row could not be created (duplicate etc.)."""
    if sender.unlimited_outreach:
        return
    await db.execute(
        text(
            "UPDATE usage_counters SET intros_used = GREATEST(intros_used - 1, 0) "
            "WHERE user_id = :uid"
        ),
        {"uid": sender.id},
    )


async def enforce_llm_budget(
    db: AsyncSession, user: User, *, exempt_recipient: bool = False
) -> None:
    # Recipient-side compatibility evals are exempt (user decision): the sender's
    # caps bound that abuse, and a recipient must never be blocked from being
    # evaluated because of their own usage.
    if exempt_recipient:
        return
    row = await _ensure_counter(db, user.id)
    if row.monthly_tokens_used >= caps_for_user(user).tokens_per_month:
        raise AppError(
            429,
            "llm_budget_exhausted",
            "Your agent has reached its monthly reasoning budget. Try again later.",
        )
    settings = get_settings()
    budget = settings.llm_daily_call_budget
    if budget > 0 and row.calls_used >= budget:
        raise AppError(
            429,
            "llm_budget_exhausted",
            "Your agent has reached its daily reasoning budget. Try again later.",
        )
    token_budget = settings.llm_daily_token_budget
    if token_budget > 0 and row.daily_tokens_used >= token_budget:
        raise AppError(
            429,
            "llm_token_budget_exhausted",
            "Your agent has reached its daily reasoning budget. Try again later.",
        )


async def enforce_discovery_quota(db: AsyncSession, user: User) -> None:
    """Daily search cap (P0.3 enumeration guard). Atomically reserves one search slot."""
    if user.unlimited_outreach:
        return
    cap = caps_for_user(user).searches_per_day
    if cap <= 0:
        return
    await _ensure_counter(db, user.id)
    result = await db.execute(
        text(
            """
            UPDATE usage_counters SET searches_used = searches_used + 1, updated_at = :now
            WHERE user_id = :uid AND searches_used < :cap
            RETURNING searches_used
            """
        ),
        {"uid": user.id, "cap": cap, "now": datetime.now(timezone.utc)},
    )
    if result.scalar_one_or_none() is None:
        raise AppError(
            429,
            "discovery_quota_exceeded",
            f"You've reached today's search limit ({cap}). Try again tomorrow, or upgrade for a higher limit: https://nameone.ai/pricing",
        )


async def blocked_recipient_ids(db: AsyncSession, sender: User) -> set[UUID]:
    """Recipients who declined recently cannot be re-approached during the cooldown."""
    days = get_settings().declined_cooldown_days
    if days <= 0:
        return set()
    rows = await db.scalars(
        select(IntroductionRequest.recipient_id).where(
            IntroductionRequest.sender_id == sender.id,
            IntroductionRequest.status == "declined",
            IntroductionRequest.responded_at >= _since(days * 24),
        )
    )
    return set(rows.all())


async def recipient_contact_block(
    db: AsyncSession, sender: User, recipient_id: UUID
) -> str | None:
    """Return a human-readable reason if this recipient must not be contacted right now."""
    cap = get_settings().pending_per_recipient_cap
    if cap > 0:
        pending = await db.scalar(
            select(func.count())
            .select_from(IntroductionRequest)
            .where(
                IntroductionRequest.sender_id == sender.id,
                IntroductionRequest.recipient_id == recipient_id,
                IntroductionRequest.status == "pending",
            )
        ) or 0
        if pending >= cap:
            return "An introduction request to this person is already pending."
    return None
