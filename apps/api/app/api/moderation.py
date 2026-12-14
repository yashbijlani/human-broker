import secrets
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, ip_rate_limit, user_rate_limit
from app.core.config import get_settings
from app.core.database import get_db
from app.core.errors import AppError
from app.core.moderation import (
    REPORT_REASONS,
    block_user,
    create_report,
    list_blocks,
    list_reports,
    unblock_user,
)
from app.models.entities import User

router = APIRouter(tags=["moderation"])


class ReportRequest(BaseModel):
    subject_user_id: UUID
    reason: str = Field(max_length=80)
    details: str = Field(default="", max_length=4000)
    message_id: UUID | None = None


@router.get("/blocks")
async def get_blocks(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = Depends(user_rate_limit("read")),
):
    return {"blocks": await list_blocks(db, current_user)}


@router.post("/blocks/{user_id}")
async def add_block(
    user_id: UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = Depends(user_rate_limit("respond")),
):
    await block_user(db, current_user, user_id)
    await db.commit()
    return {"blocked": str(user_id)}


@router.delete("/blocks/{user_id}")
async def remove_block(
    user_id: UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = Depends(user_rate_limit("respond")),
):
    await unblock_user(db, current_user, user_id)
    await db.commit()
    return {"unblocked": str(user_id)}


@router.post("/reports")
async def submit_report(
    payload: ReportRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = Depends(user_rate_limit("respond")),
):
    report = await create_report(
        db,
        current_user,
        payload.subject_user_id,
        payload.reason,
        payload.details,
        payload.message_id,
    )
    await db.commit()
    return {"report_id": str(report.id), "status": report.status}


@router.get("/admin/reports")
async def admin_reports(
    status: str = Query(default="open"),
    limit: int = Query(default=100, ge=1, le=500),
    x_admin_token: str | None = Header(default=None, alias="X-Admin-Token"),
    db: AsyncSession = Depends(get_db),
    _: None = Depends(ip_rate_limit("auth")),
):
    settings = get_settings()
    # Constant-time comparison: the operator token must not be guessable byte by byte.
    if not settings.admin_token or not secrets.compare_digest(
        x_admin_token or "", settings.admin_token
    ):
        raise AppError(404, "not_found", "Not found.")
    return {
        "reports": await list_reports(db, status=status, limit=limit),
        "reasons": sorted(REPORT_REASONS),
    }
