"""Outbound notifications. Never blocks or fails the originating request."""

import asyncio
import base64
from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import logging
import smtplib
from email.message import EmailMessage
from uuid import UUID

import httpx

from app.core.config import get_settings

logger = logging.getLogger(__name__)

UNSUBSCRIBE_TTL_DAYS = 120


def _sign(payload: str) -> str:
    secret = get_settings().jwt_secret.encode("utf-8")
    digest = hmac.new(secret, payload.encode("utf-8"), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(digest[:16]).rstrip(b"=").decode()


def build_unsubscribe_token(user_id: UUID | str, days: int = UNSUBSCRIBE_TTL_DAYS) -> str:
    expires = int((datetime.now(timezone.utc) + timedelta(days=days)).timestamp())
    payload = f"{user_id}.{expires}"
    return f"{payload}.{_sign(payload)}"


def verify_unsubscribe_token(token: str) -> UUID:
    try:
        user_id, expires, signature = token.split(".")
    except ValueError as exc:
        raise ValueError("Malformed token") from exc
    payload = f"{user_id}.{expires}"
    if not hmac.compare_digest(signature, _sign(payload)):
        raise ValueError("Bad signature")
    if int(expires) < int(datetime.now(timezone.utc).timestamp()):
        raise ValueError("Token expired")
    return UUID(user_id)


def unsubscribe_url(user_id: UUID | str) -> str | None:
    base = get_settings().public_base_url.rstrip("/")
    if not base:
        return None
    return f"{base}/api/notifications/unsubscribe?token={build_unsubscribe_token(user_id)}"


def unsubscribe_headers(user_id: UUID | str) -> dict[str, str]:
    url = unsubscribe_url(user_id)
    if not url:
        return {}
    return {
        "List-Unsubscribe": f"<{url}>",
        "List-Unsubscribe-Post": "List-Unsubscribe=One-Click",
    }


def render_incoming_notification(
    *,
    recipient_name: str,
    sender_name: str,
    sender_handle: str,
    score: int | None,
    explanation: str | None,
) -> tuple[str, str]:
    # `score=None` means the recipient-side evaluation is still provisional (dispatch writes a
    # deterministic placeholder that the background enrichment later replaces). Quoting that
    # number in an email would tell the recipient a score that is about to change.
    if score is None:
        subject = f"{sender_name} would like to be introduced"
        body = (
            f"Hi {recipient_name},\n\n"
            f"{sender_name} ({sender_handle}) sent you an introduction request, and your agent "
            "is sizing it up.\n\n"
            "Review every request and decide in NameOne.\n"
        )
        return subject, body
    subject = f"{sender_name} would like to be introduced ({score}% match)"
    body = (
        f"Hi {recipient_name},\n\n"
        f"{sender_name} ({sender_handle}) sent you an introduction request, and your agent "
        f"evaluated it at {score}% compatibility.\n\n"
        f"“{explanation}”\n\n"
        "Review every request and decide in NameOne.\n"
    )
    return subject, body


def render_decision_notification(
    *,
    sender_name: str,
    recipient_name: str,
    accepted: bool,
    recipient_contact: str | None,
) -> tuple[str, str]:
    if accepted:
        subject = f"{recipient_name} accepted your introduction request"
        body = (
            f"Hi {sender_name},\n\n"
            f"{recipient_name} accepted your introduction request on NameOne.\n\n"
        )
        if recipient_contact:
            body += f"They shared a way to reach them: {recipient_contact}\n\n"
        else:
            body += (
                "They haven't added a contact detail yet — open NameOne to see the "
                "connection and their notes.\n\n"
            )
    else:
        subject = f"{recipient_name} declined your introduction request"
        body = (
            f"Hi {sender_name},\n\n"
            f"{recipient_name} declined your introduction request. No action is needed; "
            "your agent will avoid re-approaching them for a while.\n"
        )
    return subject, body


def render_connection_notification(
    *,
    recipient_name: str,
    sender_name: str,
    sender_contact: str | None,
    recipient_contact: str | None,
) -> tuple[str, str]:
    subject = f"You're connected with {sender_name}"
    lines = [
        f"Hi {recipient_name},",
        "",
        f"You and {sender_name} both agreed to an introduction on NameOne.",
    ]
    if sender_contact:
        lines.append(f"{sender_name} can be reached at: {sender_contact}")
    if recipient_contact:
        lines.append(f"You shared: {recipient_contact}")
    lines += ["", "Take it from here.", ""]
    return subject, "\n".join(lines)


def _smtp_send(to: str, subject: str, body: str, settings, headers: dict[str, str]) -> None:
    message = EmailMessage()
    message["From"] = settings.notification_from
    message["To"] = to
    message["Subject"] = subject
    for name, value in headers.items():
        message[name] = value
    message.set_content(body)

    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=15) as smtp:
        if settings.smtp_starttls:
            smtp.starttls()
        if settings.smtp_user:
            smtp.login(settings.smtp_user, settings.smtp_password)
        smtp.send_message(message)


async def send_email(
    to: str, subject: str, body: str, *, headers: dict[str, str] | None = None
) -> bool:
    settings = get_settings()
    if not settings.notifications_enabled:
        return False
    headers = headers or {}
    try:
        if settings.resend_api_key:
            payload: dict = {
                "from": settings.notification_from,
                "to": [to],
                "subject": subject,
                "text": body,
            }
            if headers:
                payload["headers"] = headers
            async with httpx.AsyncClient(timeout=15) as client:
                response = await client.post(
                    "https://api.resend.com/emails",
                    headers={"Authorization": f"Bearer {settings.resend_api_key}"},
                    json=payload,
                )
                response.raise_for_status()
            return True
        if settings.smtp_host:
            await asyncio.to_thread(_smtp_send, to, subject, body, settings, headers)
            return True
        logger.info("notification_skipped_no_transport", extra={"to": to})
        return False
    except Exception as exc:  # never surface delivery problems to the caller
        logger.warning("notification_failed", extra={"error": type(exc).__name__})
        return False


async def send_incoming_notifications(notifications: list[dict]) -> None:
    """Called as a background task after the request has been committed.

    Raises after attempting every note if any delivery failed, so the job
    retry policy (not a silent drop) decides what happens next.
    """
    failed = 0
    for note in notifications or []:
        headers: dict[str, str] = {}
        body = note["body"]
        user_id = note.get("user_id")
        if user_id:
            headers = unsubscribe_headers(user_id)
            url = unsubscribe_url(user_id)
            if url:
                body = f"{body}\n--\nUnsubscribe from these emails: {url}\n"
        if not await send_email(
            note["to"],
            note["subject"],
            body,
            headers=headers,
        ):
            failed += 1
    if failed:
        raise RuntimeError(f"notification_delivery_failed:{failed}")
