from datetime import datetime, timedelta, timezone
from uuid import UUID
import jwt
from pwdlib import PasswordHash
from app.core.config import get_settings

passwords = PasswordHash.recommended()
def hash_password(value: str) -> str: return passwords.hash(value)
def verify_password(value: str, hashed: str) -> bool: return passwords.verify(value, hashed)
def create_token(user_id: UUID) -> str:
    return jwt.encode({"sub": str(user_id), "exp": datetime.now(timezone.utc) + timedelta(hours=24)}, get_settings().jwt_secret, algorithm="HS256")
def decode_token(token: str) -> UUID:
    return UUID(jwt.decode(token, get_settings().jwt_secret, algorithms=["HS256"])["sub"])
