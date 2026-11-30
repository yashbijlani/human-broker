import hashlib
import re
from uuid import UUID, uuid4
from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.wiki import PersistentWikiStore, build_initial_profile_markdown, format_log_entry
from app.core.abuse import enforce_llm_budget
from app.core.config import get_settings
from app.core.database import get_db
from app.core.errors import AppError
from app.core.rate_limit import build_limiter
from app.core.security import LOCAL_ISSUER, verify_token
from app.models.entities import AgentMessage, Profile, User

bearer_scheme = HTTPBearer(auto_error=False)

limiter = build_limiter(get_settings().redis_url)


def make_agent_handle(display_name: str, email: str) -> str:
    """Stable, collision-resistant handle derived from the display name and email."""
    base = re.sub(r"[^a-z0-9]+", "-", display_name.lower().split()[0]).strip("-") or "user"
    digest = hashlib.sha256(email.lower().strip().encode()).hexdigest()[:6]
    return f"{base}-{digest}-agent"


def _bucket_limits(bucket: str) -> tuple[int, int]:
    settings = get_settings()
    mapping = {
        "auth": (settings.auth_rate_limit_max, settings.auth_rate_limit_window),
        "chat": (settings.chat_rate_limit_max, settings.chat_rate_limit_window),
        "outreach": (settings.outreach_rate_limit_max, settings.outreach_rate_limit_window),
        "respond": (settings.respond_rate_limit_max, settings.respond_rate_limit_window),
    }
    return mapping[bucket]


def ip_rate_limit(bucket: str):
    """Throttle unauthenticated endpoints (login, signup, demo entry) per client IP."""

    async def dependency(request: Request) -> None:
        max_requests, window = _bucket_limits(bucket)
        client = request.client.host if request.client else "unknown"
        await limiter.check(
            f"{bucket}:ip:{client}",
            max_requests=max_requests,
            window_seconds=window,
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
) -> User:
    handle = make_agent_handle(display_name, email)
    existing_handle = await db.scalar(select(User).where(User.agent_handle == handle))
    if existing_handle:
        handle = f"{handle}-{uuid4().hex[:4]}"

    first_name = display_name.split()[0] if display_name.strip() else "Personal"
    user = User(
        **({"id": user_id} if user_id else {}),
        email=email.lower().strip(),
        password_hash=password_hash,
        display_name=display_name.strip(),
        agent_name=f"{first_name}'s Agent",
        agent_handle=handle,
        is_demo=is_demo,
    )
    db.add(user)
    await db.flush()

    initial_md = build_initial_profile_markdown(user.display_name)
    initial_log = format_log_entry("init", f"Initialized profile.md for {user.display_name}")
    profile = Profile(
        user_id=user.id,
        display_name=user.display_name,
        headline=f"{user.display_name} on Human Broker",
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
            f"Hello {user.display_name} — I'm `{user.agent_handle}`, your personal AI broker. "
            "Tell me about yourself, what you're working on, and the kinds of people you want to meet. "
            "I'll maintain your persistent `profile.md` knowledge base, search other users' profiles, "
            "send introduction requests to their agents, and rank incoming requests for you."
        ),
        metadata_={"intent": "welcome"},
    )
    db.add(welcome)
    await db.flush()

    PersistentWikiStore().sync_to_disk(user.id, profile.profile_markdown, profile.wiki_log)
    return user


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: AsyncSession = Depends(get_db),
) -> User:
    if not credentials or not credentials.credentials:
        raise AppError(401, "unauthenticated", "Authentication required. Please sign in.")

    try:
        payload = verify_token(credentials.credentials)
        user_id = UUID(str(payload["sub"]))
    except Exception as exc:
        raise AppError(401, "invalid_token", "Invalid or expired authentication token.") from exc

    user = await db.get(User, user_id)
    is_external_identity = payload.get("iss") != LOCAL_ISSUER
    if not user and is_external_identity and payload.get("email"):
        # First request from a Supabase-authenticated identity: provision local records.
        # Local tokens never re-provision, so deleting an account stays deleted.
        email = str(payload["email"]).lower().strip()
        user = await db.scalar(select(User).where(User.email == email))
        if not user:
            meta = payload.get("user_metadata") or {}
            display_name = meta.get("display_name") or meta.get("full_name") or email.split("@")[0].title()
            user = await provision_user_records(
                db=db,
                email=email,
                display_name=display_name,
                user_id=user_id,
            )
            await db.commit()

    if not user:
        raise AppError(401, "user_not_found", "Authenticated user record not found.")

    return user


async def within_llm_budget(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    """DB-backed daily reasoning budget (survives restarts and worker changes)."""
    await enforce_llm_budget(db, user)
