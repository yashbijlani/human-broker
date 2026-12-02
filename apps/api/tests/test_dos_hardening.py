"""Availability regressions: request size, token algorithms, limiter keys, rank cost."""

import base64
import json
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select
from starlette.requests import Request

from app.agent.engine import PersonalAgentEngine
from app.ai.gateway import model_slot
from app.api.deps import limiter, provision_user_records
from app.core.config import get_settings
from app.core.database import SessionLocal, connect_args_for_url, engine as db_engine
from app.core.errors import AppError
from app.core.net import client_ip
from app.main import app
from app.models.entities import AgentMessage, IntroductionRequest, User


def _b64(value: dict) -> str:
    raw = json.dumps(value, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


@pytest.fixture(autouse=True)
def _fresh_limiter():
    reset = getattr(limiter, "reset", None)
    if reset:
        reset()
    yield
    if reset:
        reset()


@pytest.mark.asyncio
async def test_oversized_body_is_rejected_before_it_is_read():
    allowed_origin = [
        origin.strip() for origin in get_settings().cors_origins.split(",") if origin.strip()
    ][0]
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test", timeout=60.0) as client:
        payload = b'{"email": "' + b"a" * (300 * 1024) + b'"}'
        response = await client.post(
            "/api/auth/login",
            content=payload,
            headers={
                "content-type": "application/json",
                "origin": allowed_origin,
            },
        )
        assert response.status_code == 413
        assert response.json()["error"]["code"] == "request_too_large"
        # CORS is the outer middleware, so even a rejected body carries its headers.
        assert response.headers["access-control-allow-origin"] == allowed_origin


@pytest.mark.asyncio
async def test_chunked_oversized_body_is_rejected_too():
    async def chunks():
        for _ in range(8):
            yield b"x" * (64 * 1024)

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test", timeout=60.0) as client:
        response = await client.post(
            "/api/auth/login",
            content=chunks(),
            headers={"content-type": "application/json"},
        )
        assert response.status_code == 413


@pytest.mark.asyncio
async def test_alg_none_token_is_rejected():
    subject = uuid.uuid4()
    token = (
        _b64({"alg": "none", "typ": "JWT"})
        + "."
        + _b64(
            {
                "sub": str(subject),
                "iss": "https://example.supabase.co/auth/v1",
                "exp": int((datetime.now(timezone.utc) + timedelta(hours=1)).timestamp()),
            }
        )
        + "."
    )
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test", timeout=60.0) as client:
        response = await client.get(
            "/api/auth/me", headers={"Authorization": f"Bearer {token}"}
        )
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_auth_endpoint_has_a_per_address_ceiling():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test", timeout=60.0) as client:
        statuses = []
        for _ in range(18):
            response = await client.post(
                "/api/auth/login",
                json={"email": "nobody@test.local", "password": "definitely-wrong"},
            )
            statuses.append(response.status_code)
    assert 429 in statuses
    assert statuses.index(429) >= get_settings().auth_rate_limit_max - 1


@pytest.mark.asyncio
async def test_read_endpoints_are_rate_limited():
    settings = get_settings()
    previous = settings.read_rate_limit_max
    settings.read_rate_limit_max = 1
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test", timeout=60.0
        ) as client:
            assert (await client.post("/api/auth/reset-demo")).status_code == 200
            login = await client.post(
                "/api/auth/demo-login", json={"email": "maya@humanbroker.dev"}
            )
            headers = {"Authorization": f"Bearer {login.json()['token']}"}
            first = await client.get("/api/requests/incoming", headers=headers)
            assert first.status_code == 200
            second = await client.get("/api/requests/incoming", headers=headers)
            assert second.status_code == 429
    finally:
        settings.read_rate_limit_max = previous


def _request_with_headers(headers: dict[str, str], peer: str = "10.0.0.7") -> Request:
    scope = {
        "type": "http",
        "method": "GET",
        "path": "/",
        "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()],
        "client": (peer, 1234),
    }
    return Request(scope)


def test_client_ip_uses_the_last_forwarded_hop_and_validates_it():
    settings = get_settings()
    previous = settings.trust_proxy_headers
    settings.trust_proxy_headers = True
    try:
        # The edge appends the real peer, so the right-most entry is the one to trust.
        assert (
            client_ip(_request_with_headers({"x-forwarded-for": "1.2.3.4, 203.0.113.9"}))
            == "203.0.113.9"
        )
        assert client_ip(_request_with_headers({"x-forwarded-for": "not-an-ip"})) == "10.0.0.7"
        assert (
            client_ip(_request_with_headers({"x-forwarded-for": "[2001:db8::5]:443"}))
            == "2001:db8::5"
        )
    finally:
        settings.trust_proxy_headers = previous


