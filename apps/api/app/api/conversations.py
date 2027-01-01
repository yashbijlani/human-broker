"""Human-to-human messages, unlocked by an accepted introduction."""

import asyncio
import base64
import binascii
import json
from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import and_, case, delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, limiter, user_rate_limit
from app.core.config import get_settings
from app.core.database import get_db
from app.core.errors import AppError
from app.core.moderation import blocked_user_ids
from app.models.entities import (
    Conversation,
    ConversationMessage,
    IntroductionRequest,
    Profile,
    User,
)
from app.services import realtime
from app.services.webpush import notify_new_message
from app.services.conversations import touch_last_message

router = APIRouter(prefix="/conversations", tags=["conversations"])

MAX_BODY = 4000


class MessagePayload(BaseModel):
    body: str = Field(min_length=1, max_length=MAX_BODY)


async def _participant(
    db: AsyncSession, conversation_id: UUID, user_id: UUID
) -> Conversation:
    conversation = await db.get(Conversation, conversation_id)
    if not conversation or user_id not in (conversation.user_a_id, conversation.user_b_id):
        raise AppError(404, "conversation_not_found", "Conversation not found.")
    return conversation


def _other_id(conversation: Conversation, viewer_id: UUID) -> UUID:
    return (
        conversation.user_b_id
        if conversation.user_a_id == viewer_id
        else conversation.user_a_id
    )


def _serialize_message(message: ConversationMessage, viewer_id: UUID) -> dict:
    return {
        "id": str(message.id),
        "body": message.body,
        "mine": message.sender_id == viewer_id,
        "created_at": message.created_at.isoformat(),
    }


async def _people(db: AsyncSession, ids: set[UUID]) -> dict[UUID, dict]:
    if not ids:
        return {}
    users = (await db.scalars(select(User).where(User.id.in_(ids)))).all()
    profiles = (
        await db.scalars(select(Profile).where(Profile.user_id.in_(ids)))
    ).all()
    headlines = {p.user_id: p.headline for p in profiles}
    return {
        u.id: {
            "id": str(u.id),
            "display_name": u.display_name,
            "avatar_version": u.avatar_version or 0,
            "agent_handle": u.agent_handle,
            "is_synthetic": u.is_synthetic,
            "headline": headlines.get(u.id) or "",
        }
        for u in users
    }


def _encode_cursor(activity: datetime, conversation_id: UUID) -> str:
    payload = json.dumps(
        {"activity": activity.isoformat(), "id": str(conversation_id)},
        separators=(",", ":"),
    ).encode()
    return base64.urlsafe_b64encode(payload).decode("ascii").rstrip("=")


def _decode_cursor(cursor: str) -> tuple[datetime, UUID]:
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        raw = base64.b64decode(padded.encode("ascii"), altchars=b"-_", validate=True)
        payload = json.loads(raw)
        if not isinstance(payload, dict):
            raise ValueError
        activity_raw = payload.get("activity")
        id_raw = payload.get("id")
        if not isinstance(activity_raw, str) or not isinstance(id_raw, str):
            raise ValueError
        activity = datetime.fromisoformat(activity_raw)
        if activity.tzinfo is None:
            raise ValueError
        conversation_id = UUID(id_raw)
    except (binascii.Error, UnicodeError, ValueError, TypeError):
        raise AppError(400, "invalid_cursor", "Invalid pagination cursor.") from None
    return activity, conversation_id


