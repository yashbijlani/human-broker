import asyncio
import shutil
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.engine import PersonalAgentEngine
from app.api.deps import email_fingerprint, get_current_user, user_rate_limit
from app.api.requests import _serialize_request, _synthetic_flags
from app.core.config import get_settings
from app.core.database import get_db
from app.core.errors import AppError
from app.core.moderation import list_blocks
from app.core.security import verify_password
from app.models.entities import (
    AgentMessage,
    AIInvocation,
    DeletedIdentity,
    IntroductionRequest,
    PendingOutreach,
    ProfileImpression,
    User,
    UserAvatar,
)

AVATAR_MAX_BYTES = 200_000
_AVATAR_MAGIC = (
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"\x89PNG\r\n\x1a\n", "image/png"),
)

router = APIRouter(prefix="/account", tags=["account"])


class PreferencesPayload(BaseModel):
    notifications_enabled: bool | None = None
    contact_note: str | None = Field(default=None, max_length=240)
    # Intent consent opt-ins; None leaves the current value untouched (see PATCH handler).
    open_to_recruiter_contact: bool | None = None
    dating_open: bool | None = None


ONBOARDING_GOALS_ALLOWED = {"job", "hire", "cofounder", "people", "dating"}


class OnboardingGoalsPayload(BaseModel):
    goals: list[str] = Field(default_factory=list, max_length=10)


@router.patch("/onboarding-goals")
async def update_onboarding_goals(
    payload: OnboardingGoalsPayload,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = Depends(user_rate_limit("respond")),
):
    """Save onboarding checklist picks (P1). Picking Dating flips dating_open to match."""
    goals: list[str] = []
    for goal in payload.goals:
        value = goal.strip().lower()
        if value not in ONBOARDING_GOALS_ALLOWED:
            raise AppError(
                400,
                "invalid_onboarding_goal",
                f"Unknown goal '{goal}'. Pick from: {', '.join(sorted(ONBOARDING_GOALS_ALLOWED))}.",
            )
        if value not in goals:
            goals.append(value)
    current_user.onboarding_goals = goals
    if current_user.onboarding_completed_at is None:
        current_user.onboarding_completed_at = datetime.now(timezone.utc)
    current_user.dating_open = "dating" in goals
    # Picking "Find a job" is the explicit act of consent to recruiter contact.
    current_user.open_to_recruiter_contact = "job" in goals
    await db.commit()
    return {
        "onboarding_goals": goals,
        "onboarding_completed_at": current_user.onboarding_completed_at.isoformat()
        if current_user.onboarding_completed_at
        else None,
        "dating_open": current_user.dating_open,
        "open_to_recruiter_contact": current_user.open_to_recruiter_contact,
    }


@router.get("/who-found-me")
async def who_found_me(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = Depends(user_rate_limit("read")),
):
    """Who has been shown this profile in search results (P0.3), most recent first.

    Also the retention sweep: this account's impressions older than the retention
    window are pruned here, on read, instead of by a cron nobody runs.
    """
    cutoff = datetime.now(timezone.utc) - timedelta(
        days=get_settings().search_audit_retention_days
    )
    await db.execute(
        delete(ProfileImpression).where(
            ProfileImpression.profile_user_id == current_user.id,
            ProfileImpression.created_at < cutoff,
        )
    )
    rows = (
        await db.execute(
            select(
                ProfileImpression.viewer_id,
                func.count().label("times_found"),
                func.max(ProfileImpression.created_at).label("last_seen_at"),
                User.display_name,
                User.agent_handle,
            )
            .join(User, User.id == ProfileImpression.viewer_id)
            .where(ProfileImpression.profile_user_id == current_user.id)
            .group_by(
                ProfileImpression.viewer_id,
                User.display_name,
                User.agent_handle,
            )
            .order_by(func.max(ProfileImpression.created_at).desc())
            .limit(50)
        )
    ).all()
    await db.commit()
    return {
        "viewers": [
            {
                "user_id": str(viewer_id),
                "display_name": display_name,
                "agent_handle": agent_handle,
                "times_found": int(times_found),
                "last_seen_at": last_seen_at.isoformat() if last_seen_at else None,
            }
            for viewer_id, times_found, last_seen_at, display_name, agent_handle in rows
        ]
    }


