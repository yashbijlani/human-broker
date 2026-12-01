from datetime import datetime, timezone
from uuid import UUID
from fastapi import APIRouter, BackgroundTasks, Depends, Header, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.engine import PersonalAgentEngine
from app.agent.safety import profile_headings
from app.agent.wiki import (
    WIKI_SCHEMA_DOCUMENT,
    format_log_entry,
    hydrate_structured_from_markdown,
)
from app.api.deps import get_current_user, user_rate_limit, within_llm_budget
from app.core.database import get_db
from app.core.idempotency import fetch_cached_response, normalize_key, store_response
from app.models.entities import User
from app.services.notifications import send_incoming_notifications

router = APIRouter(prefix="/profile", tags=["profile"])


class UpdateProfileRequest(BaseModel):
    profile_markdown: str = Field(min_length=10, max_length=20000)
    headline: str | None = Field(default=None, max_length=240)
    approve: bool | None = None
    hidden_sections: list[str] | None = None


class ApproveProfileRequest(BaseModel):
    profile_markdown: str | None = None
    pending_outreach_id: UUID | None = None
    selected_recipient_ids: list[UUID] | None = None


@router.get("")
async def get_profile(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    engine = PersonalAgentEngine(db=db)
    profile = await engine.ensure_profile(current_user)
    await db.commit()
    return {
        "user_id": str(current_user.id),
        "display_name": profile.display_name,
        "agent_handle": current_user.agent_handle,
        "headline": profile.headline,
        "profile_markdown": profile.profile_markdown,
        "wiki_log": profile.wiki_log,
        "structured_data": profile.structured_data,
        "profile_approved": profile.profile_approved,
        "profile_approved_at": profile.profile_approved_at.isoformat() if profile.profile_approved_at else None,
        "hidden_sections": profile.hidden_sections or [],
        "available_sections": profile_headings(profile.profile_markdown),
        "version": profile.version,
        "schema_doc": WIKI_SCHEMA_DOCUMENT,
    }


@router.put("")
async def update_profile(
    payload: UpdateProfileRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    engine = PersonalAgentEngine(db=db)
    profile = await engine.ensure_profile(current_user)
    profile.profile_markdown = payload.profile_markdown.strip()
    if payload.headline is not None:
        profile.headline = payload.headline.strip()
    # Keep the typed matching index and fact ledger consistent with the edited Markdown.
    _, _, rehydrated, _ = hydrate_structured_from_markdown(
        profile.profile_markdown, profile.structured_data
    )
    profile.structured_data = rehydrated.model_dump()
    if payload.hidden_sections is not None:
        available = {heading.lower() for heading in profile_headings(profile.profile_markdown)}
        profile.hidden_sections = [
            heading
            for heading in payload.hidden_sections
            if heading.strip().lower() in available
        ]
    profile.version += 1
    profile.wiki_log += format_log_entry("manual_edit", "User reviewed and updated profile.md")
    if payload.approve is True and not profile.profile_approved:
        profile.profile_approved = True
        profile.profile_approved_at = datetime.now(timezone.utc)
        profile.wiki_log += format_log_entry("approve", "User approved profile.md for agent outreach sharing")

    engine.wiki_store.sync_to_disk(current_user.id, profile.profile_markdown, profile.wiki_log)
    await engine.refresh_embedding(current_user.id, profile)
    await db.commit()
    return {
        "display_name": profile.display_name,
        "headline": profile.headline,
        "profile_markdown": profile.profile_markdown,
        "wiki_log": profile.wiki_log,
        "profile_approved": profile.profile_approved,
        "profile_approved_at": profile.profile_approved_at.isoformat() if profile.profile_approved_at else None,
        "hidden_sections": profile.hidden_sections or [],
        "available_sections": profile_headings(profile.profile_markdown),
        "version": profile.version,
    }


@router.post("/approve")
async def approve_profile(
    payload: ApproveProfileRequest,
    request: Request,
    background: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = Depends(user_rate_limit("outreach")),
    __: None = Depends(within_llm_budget),
    x_idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
):
    key = normalize_key(x_idempotency_key)
    cached = await fetch_cached_response(db, current_user.id, "profile.approve", key)
    if cached is not None:
        return cached

    engine = PersonalAgentEngine(db=db, request_id=getattr(request.state, "request_id", None))
    result = await engine.approve_profile_and_dispatch_pending(
        user=current_user,
        updated_markdown=payload.profile_markdown,
        pending_outreach_id=payload.pending_outreach_id,
        selected_recipient_ids=payload.selected_recipient_ids,
    )
    await store_response(db, current_user.id, "profile.approve", key, result)
    await db.commit()

    if engine.notifications:
        background.add_task(send_incoming_notifications, engine.notifications)
    return result