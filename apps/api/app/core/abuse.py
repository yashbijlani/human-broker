"""DB-backed abuse and cost controls that survive restarts and worker restarts."""

from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.errors import AppError
from app.models.entities import AIInvocation, IntroductionRequest, SearchEvent, User


def _since(hours: int) -> datetime:
    return datetime.now(timezone.utc) - timedelta(hours=hours)


async def enforce_outreach_daily_cap(db: AsyncSession, sender: User) -> None:
    if sender.unlimited_outreach:
        return
    cap = get_settings().outreach_daily_cap
    if cap <= 0:
        return
    used = await db.scalar(
        select(func.count())
        .select_from(IntroductionRequest)
        .where(
            IntroductionRequest.sender_id == sender.id,
            IntroductionRequest.created_at >= _since(24),
        )
    ) or 0
    if used >= cap:
        raise AppError(
            429,
            "outreach_daily_limit",
            f"You've reached the daily limit of {cap} introduction requests. Try again tomorrow.",
        )


async def enforce_llm_budget(db: AsyncSession, user: User) -> None:
    budget = get_settings().llm_daily_call_budget
    if budget <= 0:
        return
    used = await db.scalar(
        select(func.count())
        .select_from(AIInvocation)
        .where(
            AIInvocation.user_id == user.id,
            AIInvocation.created_at >= _since(24),
        )
    ) or 0
    if used >= budget:
        raise AppError(
            429,
            "llm_budget_exhausted",
            "Your agent has reached its daily reasoning budget. Try again later.",
        )
    token_budget = get_settings().llm_daily_token_budget
    if token_budget > 0:
        tokens = await db.scalar(
            select(
                func.coalesce(func.sum(AIInvocation.input_tokens), 0)
                + func.coalesce(func.sum(AIInvocation.output_tokens), 0)
            ).where(
                AIInvocation.user_id == user.id,
                AIInvocation.created_at >= _since(24),
            )
        ) or 0
        if int(tokens) >= token_budget:
            raise AppError(
                429,
                "llm_token_budget_exhausted",
                "Your agent has reached its daily reasoning budget. Try again later.",
            )


async def enforce_discovery_quota(db: AsyncSession, user: User) -> None:
    """Daily search cap (P0.3 enumeration guard). Counts recorded search events."""
    if user.unlimited_outreach:
        return
    cap = get_settings().discovery_daily_search_cap
    if cap <= 0:
        return
    used = await db.scalar(
        select(func.count())
        .select_from(SearchEvent)
        .where(
            SearchEvent.user_id == user.id,
            SearchEvent.created_at >= _since(24),
        )
    ) or 0
    if used >= cap:
        raise AppError(
            429,
            "discovery_quota_exceeded",
            f"You've reached today's search limit ({cap}). Try again tomorrow.",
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
            IntroductionRequest.created_at >= _since(days * 24),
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
