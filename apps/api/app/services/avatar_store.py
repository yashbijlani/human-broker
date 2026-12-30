"""Avatar binary storage boundary.

Default implementation keeps bytes in Postgres (fine for early scale and tests). When
running on object storage, add a second implementation here and change the factory —
callers only depend on put/get/delete.
"""

from typing import Protocol
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.entities import UserAvatar


class AvatarStore(Protocol):
    async def get(
        self, db: AsyncSession, user_id: UUID
    ) -> tuple[bytes, str] | None: ...

    async def put(
        self, db: AsyncSession, user_id: UUID, data: bytes, content_type: str
    ) -> None: ...

    async def delete(self, db: AsyncSession, user_id: UUID) -> None: ...


class DatabaseAvatarStore:
    async def get(self, db: AsyncSession, user_id: UUID) -> tuple[bytes, str] | None:
        row = await db.scalar(
            select(UserAvatar).where(UserAvatar.user_id == user_id)
        )
        if not row:
            return None
        return row.data, row.content_type

    async def put(
        self, db: AsyncSession, user_id: UUID, data: bytes, content_type: str
    ) -> None:
        row = await db.get(UserAvatar, user_id)
        if row is None:
            db.add(UserAvatar(user_id=user_id, content_type=content_type, data=data))
        else:
            row.content_type = content_type
            row.data = data

    async def delete(self, db: AsyncSession, user_id: UUID) -> None:
        await db.execute(delete(UserAvatar).where(UserAvatar.user_id == user_id))


_store: AvatarStore = DatabaseAvatarStore()


def get_avatar_store() -> AvatarStore:
    return _store