@pytest.mark.asyncio
async def test_security_headers_are_always_present():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test", timeout=60.0) as client:
        response = await client.get("/health")
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["referrer-policy"] == "no-referrer"


@pytest.mark.asyncio
async def test_rank_recalculation_orders_the_inbox_in_one_statement():
    await db_engine.dispose()
    email = f"ranks-{uuid.uuid4().hex[:8]}@test.local"
    async with SessionLocal() as db:
        recipient = await provision_user_records(db, email, "Rank Recipient", password_hash="x")
        sender = await provision_user_records(
            db,
            f"ranks-sender-{uuid.uuid4().hex[:6]}@test.local",
            "Rank Sender",
            password_hash="x",
        )
        await db.flush()

        # (matches_active_filter, compatibility_score, status)
        rows = [
            (True, 90, "accepted"),
            (True, 70, "declined"),
            (True, 50, "accepted"),
            (False, 99, "declined"),
            (True, 95, "pending"),
        ]
        for index, (matches, score, status) in enumerate(rows):
            db.add(
                IntroductionRequest(
                    sender_id=sender.id,
                    recipient_id=recipient.id,
                    sender_name="Sender",
                    sender_agent_handle="sender-agent",
                    recipient_name="Recipient",
                    recipient_agent_handle="recipient-agent",
                    search_intent=f"intent-{index}",
                    search_criteria={},
                    sender_profile_md="# Sender\n",
                    sender_reason="reason",
                    sender_match_score=80,
                    compatibility_score=score,
                    compatibility_explanation="x",
                    compatibility_breakdown={},
                    matches_active_filter=matches,
                    compatibility_status="evaluated",
                    status=status,
                )
            )
        await db.commit()

        engine = PersonalAgentEngine(db=db)
        await engine.recalculate_recipient_ranks(recipient.id)
        await db.commit()

        ordered = (
            await db.scalars(
                select(IntroductionRequest)
                .where(IntroductionRequest.recipient_id == recipient.id)
                .order_by(IntroductionRequest.agent_rank.asc())
            )
        ).all()
        assert [r.agent_rank for r in ordered] == [1, 2, 3, 4, 5]
        # Filter matches first, then score; the excluded row sorts last even at 99.
        assert [r.compatibility_score for r in ordered] == [95, 90, 70, 50, 99]

        recipient_id, sender_id = recipient.id, sender.id
        await db.execute(
            delete(AgentMessage).where(AgentMessage.user_id.in_([recipient_id, sender_id]))
        )
        await db.execute(
            delete(IntroductionRequest).where(IntroductionRequest.recipient_id == recipient_id)
        )
        await db.delete(await db.get(User, recipient_id))
        await db.delete(await db.get(User, sender_id))
        await db.commit()


def test_idle_transaction_timeout_outlives_a_slow_provider_call():
    """A 60s model call runs inside a transaction; it must not be killed for being idle."""
    settings = get_settings()
    server_settings = connect_args_for_url("postgresql+asyncpg://u:p@host:5432/db")[
        "server_settings"
    ]
    assert int(server_settings["idle_in_transaction_session_timeout"]) > 60_000
    assert settings.db_idle_transaction_timeout_ms > 60_000


@pytest.mark.asyncio
async def test_model_slot_fails_fast_instead_of_queueing_without_a_bound():
    settings = get_settings()
    previous_user = settings.llm_max_concurrency_per_user
    previous_timeout = settings.llm_queue_timeout_s
    settings.llm_max_concurrency_per_user = 1
    settings.llm_queue_timeout_s = 0.01
    try:
        # A fresh user id gets a fresh per-user semaphore, independent of other tests.
        user_id = uuid.uuid4()
        async with model_slot(user_id):
            with pytest.raises(AppError) as caught:
                async with model_slot(user_id):
                    pass
        assert caught.value.status == 503
        assert caught.value.code == "ai_busy"
        # The slot is released even after the refusal.
        async with model_slot(user_id):
            pass
    finally:
        settings.llm_max_concurrency_per_user = previous_user
        settings.llm_queue_timeout_s = previous_timeout
