import asyncio
from datetime import datetime, timezone
from pathlib import PurePath
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, File, Header, Request, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.engine import PersonalAgentEngine, enrich_compatibility
from app.agent.profile_view import build_profile_summary, profile_section_titles
from app.agent.resume_file import (
    RESUME_FILE_MAX_BYTES,
    ResumeFileError,
    extract_resume_text,
)
from app.agent.text import extract_resume_facts
from app.core.errors import AppError
from app.agent.wiki import (
    WIKI_SCHEMA_DOCUMENT,
    apply_profile_budget,
    build_initial_profile_markdown,
    format_log_entry,
    hydrate_structured_from_markdown,
)
from app.api.deps import get_current_user, user_rate_limit, within_llm_budget
from app.core.abuse import enforce_llm_budget
from app.core.config import get_settings
from app.core.database import get_db
from app.core.idempotency import fetch_cached_response, normalize_key, store_response
from app.models.entities import User
from app.models.entities import ProfileEmbedding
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


class ResumeConfirmRequest(BaseModel):
    """User-confirmed resume facts from the upload preview (Option A)."""

    seniority: str | None = Field(default=None, max_length=32)
    remote_preference: str | None = Field(default=None, max_length=32)
    availability: str | None = Field(default=None, max_length=32)
    comp_expectation: str | None = Field(default=None, max_length=120)
    work_authorization: str | None = Field(default=None, max_length=120)
    years_experience: int | None = Field(default=None, ge=0, le=60)
    primary_role: str | None = Field(default=None, max_length=120)
    skills: list[str] = Field(default_factory=list, max_length=40)
    location: str | None = Field(default=None, max_length=120)


_SENIORITIES = {"junior", "mid", "senior", "staff"}
_REMOTES = {"remote", "hybrid", "onsite"}
_AVAILABILITIES = {"available_now", "open"}
_RESUME_EXTENSIONS = {".pdf", ".docx", ".txt", ".md"}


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


async def _apply_resume_facts(engine, profile, user, facts: dict, log_detail: str) -> None:
    """Persist confirmed resume facts onto the profile (typed cols + structured merge)."""
    for field in ("seniority", "remote_preference", "availability", "comp_expectation", "work_authorization", "years_experience", "primary_role"):
        if facts.get(field) is not None:
            setattr(profile, field, facts[field])
    structured = dict(profile.structured_data or {})
    skills = list(structured.get("skills") or [])
    for s in facts.get("skills") or []:
        s = str(s).strip()[:60]
        if s and s not in skills:
            skills.append(s)
    structured["skills"] = skills[:30]
    if facts.get("location"):
        structured["location"] = str(facts["location"]).strip()[:120]
    profile.structured_data = structured
    profile.version += 1
    profile.wiki_log += format_log_entry("import", log_detail)
    await engine.wiki_store.sync_to_disk(user.id, profile.profile_markdown, profile.wiki_log)
    await engine.refresh_embedding(user.id, profile)


@router.post("/import-resume-file")
async def import_resume_file(
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = Depends(user_rate_limit("respond")),
):
    """Upload preview only: extract facts WITHOUT saving (Option A).

    The client shows the extracted fields for confirm/correct, then saves via
    /import-resume/confirm. The raw file text is never stored.
    """
    ext = PurePath(file.filename or "").suffix.lower()
    if ext not in _RESUME_EXTENSIONS:
        raise AppError(415, "resume_unsupported_type", "Please upload a PDF, DOCX, or TXT resume.")
    data = await file.read(RESUME_FILE_MAX_BYTES + 1)
    if len(data) > RESUME_FILE_MAX_BYTES:
        raise AppError(413, "resume_too_large", "That file is over 3 MB. Please upload a smaller resume.")
    try:
        text = await asyncio.to_thread(extract_resume_text, file.filename or "", data)
    except ResumeFileError as exc:
        raise AppError(422, "resume_unreadable", str(exc)) from exc
    if len(text.strip()) < 20:
        raise AppError(
            422,
            "resume_unreadable",
            "Could not read enough text from that file (scanned/image PDFs are not supported yet). Please upload a file with a text layer, or tell your agent your details in chat.",
        )
    return {"facts": extract_resume_facts(text)}


@router.post("/import-resume/confirm")
async def import_resume_confirm(
    payload: ResumeConfirmRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = Depends(user_rate_limit("respond")),
    __: None = Depends(within_llm_budget),
):
    """Save user-confirmed resume facts (enum-normalized; unknown values dropped)."""
    engine = PersonalAgentEngine(db=db)
    profile = await engine.ensure_profile(current_user)

    def _enum(value: str | None, allowed: set[str]) -> str | None:
        v = (value or "").strip().lower()
        return v if v in allowed else None

    def _clean(value: str | None) -> str | None:
        v = (value or "").strip()
        return v[:120] if v else None

    facts = {
        "seniority": _enum(payload.seniority, _SENIORITIES),
        "remote_preference": _enum(payload.remote_preference, _REMOTES),
        "availability": _enum(payload.availability, _AVAILABILITIES),
        "comp_expectation": _clean(payload.comp_expectation),
        "work_authorization": _clean(payload.work_authorization),
        "years_experience": payload.years_experience,
        "primary_role": _clean(payload.primary_role),
        "skills": [s.strip() for s in payload.skills if s and s.strip()][:40],
        "location": _clean(payload.location),
    }
    await _apply_resume_facts(
        engine, profile, current_user, facts, "Resume imported from file (user-confirmed facts)"
    )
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


@router.post("/reset")
async def reset_profile(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = Depends(user_rate_limit("respond")),
):
    """Blank slate: erase everything the agent knows about this user.

    User-level settings (dating_open, recruiter contact) are account settings,
    not agent knowledge, and are left untouched.
    """
    engine = PersonalAgentEngine(db=db)
    profile = await engine.ensure_profile(current_user)
    profile.profile_markdown = build_initial_profile_markdown(current_user.display_name)
    profile.headline = f"{current_user.display_name} on NameOne"
    profile.structured_data = {}
    profile.hidden_sections = []
    profile.profile_approved = False
    profile.profile_approved_at = None
    profile.seniority = None
    profile.remote_preference = None
    profile.availability = None
    profile.comp_expectation = None
    profile.work_authorization = None
    profile.years_experience = None
    profile.primary_role = None
    profile.version += 1
    profile.wiki_log = format_log_entry(
        "reset", "User reset agent knowledge (blank slate)"
    )
    await engine.wiki_store.sync_to_disk(
        current_user.id, profile.profile_markdown, profile.wiki_log
    )
    # Blank slate needs no semantic vector: drop the stale embedding instead of
    # embedding the empty template. Embedding is a live provider call that can
    # hang to the HTTP timeout; the sweep worker backfills off the request path.
    await db.execute(
        delete(ProfileEmbedding).where(ProfileEmbedding.user_id == current_user.id)
    )
    await db.commit()
    return {
        "profile_summary": build_profile_summary(
            profile.profile_markdown,
            profile.hidden_sections,
            profile.display_name,
            profile.headline,
        ),
        "profile_approved": False,
        "profile_version": profile.version,
    }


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
