from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from fastapi import APIRouter
from app.api.deps import DB
from app.core.errors import AppError
from app.core.security import create_token, hash_password, verify_password
from app.models.entities import InteractionPolicy, PersonModel, Profile, User

router = APIRouter(prefix="/auth", tags=["auth"])
class Credentials(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=8, max_length=128)
    display_name: str | None = Field(default=None, max_length=100)

    @field_validator("email")
    @classmethod
    def valid_email(cls, value: str) -> str:
        normalized=value.strip().lower()
        local,separator,domain=normalized.rpartition("@")
        if not separator or not local or "." not in domain or any(char.isspace() for char in normalized):
            raise ValueError("Enter a valid email address")
        return normalized
class Token(BaseModel): access_token: str; token_type: str = "bearer"

@router.post("/signup", response_model=Token, status_code=201)
async def signup(body: Credentials, db: DB):
    if await db.scalar(select(User).where(User.email == body.email.lower())): raise AppError(409, "email_exists", "An account already exists.")
    user = User(email=body.email.lower(), password_hash=hash_password(body.password))
    db.add(user); await db.flush()
    db.add_all([Profile(user_id=user.id, display_name=body.display_name or body.email.split("@")[0]), PersonModel(user_id=user.id), InteractionPolicy(user_id=user.id)])
    await db.commit(); return Token(access_token=create_token(user.id))

@router.post("/login", response_model=Token)
async def login(body: Credentials, db: DB):
    user = await db.scalar(select(User).where(User.email == body.email.lower()))
    if not user or not verify_password(body.password, user.password_hash): raise AppError(401, "invalid_credentials", "Email or password is incorrect.")
    return Token(access_token=create_token(user.id))
