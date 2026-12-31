import hashlib
import re
from datetime import date, datetime, timezone
from uuid import UUID

import httpx
from fastapi import Cookie, Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.wiki import PersistentWikiStore, build_initial_profile_markdown, format_log_entry
from app.core.abuse import enforce_llm_budget
from app.core.config import get_settings
from app.core.database import get_db
from app.core.errors import AppError
from app.core.net import client_ip
from app.core.rate_limit import build_limiter
from app.core.security import LOCAL_ISSUER, verify_token
from app.models.entities import AgentMessage, DeletedIdentity, Profile, User

bearer_scheme = HTTPBearer(auto_error=False)

limiter = build_limiter(get_settings().redis_url)


def make_agent_handle(display_name: str) -> str:
    """A handle a human can read aloud: their first name, numbered only on collision."""
    first = display_name.strip().split()[0] if display_name.strip() else ""
    return re.sub(r"[^a-z0-9]+", "", first.lower()) or "agent"


def _bucket_limits(bucket: str) -> tuple[int, int]:
    settings = get_settings()
    mapping = {
        "auth": (settings.auth_rate_limit_max, settings.auth_rate_limit_window),
        "chat": (settings.chat_rate_limit_max, settings.chat_rate_limit_window),
        "outreach": (settings.outreach_rate_limit_max, settings.outreach_rate_limit_window),
        "respond": (settings.respond_rate_limit_max, settings.respond_rate_limit_window),
        "read": (settings.read_rate_limit_max, settings.read_rate_limit_window),
    }
    return mapping[bucket]


def ip_rate_limit(bucket: str):
    """Throttle unauthenticated endpoints (login, signup, demo entry) per client IP.

    The auth bucket is also checked under a single global key. Per-address limits are only as
    good as the address, and a client that can pick its own (or rotate a pool) would otherwise
    turn password hashing into an unbounded CPU sink.
    """

    async def dependency(request: Request) -> None:
        settings = get_settings()
        max_requests, window = _bucket_limits(bucket)
        client = client_ip(request)
        await limiter.check(
            f"{bucket}:ip:{client}",
            max_requests=max_requests,
            window_seconds=window,
        )
        # Global ceiling checked AFTER the per-IP bucket: a single address that is
        # already rate-limited must not keep incrementing (and exhausting) the shared
        # global counter, which would turn a 429 at one IP into an auth outage for
        # everyone.
        if bucket == "auth":
            await limiter.check(
                "auth:global",
                max_requests=settings.auth_global_rate_limit_max,
                window_seconds=settings.auth_global_rate_limit_window,
            )

    return dependency


def signup_ip_cap():
    """Daily cap on account creation per address (defence against mass signup)."""

    async def dependency(request: Request) -> None:
        settings = get_settings()
        cap = settings.signup_daily_ip_cap
        if cap <= 0:
            return
        await limiter.check(
            f"signup:day:{client_ip(request)}",
            max_requests=cap,
            window_seconds=86_400,
        )

    return dependency


def user_rate_limit(bucket: str):
    """Throttle authenticated LLM-heavy endpoints per user."""

    async def dependency(user: User = Depends(get_current_user)) -> None:
        max_requests, window = _bucket_limits(bucket)
        await limiter.check(
            f"{bucket}:user:{user.id}",
            max_requests=max_requests,
            window_seconds=window,
        )

    return dependency


async def provision_user_records(
    db: AsyncSession,
    email: str,
    display_name: str,
    password_hash: str = "",
    user_id: UUID | None = None,
    is_demo: bool = False,
    auth_subject: str | None = None,
) -> User:
    # Single-line, whitespace-collapsed: names are interpolated into other agents'
    # prompts, and embedded newlines are a prompt-injection vector.
    display_name = " ".join((display_name or "Personal").split())[:100] or "Personal"
    base_handle = make_agent_handle(display_name)
    handle = base_handle
    suffix = 1
    while await db.scalar(select(User.id).where(User.agent_handle == handle)):
        suffix += 1
        handle = f"{base_handle}-{suffix}"

    first_name = display_name.split()[0] if display_name.strip() else "Personal"
    user = User(
        **({"id": user_id} if user_id else {}),
        email=email.lower().strip(),
        password_hash=password_hash,
        display_name=display_name.strip(),
        agent_name=f"{first_name}'s Agent",
        agent_handle=handle,
        is_demo=is_demo,
        auth_subject=auth_subject,
        # Dev/test accounts skip the mailbox and age steps; production signup does not.
        **(
            {
                "email_verified_at": datetime.now(timezone.utc),
                "adult_attested_at": datetime.now(timezone.utc),
                "date_of_birth": date(1990, 1, 1),
            }
            if get_settings().debug
            else {}
        ),
    )
    db.add(user)
    await db.flush()

    initial_md = build_initial_profile_markdown(user.display_name)
    initial_log = format_log_entry("init", f"Initialized profile.md for {user.display_name}")
    profile = Profile(
        user_id=user.id,
        display_name=user.display_name,
        headline=f"{user.display_name} on NameOne",
        profile_markdown=initial_md,
        wiki_log=initial_log,
        structured_data={},
        profile_approved=False,
        version=1,
    )
    db.add(profile)

    welcome = AgentMessage(
        user_id=user.id,
        role="assistant",
        content=(
            f"Hello {user.display_name} — I'm your personal AI broker. "
            "Tell me about yourself, what you're working on, and the kinds of people you want to meet. "
            "I'll keep track of what you share, search other people's profiles, "
            "send introduction requests to their agents, and rank incoming requests for you."
        ),
        metadata_={"intent": "welcome"},
    )
    db.add(welcome)
    await db.flush()

    await PersistentWikiStore().sync_to_disk(user.id, profile.profile_markdown, profile.wiki_log)
    return user


