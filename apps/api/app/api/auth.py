import asyncio
import secrets
from datetime import date, datetime, timezone

from fastapi import APIRouter, BackgroundTasks, Depends, Header
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import (
    get_current_user,
    user_rate_limit,
    ip_rate_limit,
    provision_user_records,
    signup_ip_cap,
)
from app.core.config import get_settings
from app.core.database import get_db
from app.core.errors import AppError
from app.core.security import create_token, hash_password, verify_password
from app.models.entities import IntroductionRequest, Profile, User
from app.services.account_email import (
    consume_token,
    issue_token,
    send_password_reset_email,
    send_verification_email,
)

router = APIRouter(prefix="/auth", tags=["auth"])


class SignupRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=10, max_length=128)
    display_name: str = Field(min_length=1, max_length=100)
    date_of_birth: date
    accept_terms: bool = False


class AgeAttestationRequest(BaseModel):
    date_of_birth: date


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class DemoLoginRequest(BaseModel):
    email: str = Field(max_length=320)


class TokenPayload(BaseModel):
    token: str = Field(min_length=10, max_length=200)


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ResetPasswordRequest(BaseModel):
    token: str = Field(min_length=10, max_length=200)
    password: str = Field(min_length=10, max_length=128)


def _is_adult(dob: date) -> bool:
    today = date.today()
    return (today.year - dob.year - ((today.month, today.day) < (dob.month, dob.day))) >= 18


async def _serialize_user(db: AsyncSession, user: User) -> dict:
    profile = await db.scalar(select(Profile).where(Profile.user_id == user.id))
    outgoing_count = await db.scalar(
        select(func.count(IntroductionRequest.id)).where(IntroductionRequest.sender_id == user.id)
    ) or 0
    incoming_count = await db.scalar(
        select(func.count(IntroductionRequest.id)).where(IntroductionRequest.recipient_id == user.id)
    ) or 0
    incoming_pending_count = await db.scalar(
        select(func.count(IntroductionRequest.id)).where(
            IntroductionRequest.recipient_id == user.id,
            IntroductionRequest.status == "pending",
        )
    ) or 0
    return {
        "id": str(user.id),
        "email": user.email,
        "display_name": user.display_name,
        "agent_name": user.agent_name,
        "agent_handle": user.agent_handle,
        "avatar_version": user.avatar_version or 0,
        "is_demo": user.is_demo,
        "incoming_filter_instruction": user.incoming_filter_instruction,
        "profile_approved": bool(profile.profile_approved) if profile else False,
        "profile_version": profile.version if profile else 1,
        "headline": profile.headline if profile else "",
        "notifications_enabled": user.notifications_enabled,
        "contact_note": user.contact_note,
        "auto_send_outreach": user.auto_send_outreach,
        "email_verified": user.email_verified_at is not None,
        "needs_age_attestation": user.adult_attested_at is None,
        "outgoing_count": int(outgoing_count),
        "incoming_count": int(incoming_count),
        "incoming_pending_count": int(incoming_pending_count),
    }


@router.post("/signup")
async def signup(
    payload: SignupRequest,
    background: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    _: None = Depends(ip_rate_limit("auth")),
    __: None = Depends(signup_ip_cap()),
):
    if not payload.accept_terms:
        raise AppError(400, "terms_required", "Accept the terms to create an account.")
    if not _is_adult(payload.date_of_birth):
        raise AppError(403, "underage", "You must be 18 or older to use NameOne.")
    normalized_email = payload.email.lower().strip()
    existing = await db.scalar(select(User).where(User.email == normalized_email))
    if existing:
        raise AppError(409, "email_in_use", "An account with this email already exists.")

    user = await provision_user_records(
        db=db,
        email=normalized_email,
        display_name=payload.display_name.strip(),
        password_hash=await asyncio.to_thread(hash_password, payload.password),
        is_demo=False,
    )
    user.date_of_birth = payload.date_of_birth
    user.adult_attested_at = datetime.now(timezone.utc)
    raw_token = await issue_token(db, user.id, "verify_email", 24 * 60)
    await db.commit()
    background.add_task(send_verification_email, user, raw_token)
    user_data = await _serialize_user(db, user)
    return {
        "token": create_token(user.id, email=user.email),
        "user": user_data,
    }


@router.post("/login")
async def login(
    payload: LoginRequest,
    db: AsyncSession = Depends(get_db),
    _: None = Depends(ip_rate_limit("auth")),
):
    normalized_email = payload.email.lower().strip()
    user = await db.scalar(
        select(User).where(
            User.email == normalized_email,
            # Seeded accounts share a published password; only the demo entry point may use them.
            User.is_demo.is_(False),
            User.is_synthetic.is_(False),
        )
    )
    if not user or not await asyncio.to_thread(
        verify_password, payload.password, user.password_hash
    ):
        raise AppError(401, "invalid_credentials", "Invalid email or password.")

    user_data = await _serialize_user(db, user)
    return {
        "token": create_token(user.id, email=user.email),
        "user": user_data,
    }


