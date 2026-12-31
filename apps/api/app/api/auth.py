import asyncio
import secrets

import httpx
from datetime import date, datetime, timezone

from fastapi import APIRouter, BackgroundTasks, Cookie, Depends, Header, Response
from pydantic import BaseModel, EmailStr, Field, field_validator
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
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
from app.core.security import create_token, hash_password, verify_password, verify_token
from app.models.entities import EmailToken, IntroductionRequest, Profile, User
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

    @field_validator("display_name")
    @classmethod
    def _clean_display_name(cls, value: str) -> str:
        # Names flow into other users' agent system prompts; keep them single-line.
        cleaned = " ".join(value.split())
        if not cleaned:
            raise ValueError("Display name must not be blank.")
        return cleaned[:100]
    # Numeric age is the primary signup input; date_of_birth kept for API back-compat.
    age: int | None = Field(default=None, ge=0, le=150)
    date_of_birth: date | None = None
    accept_terms: bool = False


class AgeAttestationRequest(BaseModel):
    age: int | None = Field(default=None, ge=0, le=150)
    date_of_birth: date | None = None


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class DemoLoginRequest(BaseModel):
    email: str = Field(max_length=320)


class SessionExchangeRequest(BaseModel):
    access_token: str = Field(min_length=10, max_length=4096)
    refresh_token: str = Field(min_length=10, max_length=4096)


REFRESH_COOKIE = "nb_refresh"
ACCESS_COOKIE = "nb_access"


def _cookie_kwargs() -> dict:
    settings = get_settings()
    return {
        "httponly": True,
        # Cross-site in production (apex -> onrender.com API): Lax would drop the cookie
        # on POST. Local debug over http needs Lax + non-Secure to work at all.
        "secure": not settings.debug,
        "samesite": "lax" if settings.debug else "none",
        "path": "/api/auth",
        "max_age": 30 * 24 * 3600,
    }


def _set_refresh_cookie(response: Response, refresh_token: str) -> None:
    response.set_cookie(REFRESH_COOKIE, refresh_token, **_cookie_kwargs())


def _set_access_cookie(response: Response, access_token: str) -> None:
    """HttpOnly session token; JS never reads or stores the bearer credential."""
    settings = get_settings()
    response.set_cookie(
        ACCESS_COOKIE,
        access_token,
        httponly=True,
        secure=not settings.debug,
        # Same deployment shape as the refresh cookie: same-origin via the web proxy
        # locally, and possibly cross-site when the API is hosted separately.
        samesite="lax" if settings.debug else "none",
        path="/api",
        max_age=72 * 3600,
    )


def _clear_access_cookie(response: Response) -> None:
    settings = get_settings()
    response.delete_cookie(
        ACCESS_COOKIE,
        path="/api",
        httponly=True,
        secure=not settings.debug,
        samesite="lax" if settings.debug else "none",
    )


@router.post("/session")
async def exchange_session(
    payload: SessionExchangeRequest,
    response: Response,
    _: None = Depends(ip_rate_limit("auth")),
):
    """Hand the browser's Supabase tokens to an httpOnly cookie.

    The refresh token never needs to live in localStorage again: the browser keeps only
    the short-lived access token in memory, and this cookie (invisible to JS) carries
    the refresh grant that /auth/refresh exchanges server-side.

    The refresh grant is bound to the access token's subject before it is stored:
    a JWT refresh token must carry the same `sub`; an opaque Supabase refresh token
    is validated against the token endpoint and the rotated grant it returns (whose
    access token must also match) becomes the cookie. A mismatched pair is refused —
    otherwise anyone could pair their own access token with someone else's refresh
    grant (or vice versa) and the cookie jar would mix identities.
    """
    settings = get_settings()
    if not settings.supabase_url:
        raise AppError(400, "supabase_not_configured", "Supabase sign-in is not configured.")
    try:
        access_subject = str(verify_token(payload.access_token)["sub"])
    except Exception as exc:
        raise AppError(401, "invalid_token", "Invalid or expired authentication token.") from exc

    cookie_refresh = payload.refresh_token
    if payload.refresh_token.count(".") == 2:
        try:
            refresh_subject = str(verify_token(payload.refresh_token)["sub"])
        except Exception as exc:
            raise AppError(401, "invalid_refresh_token", "Invalid refresh token.") from exc
    else:
        try:
            async with httpx.AsyncClient(timeout=20.0) as client:
                upstream = await client.post(
                    f"{settings.supabase_url.rstrip('/')}/auth/v1/token",
                    params={"grant_type": "refresh_token"},
                    headers={
                        "apikey": settings.supabase_anon_key,
                        "content-type": "application/json",
                    },
                    json={"refresh_token": payload.refresh_token},
                )
        except httpx.HTTPError as exc:
            raise AppError(502, "auth_upstream_unavailable", "Could not reach the identity provider.") from exc
        if upstream.status_code != 200:
            raise AppError(401, "invalid_refresh_token", "Invalid refresh token.")
        data = upstream.json()
        try:
            refresh_subject = str(verify_token(str(data.get("access_token")))["sub"])
        except Exception as exc:
            raise AppError(401, "invalid_refresh_token", "Invalid refresh token.") from exc
        if data.get("refresh_token"):
            cookie_refresh = str(data["refresh_token"])

    if refresh_subject != access_subject:
        raise AppError(401, "token_mismatch", "Access and refresh tokens belong to different users.")
    _set_refresh_cookie(response, cookie_refresh)
    _set_access_cookie(response, payload.access_token)
    return {"status": "ok"}


