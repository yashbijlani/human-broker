"""Blocking and abuse reports.

Blocks are symmetric for safety (a blocked pair cannot discover or contact each other),
but only the blocker can remove their own block. Reports are write-only for users and
readable by an operator through a token-gated admin endpoint.
"""

from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy import delete, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.errors import AppError
from app.models.entities import Block, IntroductionRequest, Report, User

REPORT_REASONS = {
    "spam",
    "harassment",
    "impersonation",
    "inappropriate_profile",
    "other",
}


async def blocked_user_ids(db: AsyncSession, user_id: UUID) -> set[UUID]:
    """Everyone connected to this user by a block, in either direction."""
    rows = (
        await db.execute(
            select(Block.blocker_id, Block.blocked_id).where(
                or_(Block.blocker_id == user_id, Block.blocked_id == user_id)
            )
        )
    ).all()
    blocked: set[UUID] = set()
    for blocker_id, blocked_id in rows:
        blocked.add(blocked_id if blocker_id == user_id else blocker_id)
    return blocked


async def block_user(db: AsyncSession, blocker: User, blocked_id: UUID) -> None:
    if blocked_id == blocker.id:
        raise AppError(400, "cannot_block_self", "You cannot block yourself.")
    target = await db.get(User, blocked_id)
    if not target:
        raise AppError(404, "user_not_found", "That person no longer exists.")

    existing = await db.scalar(
        select(Block).where(
            Block.blocker_id == blocker.id, Block.blocked_id == blocked_id
        )
    )
    if not existing:
        db.add(Block(blocker_id=blocker.id, blocked_id=blocked_id))

    # Withdraw any outstanding requests in either direction.
    pending = (
        await db.scalars(
            select(IntroductionRequest).where(
                IntroductionRequest.status == "pending",
                or_(
                    (IntroductionRequest.sender_id == blocker.id)
                    & (IntroductionRequest.recipient_id == blocked_id),
                    (IntroductionRequest.sender_id == blocked_id)
                    & (IntroductionRequest.recipient_id == blocker.id),
                ),
            )
        )
    ).all()
    for request in pending:
        request.status = "declined"
        request.responded_at = datetime.now(timezone.utc)
        request.agent_custom_note = "Withdrawn because a block was placed."

    await db.flush()


async def unblock_user(db: AsyncSession, blocker: User, blocked_id: UUID) -> None:
    await db.execute(
        delete(Block).where(
            Block.blocker_id == blocker.id, Block.blocked_id == blocked_id
        )
    )
    await db.flush()


async def list_blocks(db: AsyncSession, blocker: User) -> list[dict]:
    rows = (
        await db.execute(
            select(Block, User)
            .join(User, User.id == Block.blocked_id)
            .where(Block.blocker_id == blocker.id)
            .order_by(Block.created_at.desc())
        )
    ).all()
    return [
        {
            "user_id": str(user.id),
            "display_name": user.display_name,
            "agent_handle": user.agent_handle,
            "blocked_at": block.created_at.isoformat(),
        }
        for block, user in rows
    ]


async def create_report(
    db: AsyncSession,
    reporter: User,
    subject_id: UUID,
    reason: str,
    details: str,
    message_id: UUID | None = None,
) -> Report:
    if subject_id == reporter.id:
        raise AppError(400, "cannot_report_self", "You cannot report yourself.")
    if reason not in REPORT_REASONS:
        raise AppError(
            400,
            "invalid_reason",
            f"Reason must be one of: {', '.join(sorted(REPORT_REASONS))}.",
        )
    if not await db.get(User, subject_id):
        raise AppError(404, "user_not_found", "That person no longer exists.")

    existing = await db.scalar(
        select(Report.id).where(
            Report.reporter_id == reporter.id,
            Report.subject_user_id == subject_id,
            Report.status == "open",
        )
    )
    if existing:
        raise AppError(409, "already_reported", "You already have an open report about them.")

    # Reports are evidence, not an archive: keep a window and drop closed history.
    settings = get_settings()
    await db.execute(
        delete(Report).where(
            Report.status != "open",
            Report.created_at
            < datetime.now(timezone.utc) - timedelta(days=settings.report_retention_days),
        )
    )

    snapshot = ""
    if message_id:
        from app.models.entities import Conversation, ConversationMessage

        message = await db.get(ConversationMessage, message_id)
        if message and message.sender_id == subject_id:
            # Only a participant may quote a thread into a report; a bare message UUID
            # must not pull a third party's private message into admin view.
            conversation = await db.get(Conversation, message.conversation_id)
            if conversation and reporter.id in (
                conversation.user_a_id,
                conversation.user_b_id,
            ):
                snapshot = message.body[:4000]

    report = Report(
        reporter_id=reporter.id,
        subject_user_id=subject_id,
        reason=reason,
        details=details.strip()[:4000],
        message_id=message_id if snapshot else None,
        body_snapshot=snapshot,
        status="open",
    )
    db.add(report)
    await db.flush()
    return report


async def list_reports(db: AsyncSession, status: str = "open", limit: int = 100) -> list[dict]:
    rows = (
        await db.execute(
            select(Report, User)
            .join(User, User.id == Report.subject_user_id)
            .where(Report.status == status)
            .order_by(Report.created_at.desc())
            .limit(limit)
        )
    ).all()
    return [
        {
            "id": str(report.id),
            "reason": report.reason,
            "details": report.details,
            "status": report.status,
            "created_at": report.created_at.isoformat(),
            "subject": {
                "id": str(subject.id),
                "display_name": subject.display_name,
                "agent_handle": subject.agent_handle,
            },
            "reporter_id": str(report.reporter_id),
        }
        for report, subject in rows
    ]
