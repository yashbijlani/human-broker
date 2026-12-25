from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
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


class CreateSavedSearch(BaseModel):
    query_text: str = Field(min_length=1, max_length=2000)
    name: str | None = Field(default=None, max_length=120)


def _serialize(s: SavedSearch) -> dict:
    return {
        "id": str(s.id),
        "name": s.name,
        "query_text": s.query_text,
        "intent_kind": s.intent_kind,
        "criteria": s.criteria or {},
        "last_result_ids": s.last_result_ids or [],
        "last_run_at": s.last_run_at.isoformat() if s.last_run_at else None,
        "created_at": s.created_at.isoformat() if s.created_at else None,
    }


@router.post("")
async def create_saved_search(
    payload: CreateSavedSearch,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = Depends(user_rate_limit("respond")),
):
    criteria = build_search_criteria(payload.query_text)
    saved = SavedSearch(
        user_id=current_user.id,
        name=(payload.name or payload.query_text[:120]).strip(),
        query_text=payload.query_text,
        criteria=criteria.model_dump(),
        intent_kind=criteria.intent_kind,
        last_result_ids=[],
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
    candidates, _summary = await engine.discover_and_rank_candidates(current_user, profile, criteria)
    new_ids = [str(c["recipient_user_id"]) for c in candidates]
    previous = set(saved.last_result_ids or [])
    new_matches = [i for i in new_ids if i not in previous]
    saved.last_result_ids = new_ids
    saved.last_run_at = datetime.now(timezone.utc)
    await db.commit()
    return {"candidates": candidates, "new_matches": new_matches}
