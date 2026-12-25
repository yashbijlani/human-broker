from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, Header, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.engine import PersonalAgentEngine, enrich_compatibility
from app.agent.profile_view import build_profile_summary, profile_section_titles
from app.agent.text import extract_resume_facts
from app.agent.wiki import (
    WIKI_SCHEMA_DOCUMENT,
    apply_profile_budget,
    format_log_entry,
    hydrate_structured_from_markdown,
)
from app.api.deps import get_current_user, user_rate_limit, within_llm_budget
from app.core.abuse import enforce_llm_budget
from app.core.config import get_settings
from app.core.database import get_db
from app.core.idempotency import fetch_cached_response, normalize_key, store_response
from app.models.entities import User
from app.services.notifications import send_incoming_notifications
from app.services.jobs import enqueue_job

router = APIRouter(prefix="/profile", tags=["profile"])


class UpdateProfileRequest(BaseModel):
    """Server-side edit path (chat is the primary interface). Not surfaced in the UI."""

    profile_markdown: str = Field(min_length=10, max_length=20000)
    headline: str | None = Field(default=None, max_length=240)
    approve: bool | None = None
    hidden_sections: list[str] | None = None


class VisibilityRequest(BaseModel):
    """Sections the owner wants hidden from other agents (P0.5)."""

    hidden_sections: list[str] = Field(default_factory=list, max_length=20)


class ResumeImportRequest(BaseModel):
    text: str = Field(min_length=20, max_length=20000)


class ApproveProfileRequest(BaseModel):
    pending_outreach_id: UUID | None = None
    selected_recipient_ids: list[UUID] | None = None


def _profile_payload(profile, *, debug: bool = False) -> dict:
    summary = build_profile_summary(
        profile.profile_markdown,
        profile.hidden_sections,
        profile.display_name,
        profile.headline,
    )
    payload = {
        "display_name": summary["display_name"],
        "headline": summary["headline"],
        "summary": summary["summary"],
        "sections": summary["sections"],
        "approved": profile.profile_approved,
        # Owner-only visibility state (P0.5): titles + which are hidden. Never added
        # to build_profile_summary itself — that projection is shared with others.
        "hidden_sections": list(profile.hidden_sections or []),
        "section_titles": profile_section_titles(profile.profile_markdown),
        "typed": {
            "seniority": getattr(profile, "seniority", None),
            "remote_preference": getattr(profile, "remote_preference", None),
            "availability": getattr(profile, "availability", None),
            "comp_expectation": getattr(profile, "comp_expectation", None),
            "work_authorization": getattr(profile, "work_authorization", None),
            "years_experience": getattr(profile, "years_experience", None),
            "primary_role": getattr(profile, "primary_role", None),
        },
    }
    if debug:
        # Operator/debug visibility only; never shipped in production responses.
        payload["structured_data"] = profile.structured_data
        payload["profile_markdown"] = profile.profile_markdown
        payload["version"] = profile.version
    return payload


@router.get("")
async def get_profile(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = Depends(user_rate_limit("read")),
):
    """Client-safe view of what the agent knows. Raw Markdown is debug-only."""
    engine = PersonalAgentEngine(db=db)
    profile = await engine.ensure_profile(current_user)
    await db.commit()
    return _profile_payload(profile, debug=get_settings().debug)


@router.patch("/visibility")
async def update_visibility(
    payload: VisibilityRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = Depends(user_rate_limit("respond")),
):
    """Set which profile sections stay hidden from other agents (P0.5).

    Titles are validated against the profile's actual headings and stored in
    canonical form, so a client cannot hide a section that does not exist.
    """
    engine = PersonalAgentEngine(db=db)
    profile = await engine.ensure_profile(current_user)
    valid = {t.lower(): t for t in profile_section_titles(profile.profile_markdown)}
    kept: list[str] = []
    seen: set[str] = set()
    for heading in payload.hidden_sections:
        canonical = valid.get(heading.strip().lower())
        if canonical and canonical.lower() not in seen:
            seen.add(canonical.lower())
            kept.append(canonical)
    profile.hidden_sections = kept
    profile.version += 1
    profile.wiki_log += format_log_entry(
        "visibility", f"Hidden sections updated: {kept or 'none'}"
    )
    await db.commit()
    return _profile_payload(profile, debug=get_settings().debug)