@router.get("")
async def list_conversations(
    cursor: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = Depends(user_rate_limit("read")),
):
    cursor_position = _decode_cursor(cursor) if cursor is not None else None
    blocked = await blocked_user_ids(db, current_user.id)
    latest_activity = (
        select(
            ConversationMessage.conversation_id,
            func.max(ConversationMessage.created_at).label("latest_at"),
        )
        .group_by(ConversationMessage.conversation_id)
        .subquery()
    )
    activity = func.greatest(
        Conversation.created_at,
        func.coalesce(Conversation.last_message_at, Conversation.created_at),
        func.coalesce(latest_activity.c.latest_at, Conversation.created_at),
    )
    other_id = case(
        (Conversation.user_a_id == current_user.id, Conversation.user_b_id),
        else_=Conversation.user_a_id,
    )
    query = (
        select(Conversation, activity.label("activity_at"))
        .outerjoin(latest_activity, latest_activity.c.conversation_id == Conversation.id)
        .where(
            (Conversation.user_a_id == current_user.id)
            | (Conversation.user_b_id == current_user.id)
        )
    )
    if blocked:
        query = query.where(other_id.notin_(blocked))
    if cursor_position is not None:
        cursor_activity, cursor_id = cursor_position
        query = query.where(
            or_(
                activity < cursor_activity,
                and_(activity == cursor_activity, Conversation.id < cursor_id),
            )
        )
    result = (
        await db.execute(
            query.order_by(activity.desc(), Conversation.id.desc()).limit(limit + 1)
        )
    ).all()
    has_more = len(result) > limit
    page = result[:limit]
    rows = [row[0] for row in page]
    activity_by_id = {row[0].id: row[1] for row in page}
    if not rows:
        return {"conversations": [], "unread_total": 0, "next_cursor": None}

    ids = [row.id for row in rows]
    people = await _people(db, {_other_id(row, current_user.id) for row in rows})

    # Why they matched: the sender agent's one-line reason from the original request.
    reason_rows = await db.execute(
        select(
            IntroductionRequest.id,
            IntroductionRequest.sender_reason,
            IntroductionRequest.outcome_feedback,
        ).where(IntroductionRequest.id.in_([row.request_id for row in rows]))
    )
    reason_by_request: dict = {}
    outcome_by_request: dict = {}
    for req_id, reason, outcome in reason_rows.all():
        reason_by_request[req_id] = reason
        outcome_by_request[req_id] = outcome

    newest = (
        await db.execute(
            select(
                ConversationMessage.conversation_id,
                func.max(ConversationMessage.created_at).label("at"),
            )
            .where(ConversationMessage.conversation_id.in_(ids))
            .group_by(ConversationMessage.conversation_id)
        )
    ).all()
    latest_at = {row.conversation_id: row.at for row in newest}

    previews: dict[UUID, str] = {}
    if latest_at:
        newest = (
            select(
                ConversationMessage.conversation_id,
                func.max(ConversationMessage.created_at).label("at"),
            )
            .where(ConversationMessage.conversation_id.in_(ids))
            .group_by(ConversationMessage.conversation_id)
            .subquery()
        )
        preview_rows = await db.execute(
            select(ConversationMessage.conversation_id, ConversationMessage.body).join(
                newest,
                (ConversationMessage.conversation_id == newest.c.conversation_id)
                & (ConversationMessage.created_at == newest.c.at),
            )
        )
        previews = {row.conversation_id: row.body for row in preview_rows}

    unread = dict(
        (
            await db.execute(
                select(
                    ConversationMessage.conversation_id,
                    func.count(ConversationMessage.id),
                )
                .where(
                    ConversationMessage.conversation_id.in_(ids),
                    ConversationMessage.sender_id != current_user.id,
                    ConversationMessage.seen_at.is_(None),
                )
                .group_by(ConversationMessage.conversation_id)
            )
        ).all()
    )

    items = []
    last_activity: datetime | None = None
    last_id: UUID | None = None
    for row in rows:
        other = people.get(_other_id(row, current_user.id))
        if not other:
            continue
        activity_at = activity_by_id[row.id]
        items.append(
            {
                "id": str(row.id),
                "person": other,
                "last_message": previews.get(row.id, ""),
                "last_message_at": activity_at.isoformat(),
                "request_id": str(row.request_id),
                "matched_at": row.created_at.isoformat(),
                "matched_reason": reason_by_request.get(row.request_id, ""),
                "outcome_feedback": outcome_by_request.get(row.request_id),
                "unread": int(unread.get(row.id, 0)),
            }
        )
        last_activity, last_id = activity_at, row.id
    next_cursor = (
        _encode_cursor(last_activity, last_id)
        if has_more and last_activity is not None and last_id is not None
        else None
    )
    return {
        "conversations": items,
        "unread_total": sum(item["unread"] for item in items),
        "next_cursor": next_cursor,
    }


