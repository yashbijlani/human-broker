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
from app.models.entities import User, UserAvatar

router = APIRouter(prefix="/avatars", tags=["avatars"])


@router.get("/{user_id}")
async def get_avatar(user_id: UUID, db: AsyncSession = Depends(get_db)):
    row = await db.scalar(
        select(UserAvatar).join(User, User.id == UserAvatar.user_id).where(User.id == user_id)
    )
    if not row:
        return Response(status_code=404)
    return Response(
        content=row.data,
        media_type=row.content_type,
        headers={"Cache-Control": "public, max-age=31536000, immutable"},
    )