@router.post("/refresh")
async def refresh_session(
    response: Response,
    nb_refresh: str | None = Cookie(default=None),
    _: None = Depends(ip_rate_limit("auth")),
):
    settings = get_settings()
    if not settings.supabase_url or not nb_refresh:
        raise AppError(401, "no_session", "No session to refresh.")
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            upstream = await client.post(
                f"{settings.supabase_url.rstrip('/')}/auth/v1/token",
                params={"grant_type": "refresh_token"},
                headers={"apikey": settings.supabase_anon_key, "content-type": "application/json"},
                json={"refresh_token": nb_refresh},
            )
    except httpx.HTTPError as exc:
        raise AppError(502, "auth_upstream_unavailable", "Could not reach the identity provider.") from exc
    if upstream.status_code != 200:
        response.delete_cookie(REFRESH_COOKIE, path="/api/auth")
        _clear_access_cookie(response)
        raise AppError(401, "session_expired", "Your session has expired. Please sign in again.")
    data = upstream.json()
    if data.get("refresh_token"):
        _set_refresh_cookie(response, data["refresh_token"])
    if data.get("access_token"):
        _set_access_cookie(response, str(data["access_token"]))
    return {"access_token": data.get("access_token"), "expires_in": data.get("expires_in", 3600)}


@router.post("/session/clear")
async def clear_session(response: Response):
    response.delete_cookie(REFRESH_COOKIE, path="/api/auth")
    _clear_access_cookie(response)
    return {"status": "cleared"}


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


def _resolve_dob(age: int | None, dob: date | None) -> date:
    """Age-first signup: derive a Jan-1 DOB so age_on(dob) == entered age all year."""
    if age is not None:
        if not 18 <= age <= 120:
            raise AppError(400, "invalid_age", "Age must be between 18 and 120.")
        return date(date.today().year - age, 1, 1)
    if dob is not None:
        return dob
    raise AppError(400, "age_required", "Tell us your age to continue.")


async def _serialize_user(db: AsyncSession, user: User) -> dict:
    profile = await db.scalar(select(Profile).where(Profile.user_id == user.id))
    counts = (
        await db.execute(
            select(
                func.count(IntroductionRequest.id)
                .filter(IntroductionRequest.sender_id == user.id)
                .label("outgoing"),
                func.count(IntroductionRequest.id)
                .filter(IntroductionRequest.recipient_id == user.id)
                .label("incoming"),
                func.count(IntroductionRequest.id)
                .filter(
                    IntroductionRequest.recipient_id == user.id,
                    IntroductionRequest.status == "pending",
                )
                .label("incoming_pending"),
            )
        )
    ).one()
    outgoing_count, incoming_count, incoming_pending_count = (
        int(counts.outgoing or 0),
        int(counts.incoming or 0),
        int(counts.incoming_pending or 0),
    )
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
        "open_to_recruiter_contact": bool(getattr(user, "open_to_recruiter_contact", False)),
        "dating_open": bool(getattr(user, "dating_open", False)),
        "plan": str(getattr(user, "plan", None) or "free"),
        "onboarding_goals": list(getattr(user, "onboarding_goals", None) or []),
        "onboarding_completed_at": user.onboarding_completed_at.isoformat()
        if getattr(user, "onboarding_completed_at", None)
        else None,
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
    dob = _resolve_dob(payload.age, payload.date_of_birth)
    if not _is_adult(dob):
        raise AppError(403, "underage", "You must be 18 or older to use NameOne.")
    normalized_email = payload.email.lower().strip()
    # Hash unconditionally so existing and new addresses take the same path; the
    # response below is identical either way (no account-existence oracle).
    password_hash = await asyncio.to_thread(hash_password, payload.password)
    existing = await db.scalar(select(User).where(User.email == normalized_email))
    if existing is not None:
        return {"status": "verification_sent"}
    try:
        user = await provision_user_records(
            db=db,
            email=normalized_email,
            display_name=payload.display_name.strip(),
            password_hash=password_hash,
            is_demo=False,
        )
        user.date_of_birth = dob
        user.adult_attested_at = datetime.now(timezone.utc)
        raw_token = await issue_token(db, user.id, "verify_email", 24 * 60)
        await db.commit()
    except IntegrityError:
        # Concurrent signup for the same address (or handle collision) lost the race.
        await db.rollback()
        return {"status": "verification_sent"}
    background.add_task(send_verification_email, user, raw_token)
    return {"status": "verification_sent"}


@router.post("/login")
async def login(
    payload: LoginRequest,
    response: Response,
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
    token = create_token(user.id, email=user.email, token_version=user.token_version)
    _set_access_cookie(response, token)
    return {"token": token, "user": user_data}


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
    # Revoke every outstanding local session and any sibling emailed tokens: the reset is
    # proof of mailbox control, so nothing minted before it may survive.
    user.token_version = (user.token_version or 0) + 1
    await db.execute(
        delete(EmailToken).where(
            EmailToken.user_id == user.id, EmailToken.used_at.is_(None)
        )
    )
    await db.commit()
    return {"status": "reset"}


@router.post("/age-attestation")
async def attest_age(
    payload: AgeAttestationRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = Depends(user_rate_limit("respond")),
):
    dob = _resolve_dob(payload.age, payload.date_of_birth)
    if not _is_adult(dob):
        raise AppError(403, "underage", "You must be 18 or older to use NameOne.")
    current_user.date_of_birth = dob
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
    response: Response,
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
    token = create_token(user.id, email=user.email, token_version=user.token_version)
    _set_access_cookie(response, token)
    return {"token": token, "user": user_data}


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

