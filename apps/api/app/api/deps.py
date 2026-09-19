from typing import Annotated
from uuid import UUID
from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.config import get_settings
from app.core.database import get_db
from app.core.errors import AppError
from app.core.security import decode_token
from app.models.entities import User

bearer = HTTPBearer(auto_error=False)
async def current_user_id(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    db: Annotated[AsyncSession, Depends(get_db)],
) -> UUID:
    if credentials:
        try:
            return decode_token(credentials.credentials)
        except Exception as exc:
            raise AppError(401, "invalid_session", "Session is invalid or expired.") from exc

    settings = get_settings()
    if settings.debug and settings.dev_auth_bypass:
        user_id = await db.scalar(select(User.id).where(User.email == settings.dev_user_email.lower()))
        if user_id:
            return user_id
        raise AppError(
            503,
            "development_user_missing",
            f"Development user {settings.dev_user_email} is missing. Run npm run seed.",
        )

    raise AppError(401, "authentication_required", "Sign in to continue.")

DB = Annotated[AsyncSession, Depends(get_db)]
CurrentUser = Annotated[UUID, Depends(current_user_id)]