@router.post("/import-resume")
async def import_resume(
    payload: ResumeImportRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = Depends(user_rate_limit("respond")),
    __: None = Depends(within_llm_budget),
):
    """Deterministic resume import: typed facts + skills/location into structured_data."""
    engine = PersonalAgentEngine(db=db)
    profile = await engine.ensure_profile(current_user)
    facts = extract_resume_facts(payload.text)
    for field in ("seniority", "remote_preference", "availability", "comp_expectation", "work_authorization", "years_experience", "primary_role"):
        if facts.get(field) is not None:
            setattr(profile, field, facts[field])
    structured = dict(profile.structured_data or {})
    skills = list(structured.get("skills") or [])
    for s in facts.get("skills") or []:
        if s not in skills:
            skills.append(s)
    structured["skills"] = skills[:30]
    if facts.get("location"):
        structured["location"] = facts["location"]
    profile.structured_data = structured
    profile.version += 1
    profile.wiki_log += format_log_entry("import", "Resume imported (typed facts extracted)")
    await engine.wiki_store.sync_to_disk(current_user.id, profile.profile_markdown, profile.wiki_log)
    await engine.refresh_embedding(current_user.id, profile)
    await db.commit()
    return _profile_payload(profile, debug=get_settings().debug)


@router.put("")
async def update_profile(
    payload: UpdateProfileRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = Depends(user_rate_limit("respond")),
    __: None = Depends(within_llm_budget),
):
    """Keep the typed index in sync when the raw profile is edited server-side."""
    engine = PersonalAgentEngine(db=db)
    profile = await engine.ensure_profile(current_user)

    markdown, derived_headline, structured, extra = hydrate_structured_from_markdown(
        payload.profile_markdown.strip(), profile.structured_data
    )
    # A manual edit must respect the same budget as model output.
    markdown = apply_profile_budget(
        markdown,
        display_name=current_user.display_name,
        structured=structured,
        extra_sections=extra,
    )
    profile.profile_markdown = markdown
    profile.structured_data = structured.model_dump()
    profile.headline = (payload.headline or derived_headline or profile.headline).strip()
    if payload.hidden_sections is not None:
        profile.hidden_sections = [h.strip() for h in payload.hidden_sections if h.strip()]
    if payload.approve is True and not profile.profile_approved:
        profile.profile_approved = True
        profile.profile_approved_at = datetime.now(timezone.utc)
        profile.wiki_log += format_log_entry("approve", "User approved the shared summary")
    profile.version += 1
    profile.wiki_log += format_log_entry("edit", "Profile edited server-side")
    await engine.wiki_store.sync_to_disk(current_user.id, profile.profile_markdown, profile.wiki_log)
    # Embedding refresh on write (no-op until an embedding model is configured);
    # runs pre-commit so the outer commit persists it, matching chat ingest.
    await engine.refresh_embedding(current_user.id, profile)
    await db.commit()
    return _profile_payload(profile, debug=get_settings().debug)


@router.post("/approve")
async def approve_profile(
    payload: ApproveProfileRequest,
    request: Request,
    background: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = Depends(user_rate_limit("outreach")),
    x_idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
):
    key = normalize_key(x_idempotency_key)
    cached = await fetch_cached_response(db, current_user.id, "profile.approve", key)
    if cached is not None:
        return cached
    # After the replay cache, mirroring chat: retries of a completed approve
    # must not be rejected by an exhausted budget.
    await enforce_llm_budget(db, current_user)

    engine = PersonalAgentEngine(db=db, request_id=getattr(request.state, "request_id", None))
    result = await engine.approve_profile_and_dispatch_pending(
        user=current_user,
        updated_markdown=None,
        pending_outreach_id=payload.pending_outreach_id,
        selected_recipient_ids=payload.selected_recipient_ids,
    )
    await store_response(db, current_user.id, "profile.approve", key, result)
    await db.commit()

    if engine.notifications:
        background.add_task(enqueue_job, "notify", engine.notifications)
    if engine.pending_compatibility_ids:
        background.add_task(enqueue_job, "enrich", engine.pending_compatibility_ids)
    return result
