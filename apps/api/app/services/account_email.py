"""Mailbox verification and password reset tokens, plus the gates that depend on them."""

import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.errors import AppError
from app.models.entities import EmailToken, User
from app.services.notifications import send_email


def _hash(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def _link(token: str, param: str) -> str:
    base = (get_settings().public_base_url or "").rstrip("/")
    return f"{base}/?{param}={token}" if base else ""


async def issue_token(
    db: AsyncSession, user_id: UUID, purpose: str, ttl_minutes: int
) -> str:
    # Expired and spent tokens are useless; resending a mail is the natural moment to tidy up.
    # Outstanding tokens for the same purpose are invalidated too: only the newest emailed
    # link may work, so a forwarded or superseded reset link dies when a new one is issued.
    now = datetime.now(timezone.utc)
    await db.execute(
        delete(EmailToken).where(
            EmailToken.user_id == user_id,
            (EmailToken.expires_at < now) | (EmailToken.used_at.is_not(None)),
        )
    )
    await db.execute(
        update(EmailToken)
        .where(
            EmailToken.user_id == user_id,
            EmailToken.purpose == purpose,
            EmailToken.used_at.is_(None),
        )
        .values(used_at=now)
    )
    raw = secrets.token_urlsafe(32)
    db.add(
        EmailToken(
            user_id=user_id,
            purpose=purpose,
            token_hash=_hash(raw),
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=ttl_minutes),
        )
    )
    await db.flush()
    return raw


async def consume_token(db: AsyncSession, raw: str, purpose: str) -> EmailToken:
    # Atomic claim: the UPDATE only matches a still-unused, unexpired row, and the row lock
    # serializes concurrent spends of the same link. A read-check-set would let both wins.
    now = datetime.now(timezone.utc)
    token = (
        await db.execute(
            update(EmailToken)
            .where(
                EmailToken.token_hash == _hash(raw),
                EmailToken.purpose == purpose,
                EmailToken.used_at.is_(None),
                EmailToken.expires_at > now,
            )
            .values(used_at=now)
            .returning(EmailToken)
        )
    ).scalar_one_or_none()
    if not token:
        raise AppError(400, "invalid_token", "That link is invalid or has expired.")
    return token


def require_verified(user: User) -> None:
    if user.email_verified_at is None:
        raise AppError(
            403,
            "email_not_verified",
            "Confirm your email address before reaching out to anyone.",
        )


def require_adult(user: User) -> None:
    if user.adult_attested_at is None or user.date_of_birth is None:
        raise AppError(
            403,
            "age_not_confirmed",
            "Confirm your date of birth before using introductions.",
        )


async def send_verification_email(user: User, token: str) -> None:
    link = _link(token, "verify")
    if not link:
        return
    await send_email(
        user.email,
        "Confirm your email for NameOne",
        f"Hi {user.display_name},\n\n"
        f"Confirm your address to start meeting people: {link}\n\n"
        "The link expires in 24 hours. If you did not sign up, ignore this email.",
    )


async def send_password_reset_email(user: User, token: str) -> None:
    link = _link(token, "reset")
    if not link:
        return
    await send_email(
        user.email,
        "Reset your NameOne password",
        f"Hi {user.display_name},\n\n"
        f"Choose a new password here: {link}\n\n"
        "The link expires in 30 minutes. If you did not ask for this, ignore this email.",
    )
