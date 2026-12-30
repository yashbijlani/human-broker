"""Periodic retention sweep for time-series/audit tables.

Runs from the worker instead of opportunistically inside request transactions, so request
paths stay read/write-light and old rows are dropped in bounded batches by age.
"""

from datetime import datetime, timedelta, timezone

from sqlalchemy import delete

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.models.entities import (
    AIInvocation,
    EmailToken,
    IdempotencyKey,
    ProfileImpression,
    Report,
    SearchEvent,
)


async def run_retention_cleanup() -> dict[str, int]:
    settings = get_settings()
    now = datetime.now(timezone.utc)
    counts: dict[str, int] = {}
    async with SessionLocal() as db:
        deletions = [
            (
                "profile_impressions",
                delete(ProfileImpression).where(
                    ProfileImpression.created_at
                    < now - timedelta(days=settings.search_audit_retention_days)
                ),
            ),
            (
                "search_events",
                delete(SearchEvent).where(
                    SearchEvent.created_at
                    < now - timedelta(days=settings.search_event_retention_days)
                ),
            ),
            (
                "ai_invocations",
                delete(AIInvocation).where(
                    AIInvocation.created_at
                    < now - timedelta(days=settings.ai_invocation_retention_days)
                ),
            ),
            (
                "idempotency_keys",
                delete(IdempotencyKey).where(
                    IdempotencyKey.created_at
                    < now - timedelta(hours=settings.idempotency_ttl_hours * 2)
                ),
            ),
            (
                "email_tokens",
                delete(EmailToken).where(
                    EmailToken.expires_at < now - timedelta(days=1)
                ),
            ),
            (
                "closed_reports",
                delete(Report).where(
                    Report.status != "open",
                    Report.created_at
                    < now - timedelta(days=settings.report_retention_days),
                ),
            ),
        ]
        for name, statement in deletions:
            result = await db.execute(statement)
            counts[name] = int(result.rowcount or 0)
        await db.commit()
    return counts
