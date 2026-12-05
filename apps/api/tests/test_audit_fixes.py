"""Regressions from the pre-launch audit: stream caps, issuer checks, send gates."""

import uuid

import jwt
import pytest

from app.agent.engine import PersonalAgentEngine
from app.core.errors import AppError
from app.core.security import LOCAL_ISSUER, _normalize_secret
from app.core.config import get_settings
from app.core.security import verify_token
from app.models.entities import User
from app.services import realtime
from app.services.account_email import require_verified


def _token(issuer: str) -> str:
    payload = {
        "sub": str(uuid.uuid4()),
        "iss": issuer,
        "exp": 4_102_444_800,
    }
    return jwt.encode(payload, _normalize_secret(get_settings().jwt_secret), algorithm="HS256")


def test_tokens_from_a_foreign_issuer_are_refused():
    assert verify_token(_token(LOCAL_ISSUER))["iss"] == LOCAL_ISSUER
    with pytest.raises(ValueError):
        verify_token(_token("https://evil.example/auth/v1"))


def test_a_user_cannot_open_unlimited_streams():
    user_id = uuid.uuid4()
    queues = [realtime.subscribe(user_id) for _ in range(realtime.MAX_STREAMS_PER_USER)]
    try:
        with pytest.raises(RuntimeError):
            realtime.subscribe(user_id)
    finally:
        for queue in queues:
            realtime.unsubscribe(user_id, queue)


def test_unverified_and_unattested_accounts_cannot_send():
    user = User(
        email="gate@test.local",
        display_name="Gate",
        agent_name="Gate's agent",
        agent_handle=f"gate-{uuid.uuid4().hex[:6]}",
        password_hash="x",
    )
    with pytest.raises(AppError) as error:
        require_verified(user)
    assert error.value.code == "email_not_verified"
    with pytest.raises(AppError):
        PersonalAgentEngine._require_sendable(user)