@router.get("/export")
async def export_account(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = Depends(user_rate_limit("respond")),
):
    """Full machine-readable export of everything the account holds."""
    engine = PersonalAgentEngine(db=db)
    profile = await engine.ensure_profile(current_user)

    messages = (
        await db.scalars(
            select(AgentMessage)
            .where(AgentMessage.user_id == current_user.id)
            .order_by(AgentMessage.created_at.asc())
        )
    ).all()
    outgoing = (
        await db.scalars(
            select(IntroductionRequest)
            .where(IntroductionRequest.sender_id == current_user.id)
            .order_by(IntroductionRequest.created_at.asc())
        )
    ).all()
    incoming = (
        await db.scalars(
            select(IntroductionRequest)
            .where(IntroductionRequest.recipient_id == current_user.id)
            .order_by(IntroductionRequest.created_at.asc())
        )
    ).all()
    pending = (
        await db.scalars(
            select(PendingOutreach).where(PendingOutreach.user_id == current_user.id)
        )
    ).all()

    since = datetime.now(timezone.utc) - timedelta(days=30)
    usage_calls = await db.scalar(
        select(func.count())
        .select_from(AIInvocation)
        .where(AIInvocation.user_id == current_user.id, AIInvocation.created_at >= since)
    ) or 0
    tokens_in = await db.scalar(
        select(func.coalesce(func.sum(AIInvocation.input_tokens), 0)).where(
            AIInvocation.user_id == current_user.id, AIInvocation.created_at >= since
        )
    ) or 0
    tokens_out = await db.scalar(
        select(func.coalesce(func.sum(AIInvocation.output_tokens), 0)).where(
            AIInvocation.user_id == current_user.id, AIInvocation.created_at >= since
        )
    ) or 0

    await db.commit()
    synthetic_flags = await _synthetic_flags(db, [*outgoing, *incoming], current_user.id)
    return {
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "account": {
            "id": str(current_user.id),
            "email": current_user.email,
            "display_name": current_user.display_name,
            "agent_name": current_user.agent_name,
            "agent_handle": current_user.agent_handle,
            "created_at": current_user.created_at.isoformat(),
            "notifications_enabled": current_user.notifications_enabled,
            "contact_note": current_user.contact_note,
        },
        "profile": {
            "profile_markdown": profile.profile_markdown,
            "wiki_log": profile.wiki_log,
            "structured_data": profile.structured_data,
            "profile_approved": profile.profile_approved,
            "hidden_sections": profile.hidden_sections or [],
            "version": profile.version,
        },
        "blocks": await list_blocks(db, current_user),
        "messages": [
            {
                "role": m.role,
                "content": m.content,
                "metadata": m.metadata_,
                "created_at": m.created_at.isoformat(),
            }
            for m in messages
        ],
        "outgoing_requests": [
            _serialize_request(r, current_user.id, synthetic=synthetic_flags) for r in outgoing
        ],
        "incoming_requests": [
            _serialize_request(r, current_user.id, synthetic=synthetic_flags) for r in incoming
        ],
        "pending_outreaches": [
            {
                "search_intent": p.search_intent,
                "search_criteria": p.search_criteria,
                "selected_candidates": p.selected_candidates,
                "status": p.status,
                "created_at": p.created_at.isoformat(),
            }
            for p in pending
        ],
        "usage_last_30_days": {
            "ai_calls": int(usage_calls),
            "input_tokens": int(tokens_in),
            "output_tokens": int(tokens_out),
        },
    }


class DeleteAccountRequest(BaseModel):
    password: str | None = Field(default=None, max_length=128)


