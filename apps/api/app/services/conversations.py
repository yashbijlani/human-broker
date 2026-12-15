"""Conversations are created by an accepted introduction, never by asking for one."""

from datetime import datetime, timezone

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.entities import Conversation, ConversationMessage, IntroductionRequest


def _pair(a, b) -> tuple:
    return (a, b) if str(a) < str(b) else (b, a)


async def ensure_conversation(
    db: AsyncSession, request: IntroductionRequest
) -> Conversation | None:
    """Idempotent: safe to call from the API and from a chat-driven approval.

    One thread per pair (P0.6): a second accepted introduction between the same
    two people — in either direction — reuses the existing conversation instead
    of splitting their messages across threads.
    """
    if request.status != "accepted":
        return None
    user_a, user_b = _pair(request.sender_id, request.recipient_id)
    existing = await db.scalar(
        select(Conversation).where(
            Conversation.user_a_id == user_a,
            Conversation.user_b_id == user_b,
        )
    )
    if existing:
        return existing
    await db.execute(
        pg_insert(Conversation)
        .values(request_id=request.id, user_a_id=user_a, user_b_id=user_b)
        .on_conflict_do_nothing(index_elements=["user_a_id", "user_b_id"])
    )
    await db.flush()
    return await db.scalar(
        select(Conversation).where(
            Conversation.user_a_id == user_a,
            Conversation.user_b_id == user_b,
        )
    )


async def touch_last_message(db: AsyncSession, conversation_id) -> datetime:
    newest = await db.scalar(
        select(ConversationMessage.created_at)
        .where(ConversationMessage.conversation_id == conversation_id)
        .order_by(ConversationMessage.created_at.desc())
        .limit(1)
    )
    stamp = newest or datetime.now(timezone.utc)
    await db.execute(
        update(Conversation)
        .where(Conversation.id == conversation_id)
        .values(last_message_at=stamp)
    )
    return stamp
