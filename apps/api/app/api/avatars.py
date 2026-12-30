"""Public avatar delivery.

Uploaded pictures are small and are only ever served by id + version, so the URL is safe to
cache for a year: a new upload bumps `User.avatar_version`, which changes the URL the UI asks
for. Nothing here needs authentication — the bytes are the same thing a profile card shows.
"""

from uuid import UUID

from fastapi import APIRouter, Depends, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.models.entities import User
from app.services.avatar_store import get_avatar_store

router = APIRouter(prefix="/avatars", tags=["avatars"])


@router.get("/{user_id}")
async def get_avatar(user_id: UUID, db: AsyncSession = Depends(get_db)):
    user = await db.scalar(select(User.id).where(User.id == user_id))
    if not user:
        return Response(status_code=404)
    stored = await get_avatar_store().get(db, user_id)
    if not stored:
        return Response(status_code=404)
    data, content_type = stored
    return Response(
        content=data,
        media_type=content_type,
        headers={"Cache-Control": "public, max-age=31536000, immutable"},
    )
