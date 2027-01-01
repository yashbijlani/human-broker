"""Web Push delivery (VAPID). Best-effort: never raises into the chat path."""

import asyncio
import json
import logging
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import SessionLocal
from app.models.entities import PushSubscription, User

logger = logging.getLogger(__name__)


def web_push_configured() -> bool:
    settings = get_settings()
    return bool(settings.vapid_public_key and settings.vapid_private_key)


def _send(subscription_info: dict, payload: str) -> int:
    """One blocking pywebpush call. Returns HTTP status, 0 on success."""
    from pywebpush import WebPushException, webpush

    settings = get_settings()
    try:
        webpush(
            subscription_info=subscription_info,
            data=payload,
            vapid_private_key=settings.vapid_private_key,
            vapid_claims={"sub": settings.vapid_subject},
            timeout=10,
        )
        return 0
    except WebPushException as exc:
        status = getattr(getattr(exc, "response", None), "status_code", None)
        return int(status or 0)


async def send_push_to_user(session: AsyncSession, user_id: UUID, payload: dict) -> int:
    """Send to every subscription of `user_id`; prune gone endpoints. Returns sent count."""
    if not web_push_configured():
        return 0
    user = await session.get(User, user_id)
    if user is None or not user.notifications_enabled:
        return 0
    subs = (
        await session.scalars(
            select(PushSubscription).where(PushSubscription.user_id == user_id)
        )
    ).all()
    data = json.dumps(payload)
    sent = 0
    for sub in subs:
        info = {
            "endpoint": sub.endpoint,
            "keys": {"p256dh": sub.p256dh, "auth": sub.auth},
        }
        status = await asyncio.to_thread(_send, info, data)
        if status in (404, 410):
            await session.execute(
                delete(PushSubscription).where(PushSubscription.id == sub.id)
            )
        elif status == 0:
            sent += 1
        else:
            logger.warning("webpush failed status=%s user=%s", status, user_id)
    await session.commit()
    return sent


async def notify_new_message(
    recipient_id: UUID,
    sender_name: str,
    body: str,
    conversation_id: UUID | str,
    message_id: UUID | str | None = None,
) -> None:
    """Fire-and-forget entry point used by the conversations send path."""
    try:
        async with SessionLocal() as session:
            await send_push_to_user(
                session,
                recipient_id,
                {
                    "title": sender_name,
                    "body": body[:120],
                    "url": "/",
                    "tag": f"conversation-{conversation_id}",
                    "conversation_id": str(conversation_id),
                    "message_id": str(message_id) if message_id is not None else None,
                },
            )
    except Exception:  # push must never break chat sends
        logger.exception("webpush notify failed")