@router.patch("")
async def update_account_preferences(
    payload: PreferencesPayload,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = Depends(user_rate_limit("respond")),
):
    if payload.notifications_enabled is not None:
        current_user.notifications_enabled = payload.notifications_enabled
    if "contact_note" in payload.model_fields_set:
        note = (payload.contact_note or "").strip()[:240]
        current_user.contact_note = note or None
    if payload.open_to_recruiter_contact is not None:
        current_user.open_to_recruiter_contact = payload.open_to_recruiter_contact
    if payload.dating_open is not None:
        current_user.dating_open = payload.dating_open
    await db.commit()
    return {
        "notifications_enabled": current_user.notifications_enabled,
        "contact_note": current_user.contact_note,
        "open_to_recruiter_contact": current_user.open_to_recruiter_contact,
        "dating_open": current_user.dating_open,
    }


@router.post("/avatar")
async def upload_avatar(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = Depends(user_rate_limit("respond")),
):
    """Stores a small profile picture. The client downscales; the magic bytes decide the type."""
    body = await request.body()
    if not body:
        raise AppError(400, "empty_avatar", "Send the image bytes as the request body.")
    if len(body) > AVATAR_MAX_BYTES:
        raise AppError(413, "avatar_too_large", "Profile pictures must be under 200 KB.")
    content_type = next((kind for magic, kind in _AVATAR_MAGIC if body.startswith(magic)), None)
    if content_type is None:
        raise AppError(415, "unsupported_avatar", "Use a JPEG or PNG image.")

    row = await db.get(UserAvatar, current_user.id)
    if row is None:
        row = UserAvatar(user_id=current_user.id, content_type=content_type, data=body)
        db.add(row)
    else:
        row.content_type = content_type
        row.data = body
    current_user.avatar_version = (current_user.avatar_version or 0) + 1
    await db.commit()
    return {"avatar_version": current_user.avatar_version}


@router.delete("/avatar")
async def delete_avatar(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = Depends(user_rate_limit("respond")),
):
    await db.execute(delete(UserAvatar).where(UserAvatar.user_id == current_user.id))
    current_user.avatar_version = (current_user.avatar_version or 0) + 1
    await db.commit()
    return {"avatar_version": current_user.avatar_version}


@router.delete("")
async def delete_account(
    confirm: str = Query(..., description='Must be exactly "DELETE"'),
    payload: DeleteAccountRequest | None = None,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = Depends(user_rate_limit("respond")),
):
    """Irreversible account deletion: database rows and the wiki mirror directory."""
    if confirm != "DELETE":
        raise AppError(400, "confirmation_required", 'Send ?confirm=DELETE to delete the account.')
    # Re-authenticate password accounts: a stolen bearer token alone must not be
    # enough to destroy the account. Identity-provider accounts (no local password)
    # already went through Supabase to obtain the token.
    if current_user.password_hash:
        supplied = (payload.password if payload else None) or ""
        if not await asyncio.to_thread(verify_password, supplied, current_user.password_hash):
            raise AppError(403, "password_required", "Enter your password to delete your account.")

    user_id = current_user.id
    # Supabase keeps minting valid tokens for a deleted identity. Record the tombstone in the
    # same transaction as the delete so a concurrent request cannot re-provision the account.
    if current_user.auth_subject and not current_user.is_demo:
        db.add(
            DeletedIdentity(
                subject=current_user.auth_subject,
                email_hash=email_fingerprint(current_user.email),
            )
        )
    elif not current_user.is_demo:
        # A local account deleted, but the same person may still hold a Supabase identity for
        # that mailbox; refuse to hand a fresh account back to whoever presents it next.
        db.add(
            DeletedIdentity(
                subject=f"local:{user_id}",
                email_hash=email_fingerprint(current_user.email),
            )
        )
    await db.delete(current_user)
    await db.commit()

    shutil.rmtree(
        f"{get_settings().wiki_storage_dir}/{user_id}",
        ignore_errors=True,
    )
    return {"deleted": True}
