from datetime import datetime, timezone
import time
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.engine import PersonalAgentEngine
from app.agent.protocol import SearchCriteria
from app.agent.text import build_search_criteria
from app.agent.wiki import profile_is_complete
from app.api.deps import get_current_user, user_rate_limit
from app.core.abuse import enforce_discovery_quota
from app.core.database import get_db
from app.core.errors import AppError
from app.models.entities import SavedSearch, User

router = APIRouter(prefix="/saved-searches", tags=["saved-searches"])


SAVED_SEARCHES_MAX_PER_USER = 50


class CreateSavedSearch(BaseModel):
    query_text: str = Field(min_length=1, max_length=2000)
    name: str | None = Field(default=None, max_length=120)
    alerts_enabled: bool = True


class UpdateSavedSearch(BaseModel):
    name: str | None = Field(default=None, max_length=120)
    alerts_enabled: bool | None = None


def _serialize(s: SavedSearch) -> dict:
    return {
        "id": str(s.id),
        "name": s.name,
        "query_text": s.query_text,
        "intent_kind": s.intent_kind,
        "criteria": s.criteria or {},
        "last_result_ids": s.last_result_ids or [],
        "last_run_at": s.last_run_at.isoformat() if s.last_run_at else None,
        "alerts_enabled": bool(getattr(s, "alerts_enabled", True)),
        "last_alerted_at": s.last_alerted_at.isoformat() if getattr(s, "last_alerted_at", None) else None,
        "created_at": s.created_at.isoformat() if s.created_at else None,
    }


@router.post("")
async def create_saved_search(
    payload: CreateSavedSearch,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = Depends(user_rate_limit("respond")),
):
    count = await db.scalar(
        select(func.count())
        .select_from(SavedSearch)
        .where(SavedSearch.user_id == current_user.id)
    ) or 0
    if count >= SAVED_SEARCHES_MAX_PER_USER:
        raise AppError(
            400,
            "saved_search_limit",
            f"You can save up to {SAVED_SEARCHES_MAX_PER_USER} searches. Delete one to add another.",
        )
    criteria = build_search_criteria(payload.query_text)
    saved = SavedSearch(
        user_id=current_user.id,
        name=(payload.name or payload.query_text[:120]).strip(),
        query_text=payload.query_text,
        criteria=criteria.model_dump(),
        intent_kind=criteria.intent_kind,
        last_result_ids=[],
        alerts_enabled=payload.alerts_enabled,
    )
    db.add(saved)
    await db.commit()
    await db.refresh(saved)
    return _serialize(saved)


@router.get("")
async def list_saved_searches(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = Depends(user_rate_limit("read")),
):
    rows = (await db.scalars(select(SavedSearch).where(SavedSearch.user_id == current_user.id).order_by(SavedSearch.created_at.desc()))).all()
    return [_serialize(r) for r in rows]


async def _mine(db, user_id, saved_id: UUID) -> SavedSearch:
    saved = await db.get(SavedSearch, saved_id)
    if not saved or saved.user_id != user_id:
        raise AppError(404, "saved_search_not_found", "Saved search not found.")
    return saved


@router.patch("/{saved_id}")
async def update_saved_search(
    saved_id: UUID,
    payload: UpdateSavedSearch,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = Depends(user_rate_limit("respond")),
):
    saved = await _mine(db, current_user.id, saved_id)
    if payload.name is not None:
        cleaned = payload.name.strip()
        if cleaned:
            saved.name = cleaned[:120]
    if payload.alerts_enabled is not None:
        saved.alerts_enabled = payload.alerts_enabled
    await db.commit()
    await db.refresh(saved)
    return _serialize(saved)


@router.delete("/{saved_id}")
async def delete_saved_search(
    saved_id: UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = Depends(user_rate_limit("respond")),
):
    saved = await _mine(db, current_user.id, saved_id)
    await db.delete(saved)
    await db.commit()
    return {"deleted": True}


@router.post("/{saved_id}/run")
async def run_saved_search(
    saved_id: UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = Depends(user_rate_limit("respond")),
):
    saved = await _mine(db, current_user.id, saved_id)
    engine = PersonalAgentEngine(db=db)
    profile = await engine.ensure_profile(current_user)
    if not profile_is_complete(profile):
        return {"candidates": [], "new_matches": [], "profile_incomplete": True}
    try:
        await enforce_discovery_quota(db, current_user)
    except AppError:
        return {"candidates": [], "new_matches": [], "quota_exceeded": True}
    criteria = SearchCriteria.model_validate(saved.criteria or {"intent_summary": saved.query_text})
    started = time.perf_counter()
    turn_started_at = datetime.now(timezone.utc)
    candidates, _summary = await engine.discover_and_rank_candidates(current_user, profile, criteria)
    # Record the run exactly like a chat search: SearchEvent backs the daily
    # discovery quota and ProfileImpression backs "who found me". Without this a
    # saved-search loop bypasses the quota and leaves no audit trail.
    await engine._record_search_audit(
        current_user,
        saved.query_text,
        criteria,
        candidates,
        latency_ms=int((time.perf_counter() - started) * 1000),
        turn_started_at=turn_started_at,
    )
    new_ids = [str(c["recipient_user_id"]) for c in candidates]
    previous = set(saved.last_result_ids or [])
    new_matches = [i for i in new_ids if i not in previous]
    saved.last_result_ids = new_ids
    saved.last_run_at = datetime.now(timezone.utc)
    await db.commit()
    return {"candidates": candidates, "new_matches": new_matches}