@router.get("/stream")
async def conversation_stream(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = Depends(user_rate_limit("read")),
):
    """One multiplexed stream per user; EventSource cannot send headers, so the client uses
    `fetch` and reads this body."""

    user_id = current_user.id
    # A streaming response outlives request scope; holding a pooled connection here would let
    # a handful of idle tabs drain the pool. Release it before the stream starts.
    await db.close()
    try:
        queue = realtime.subscribe(user_id)
    except RuntimeError:
        raise AppError(429, "too_many_streams", "Too many open connections.") from None

    async def events():
        try:
            yield ": connected\n\n"
            while True:
                try:
                    payload = await asyncio.wait_for(queue.get(), timeout=20)
                except asyncio.TimeoutError:
                    yield ": ping\n\n"
                    continue
                yield f"event: message\ndata: {json.dumps(payload)}\n\n"
        finally:
            realtime.unsubscribe(user_id, queue)

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/{conversation_id}/messages")
async def list_messages(
    conversation_id: UUID,
    after: datetime | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=200),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = Depends(user_rate_limit("read")),
):
    conversation = await _participant(db, conversation_id, current_user.id)
    # Blocks close the thread in both directions: the list hides it, sends and typing are
    # refused, and reads stop here. Without this a blocked participant could still pull the
    # full history with a direct request.
    if _other_id(conversation, current_user.id) in await blocked_user_ids(db, current_user.id):
        raise AppError(404, "not_found", "Conversation not found.")
    query = select(ConversationMessage).where(
        ConversationMessage.conversation_id == conversation_id
    )
    if after is not None:
        query = query.where(ConversationMessage.created_at > after)
    messages = (
        await db.scalars(query.order_by(ConversationMessage.created_at.asc()).limit(limit))
    ).all()

    # Reading the thread is what marks it read.
    await db.execute(
        update(ConversationMessage)
        .where(
            ConversationMessage.conversation_id == conversation_id,
            ConversationMessage.sender_id != current_user.id,
            ConversationMessage.seen_at.is_(None),
            ConversationMessage.id.in_([m.id for m in messages]),
        )
        .values(seen_at=datetime.now(timezone.utc))
    )
    await db.commit()

    other = (await _people(db, {_other_id(conversation, current_user.id)}))
    return {
        "conversation_id": str(conversation.id),
        "person": next(iter(other.values()), None),
        "messages": [_serialize_message(m, current_user.id) for m in messages],
    }


class TypingPayload(BaseModel):
    typing: bool


@router.post("/{conversation_id}/typing")
async def set_typing(
    conversation_id: UUID,
    payload: TypingPayload,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Fan a typing heartbeat out to the other participant; nothing is stored."""
    conversation = await _participant(db, conversation_id, current_user.id)
    other_id = _other_id(conversation, current_user.id)
    if other_id in await blocked_user_ids(db, current_user.id):
        return {"ok": True}
    await limiter.check(
        f"typing:{current_user.id}:{conversation_id}",
        max_requests=30,
        window_seconds=60,
    )
    await realtime.publish(
        [other_id],
        {
            "type": "typing",
            "conversation_id": str(conversation.id),
            "typing": payload.typing,
            "sender": {
                "id": str(current_user.id),
                "display_name": current_user.display_name,
            },
        },
    )
    return {"ok": True}


@router.post("/{conversation_id}/messages")
async def send_message(
    conversation_id: UUID,
    payload: MessagePayload,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = Depends(user_rate_limit("respond")),
):
    conversation = await _participant(db, conversation_id, current_user.id)
    other_id = _other_id(conversation, current_user.id)
    if other_id in await blocked_user_ids(db, current_user.id):
        raise AppError(409, "user_blocked", "Unblock this person before writing to them.")

    body = payload.body.strip()
    if not body:
        raise AppError(400, "empty_message", "Write something first.")

    message = ConversationMessage(
        conversation_id=conversation.id,
        sender_id=current_user.id,
        body=body,
    )
    db.add(message)
    await db.flush()
    # One long-running thread must not grow into gigabytes; keep the newest window.
    keep = get_settings().conversation_message_retention
    newest = (
        select(ConversationMessage.id)
        .where(ConversationMessage.conversation_id == conversation.id)
        .order_by(ConversationMessage.created_at.desc(), ConversationMessage.id.desc())
        .limit(keep)
        .subquery()
    )
    await db.execute(
        delete(ConversationMessage).where(
            ConversationMessage.conversation_id == conversation.id,
            ConversationMessage.id.not_in(select(newest.c.id)),
        )
    )
    await db.commit()
    await db.refresh(message)
    await touch_last_message(db, conversation.id)
    await db.commit()

    sender = {
        "id": str(current_user.id),
        "display_name": current_user.display_name,
    }
    # `mine` is viewer-relative, so each side gets its own serialization.
    await realtime.publish(
        [other_id],
        {
            "type": "message",
            "conversation_id": str(conversation.id),
            "message": _serialize_message(message, other_id),
            "sender": sender,
        },
    )
    await realtime.publish(
        [current_user.id],
        {
            "type": "message",
            "conversation_id": str(conversation.id),
            "message": _serialize_message(message, current_user.id),
            "sender": sender,
        },
    )
    asyncio.create_task(
        notify_new_message(other_id, current_user.display_name, body, conversation.id, message.id)
    )
    return {"message": _serialize_message(message, current_user.id)}
