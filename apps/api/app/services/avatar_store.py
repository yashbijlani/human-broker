"""Avatar binary storage boundary.

Default implementation keeps bytes in Postgres (fine for early scale and tests). The S3
adapter stores the object as the source of truth when AVATAR_STORAGE_BACKEND=s3 —
callers only depend on put/get/delete.
"""

import asyncio
from typing import Any, Protocol
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.storage import build_s3_client, is_missing_key_error, read_s3_body
from app.core.config import get_settings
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


class S3AvatarStore:
    """Stores avatar bytes at `<prefix>/avatars/<user_id>`; the object is authoritative."""

    def __init__(self, bucket: str, prefix: str = "nameone", *, client: Any | None = None):
        if not bucket:
            raise ValueError("S3 bucket is required when avatar storage backend is 's3'")
        if client is None:
            client = build_s3_client(get_settings())
        self.bucket = bucket
        self.prefix = prefix.strip("/")
        self.client = client

    def _key(self, user_id: UUID) -> str:
        suffix = f"avatars/{user_id}"
        return f"{self.prefix}/{suffix}" if self.prefix else suffix

    async def get(self, db: AsyncSession, user_id: UUID) -> tuple[bytes, str] | None:
        def _get() -> tuple[bytes, str] | None:
            try:
                response = self.client.get_object(Bucket=self.bucket, Key=self._key(user_id))
            except Exception as exc:
                if is_missing_key_error(exc):
                    return None
                raise
            return (
                read_s3_body(response["Body"]),
                response.get("ContentType") or "application/octet-stream",
            )

        return await asyncio.to_thread(_get)

    async def put(
        self, db: AsyncSession, user_id: UUID, data: bytes, content_type: str
    ) -> None:
        await asyncio.to_thread(
            self.client.put_object,
            Bucket=self.bucket,
            Key=self._key(user_id),
            Body=data,
            ContentType=content_type,
        )
        # Keep no stale Postgres copy around if the deployment previously used the DB backend.
        await db.execute(delete(UserAvatar).where(UserAvatar.user_id == user_id))

    async def delete(self, db: AsyncSession, user_id: UUID) -> None:
        await asyncio.to_thread(
            self.client.delete_object, Bucket=self.bucket, Key=self._key(user_id)
        )
        await db.execute(delete(UserAvatar).where(UserAvatar.user_id == user_id))


_store: AvatarStore | None = None
_store_key: tuple[Any, ...] | None = None


def get_avatar_store() -> AvatarStore:
    global _store, _store_key
    settings = get_settings()
    backend = (settings.avatar_storage_backend or "database").strip().lower()
    if backend == "database":
        key: tuple[Any, ...] = ("database",)
        if _store_key != key:
            _store = DatabaseAvatarStore()
            _store_key = key
        return _store
    if backend == "s3":
        key = (
            "s3",
            settings.s3_bucket,
            settings.s3_region,
            settings.s3_endpoint_url,
            settings.s3_prefix,
            settings.s3_access_key_id,
        )
        if _store_key != key:
            _store = S3AvatarStore(
                settings.s3_bucket,
                settings.s3_prefix,
                client=build_s3_client(settings),
            )
            _store_key = key
        return _store
    raise ValueError(
        f"Unknown AVATAR_STORAGE_BACKEND: {backend!r} (expected 'database' or 's3')"
    )