@router.post("/verify/email")
async def resend_verification(
    background: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = Depends(ip_rate_limit("auth")),
):
    if current_user.email_verified_at is not None:
        return {"status": "already_verified"}
    raw = await issue_token(db, current_user.id, "verify_email", 24 * 60)
    await db.commit()
    background.add_task(send_verification_email, current_user, raw)
    return {"status": "sent"}


@router.post("/verify/email/confirm")
async def confirm_email(
    payload: TokenPayload,
    db: AsyncSession = Depends(get_db),
    _: None = Depends(ip_rate_limit("auth")),
):
    token = await consume_token(db, payload.token, "verify_email")
    user = await db.get(User, token.user_id)
    if not user:
        raise AppError(400, "invalid_token", "That link is invalid or has expired.")
    user.email_verified_at = datetime.now(timezone.utc)
    await db.commit()
    return {"status": "verified"}


@router.post("/password/forgot")
async def forgot_password(
    payload: ForgotPasswordRequest,
    background: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    _: None = Depends(ip_rate_limit("auth")),
):
    user = await db.scalar(
        select(User).where(User.email == payload.email.lower().strip())
    )
    # Same answer either way: whether an address is registered is not public.
    if user and user.password_hash:
        raw = await issue_token(db, user.id, "reset_password", 30)
        await db.commit()
        background.add_task(send_password_reset_email, user, raw)
    return {"status": "sent"}


@router.post("/password/reset")
async def reset_password(
    payload: ResetPasswordRequest,
    db: AsyncSession = Depends(get_db),
    _: None = Depends(ip_rate_limit("auth")),
):
    token = await consume_token(db, payload.token, "reset_password")
    user = await db.get(User, token.user_id)
    if not user:
        raise AppError(400, "invalid_token", "That link is invalid or has expired.")
    user.password_hash = await asyncio.to_thread(hash_password, payload.password)
    await db.commit()
    return {"status": "reset"}


@router.post("/age-attestation")
async def attest_age(
    payload: AgeAttestationRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    if not _is_adult(payload.date_of_birth):
        raise AppError(403, "underage", "You must be 18 or older to use NameOne.")
    current_user.date_of_birth = payload.date_of_birth
    current_user.adult_attested_at = datetime.now(timezone.utc)
    await db.commit()
    return {"status": "confirmed"}


@router.get("/me")
async def me(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = Depends(user_rate_limit("read")),
):
    return {"user": await _serialize_user(db, current_user)}


@router.get("/demo-users")
async def list_demo_users(db: AsyncSession = Depends(get_db)):
    if not get_settings().demo_endpoints_enabled:
        return {"demo_users": []}
    users = (
        await db.scalars(
            select(User)
            .where(User.is_demo.is_(True), User.is_synthetic.is_(False))
            .order_by(User.created_at.asc())
        )
    ).all()
    profiles = {
        p.user_id: p
        for p in (
            await db.scalars(
                select(Profile).where(Profile.user_id.in_([u.id for u in users]))
            )
        ).all()
    } if users else {}
    return {
        "demo_users": [
            {
                "id": str(u.id),
                "email": u.email,
                "display_name": u.display_name,
                "agent_name": u.agent_name,
                "agent_handle": u.agent_handle,
                "headline": profiles[u.id].headline if u.id in profiles else "",
                "profile_approved": profiles[u.id].profile_approved if u.id in profiles else False,
            }
            for u in users
        ]
    }


@router.post("/demo-login")
async def demo_login(
    payload: DemoLoginRequest,
    db: AsyncSession = Depends(get_db),
    _: None = Depends(ip_rate_limit("auth")),
):
    if not get_settings().demo_endpoints_enabled:
        raise AppError(404, "not_found", "Not found.")
    user = await db.scalar(
        select(User).where(
            User.email == payload.email.lower().strip(),
            User.is_demo.is_(True),
            User.is_synthetic.is_(False),
        )
    )
    if not user:
        raise AppError(404, "demo_user_not_found", "Requested demo account was not found.")
    user_data = await _serialize_user(db, user)
    return {
        "token": create_token(user.id, email=user.email),
        "user": user_data,
    }


@router.post("/reset-demo")
async def reset_demo_state(
    x_demo_token: str | None = Header(default=None, alias="x-demo-token"),
    _: None = Depends(ip_rate_limit("auth")),
):
    """Reseed demo accounts. Only reachable in an explicitly dev-configured instance.

    Production runs with DEBUG=false, so this endpoint 404s. When DEMO_RESET_TOKEN is
    set, the caller must also send a matching `X-Demo-Token` header.
    """
    settings = get_settings()
    if not settings.demo_endpoints_enabled:
        raise AppError(404, "not_found", "Not found.")
    if settings.demo_reset_token and not secrets.compare_digest(
        x_demo_token or "", settings.demo_reset_token
    ):
        raise AppError(403, "invalid_demo_token", "Missing or invalid X-Demo-Token header.")

    from app.seed import run_seed

    await run_seed(force_reset=True)
    return {"status": "ok"}

