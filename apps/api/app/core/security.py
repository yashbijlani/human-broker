import re

from datetime import datetime, timedelta, timezone
from functools import lru_cache
from uuid import UUID

import jwt
from jwt import PyJWKClient
from pwdlib import PasswordHash

from app.core.config import get_settings

passwords = PasswordHash.recommended()

# Marks tokens minted by this service, so a deleted account is not re-provisioned
# from its own (still cryptographically valid) token.
LOCAL_ISSUER = "human-broker-local"

# Only algorithms this service actually issues or Supabase is configured to sign with.
# Anything else (notably `none`) is rejected before a key is even selected.
ASYMMETRIC_ALGORITHMS = frozenset(
    {"RS256", "RS384", "RS512", "PS256", "PS384", "PS512", "ES256", "ES384", "ES512", "EdDSA"}
)


def hash_password(value: str) -> str:
    return passwords.hash(value)


def verify_password(value: str, hashed: str) -> bool:
    if not hashed:
        return False
    return passwords.verify(value, hashed)


def _normalize_secret(secret: str) -> str:
    return secret if len(secret.encode("utf-8")) >= 32 else secret.ljust(32, "0")


def _hs256_secrets() -> list[str]:
    settings = get_settings()
    secrets = [_normalize_secret(settings.jwt_secret), settings.jwt_secret]
    if settings.supabase_jwt_secret and settings.supabase_jwt_secret not in secrets:
        secrets.insert(0, settings.supabase_jwt_secret)
    return secrets


@lru_cache
def _jwks_client(supabase_url: str) -> PyJWKClient:
    """Supabase projects sign with asymmetric (ECC/RSA) keys; verify via JWKS."""
    base = supabase_url.rstrip("/")
    return PyJWKClient(f"{base}/auth/v1/.well-known/jwks.json")


def create_token(user_id: UUID, email: str | None = None) -> str:
    payload = {
        "sub": str(user_id),
        "iss": LOCAL_ISSUER,
        "exp": datetime.now(timezone.utc) + timedelta(hours=72),
    }
    if email:
        payload["email"] = email
    return jwt.encode(payload, _normalize_secret(get_settings().jwt_secret), algorithm="HS256")


def verify_token(token: str) -> dict:
    """Verify a bearer token from local auth (HS256) or Supabase Auth (HS256 legacy or JWKS)."""
    header = jwt.get_unverified_header(token)
    algorithm = str(header.get("alg", "HS256"))

    if algorithm.upper() == "HS256":
        last_error: Exception | None = None
        for secret in _hs256_secrets():
            try:
                decoded = jwt.decode(
                    token,
                    secret,
                    algorithms=["HS256"],
                    options={
                        "verify_aud": False,
                        "require": ["exp", "sub", "iss"],
                    },
                )
                issuer = str(decoded.get("iss") or "")
                allowed = {LOCAL_ISSUER}
                if get_settings().supabase_url:
                    allowed.add(get_settings().supabase_url.rstrip("/") + "/auth/v1")
                # A project issuer without the URL configured is still recognisably Supabase;
                # the signature check is what proves possession either way.
                if issuer not in allowed and not re.fullmatch(
                    r"https://[a-z0-9-]+\.supabase\.co/auth/v1", issuer
                ):
                    raise ValueError("Untrusted token issuer.")
                return decoded
            except Exception as exc:  # try the next candidate secret
                last_error = exc
        raise ValueError("Invalid token") from last_error

    if algorithm not in ASYMMETRIC_ALGORITHMS:
        raise ValueError(f"Unsupported JWT algorithm: {algorithm}")

    settings = get_settings()
    if not settings.supabase_url:
        raise ValueError(
            "Asymmetric JWT received but SUPABASE_URL is not configured for JWKS verification."
        )

    signing_key = _jwks_client(settings.supabase_url).get_signing_key_from_jwt(token)
    issuer = settings.supabase_url.rstrip("/") + "/auth/v1"
    return jwt.decode(
        token,
        signing_key.key,
        algorithms=[algorithm],
        options={"verify_aud": False, "require": ["exp", "sub"]},
        issuer=issuer,
    )


def decode_token(token: str) -> UUID:
    payload = verify_token(token)
    return UUID(str(payload["sub"]))