def email_fingerprint(email: str) -> str:
    """Stable one-way identifier used by the deletion tombstone (no plaintext PII)."""
    return hashlib.sha256(email.lower().strip().encode("utf-8")).hexdigest()


async def _supabase_email_confirmed(subject: str, payload: dict) -> bool:
    """Whether Supabase has confirmed this identity's email address.

    Access tokens do not carry `email_verified` (only ID tokens do), so the authoritative
    answer comes from the Admin API when a service-role key is configured. Without one we
    fall back to the ID-token claim and otherwise refuse the link — never link on ignorance.
    """
    settings = get_settings()
    if settings.supabase_service_role_key and settings.supabase_url:
        url = f"{settings.supabase_url.rstrip('/')}/auth/v1/admin/users/{subject}"
        headers = {
            "Authorization": f"Bearer {settings.supabase_service_role_key}",
            "apikey": settings.supabase_service_role_key,
        }
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(8.0)) as client:
                response = await client.get(url, headers=headers)
            if response.status_code == 200:
                return bool(response.json().get("email_confirmed_at"))
        except Exception:  # noqa: BLE001 - fail closed, the caller refuses the link
            return False
        return False
    return payload.get("email_verified") is True


async def _deleted_identity(
    db: AsyncSession, *, subject: str | None = None, email: str | None = None
) -> DeletedIdentity | None:
    if subject:
        tombstone = await db.get(DeletedIdentity, subject)
        if tombstone:
            return tombstone
    if email:
        return await db.scalar(
            select(DeletedIdentity).where(
                DeletedIdentity.email_hash == email_fingerprint(email)
            )
        )
    return None


async def _resolve_external_identity(
    db: AsyncSession, subject: UUID, payload: dict
) -> User:
    """Map a Supabase identity onto a local account, without trusting the email alone.

    Provisioning is keyed on the Supabase `sub`, so a second identity can never inherit an
    account just by presenting the same address. The one exception is an already-linked
    account whose local password is empty (it was itself created through an identity
    provider) *and* a mailbox that Supabase reports as confirmed.
    """
    subject_str = str(subject)
    email = str(payload.get("email") or "").lower().strip()

    if await _deleted_identity(db, subject=subject_str):
        raise AppError(
            401,
            "account_deleted",
            "This account was deleted. It cannot be restored by signing in again.",
        )

    # An identity we have already linked keeps its local account, whatever its email says.
    linked = await db.scalar(select(User).where(User.auth_subject == subject_str))
    if linked:
        return linked

    if email:
        owner = await db.scalar(select(User).where(User.email == email))
        if owner:
            # A password account can never be claimed by an external identity: whoever holds
            # the mailbox is not necessarily whoever holds the account.
            if owner.password_hash or not await _supabase_email_confirmed(subject_str, payload):
                raise AppError(
                    409,
                    "email_already_registered",
                    "This email is already registered. Sign in the way you registered.",
                )
            owner.auth_subject = subject_str
            await db.commit()
            return owner

    # No live account owns this address, but one used to: do not let a session for the
    # deleted identity provision a fresh one. Checked after the owner lookup so a person
    # who deleted an account and registered again with a password is not locked out.
    if email and await _deleted_identity(db, email=email):
        raise AppError(
            401,
            "account_deleted",
            "This account was deleted. It cannot be restored by signing in again.",
        )

    if not email:
        raise AppError(
            401, "missing_email", "The authentication token does not carry an email address."
        )

    meta = payload.get("user_metadata") or {}
    display_name = (
        meta.get("display_name")
        or meta.get("full_name")
        or email.split("@")[0].replace(".", " ").replace("_", " ").title()
    )
    user = await provision_user_records(
        db=db,
        email=email,
        display_name=display_name,
        user_id=subject,
        auth_subject=subject_str,
    )
    if user.email_verified_at is None and email:
        # Only an authoritative signal counts (Admin API confirmation or verified claim);
        # a project with email confirmation disabled must not mint "verified" accounts.
        if await _supabase_email_confirmed(subject_str, payload):
            user.email_verified_at = datetime.now(timezone.utc)
    await db.commit()
    return user


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    access_cookie: str | None = Cookie(default=None, alias="nb_access"),
    db: AsyncSession = Depends(get_db),
) -> User:
    token = (
        credentials.credentials
        if credentials and credentials.credentials
        else access_cookie
    )
    if not token:
        raise AppError(401, "unauthenticated", "Authentication required. Please sign in.")

    try:
        payload = verify_token(token)
        user_id = UUID(str(payload["sub"]))
    except Exception as exc:
        raise AppError(401, "invalid_token", "Invalid or expired authentication token.") from exc

    user = await db.get(User, user_id)
    if not user and payload.get("iss") != LOCAL_ISSUER:
        user = await _resolve_external_identity(db, user_id, payload)

    if not user:
        raise AppError(401, "user_not_found", "Authenticated user record not found.")

    # Local tokens carry the user's token version; a password reset bumps it, revoking
    # every session minted before. Tokens without the claim predate the bump (version 0).
    if payload.get("iss") == LOCAL_ISSUER:
        try:
            token_version = int(payload.get("tv") or 0)
        except (TypeError, ValueError):
            token_version = -1
        if token_version != (user.token_version or 0):
            raise AppError(401, "token_revoked", "This session is no longer valid. Please sign in again.")

    return user


async def within_llm_budget(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    """DB-backed daily reasoning budget (survives restarts and worker changes)."""
    await enforce_llm_budget(db, user)
