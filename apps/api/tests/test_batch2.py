from datetime import datetime, timezone
from types import SimpleNamespace
import uuid

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

import app.core.abuse as abuse
from app.core.abuse import (
    blocked_recipient_ids,
    enforce_llm_budget,
    recipient_contact_block,
)
from app.core.database import SessionLocal, engine
from app.core.errors import AppError
from app.api.deps import limiter
from app.main import app
from app.models.entities import AIInvocation, IntroductionRequest, User
from app.services.notifications import render_incoming_notification, send_email


@pytest.fixture(autouse=True)
def reset_limiter():
    if hasattr(limiter, "reset"):
        limiter.reset()
    yield
    if hasattr(limiter, "reset"):
        limiter.reset()


def _limits(**overrides):
    base = dict(
        llm_daily_call_budget=300,
        outreach_daily_cap=10,
        pending_per_recipient_cap=1,
        declined_cooldown_days=14,
    )
    base.update(overrides)
    return SimpleNamespace(**base)


async def _demo_login(client: AsyncClient, email: str) -> dict:
    response = await client.post("/api/auth/demo-login", json={"email": email})
    assert response.status_code == 200
    return response.json()


@pytest.mark.asyncio
async def test_chat_idempotency_replays_the_same_turn():
    await engine.dispose()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test", timeout=120.0) as client:
        assert (await client.post("/api/auth/reset-demo")).status_code == 200
        maya = await _demo_login(client, "maya@nameone.dev")
        auth = {"Authorization": f"Bearer {maya['token']}"}
        headers = {**auth, "Idempotency-Key": f"test-{uuid.uuid4()}"}
        payload = {"content": "What do you know about me?"}

        first = await client.post("/api/agent/chat", headers=headers, json=payload)
        second = await client.post("/api/agent/chat", headers=headers, json=payload)
        assert first.status_code == 200 and second.status_code == 200
        assert first.json()["assistant_message"]["id"] == second.json()["assistant_message"]["id"]

        state = await client.get("/api/agent/chat", headers=auth)
        matching = [m for m in state.json()["messages"] if m["content"] == payload["content"]]
        assert len(matching) == 1, "idempotent replay must not persist a second user turn"

        # A different key is a different request.
        other = await client.post(
            "/api/agent/chat",
            headers={**auth, "Idempotency-Key": f"test-{uuid.uuid4()}"},
            json=payload,
        )
        assert other.status_code == 200
        assert other.json()["assistant_message"]["id"] != first.json()["assistant_message"]["id"]


@pytest.mark.asyncio
async def test_account_export_and_deletion():
    await engine.dispose()
    suffix = uuid.uuid4().hex[:6]
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test", timeout=60.0) as client:
        signup = await client.post(
            "/api/auth/signup",
            json={
                "email": f"export.{suffix}@example.com",
                "password": "a-long-enough-password",
                "display_name": "Export Tester",
                "date_of_birth": "1990-01-01",
                "accept_terms": True,
            },
        )
        assert signup.status_code == 200
        login = await client.post(
            "/api/auth/login",
            json={
                "email": f"export.{suffix}@example.com",
                "password": "a-long-enough-password",
            },
        )
        assert login.status_code == 200, login.text
        headers = {"Authorization": f"Bearer {login.json()['token']}"}

        export = await client.get("/api/account/export", headers=headers)
        assert export.status_code == 200
        body = export.json()
        assert body["account"]["email"] == f"export.{suffix}@example.com"
        assert "profile_markdown" in body["profile"]
        assert isinstance(body["messages"], list)
        assert "usage_last_30_days" in body

        wrong = await client.delete("/api/account?confirm=nope", headers=headers)
        assert wrong.status_code == 400

        no_password = await client.request(
            "DELETE", "/api/account?confirm=DELETE", headers=headers
        )
        assert no_password.status_code == 403
        deleted = await client.request(
            "DELETE",
            "/api/account?confirm=DELETE",
            headers=headers,
            json={"password": "a-long-enough-password"},
        )
        assert deleted.status_code == 200
        assert deleted.json()["deleted"] is True

        after = await client.get("/api/auth/me", headers=headers)
        assert after.status_code == 401


@pytest.mark.asyncio
async def test_account_preferences_toggle_notifications():
    await engine.dispose()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test", timeout=60.0) as client:
        assert (await client.post("/api/auth/reset-demo")).status_code == 200
        maya = await _demo_login(client, "maya@nameone.dev")
        headers = {"Authorization": f"Bearer {maya['token']}"}

        off = await client.patch("/api/account", headers=headers, json={"notifications_enabled": False})
        assert off.status_code == 200 and off.json()["notifications_enabled"] is False
        me = await client.get("/api/auth/me", headers=headers)
        assert me.json()["user"]["notifications_enabled"] is False

        on = await client.patch("/api/account", headers=headers, json={"notifications_enabled": True})
        assert on.json()["notifications_enabled"] is True


@pytest.mark.asyncio
async def test_notification_rendering_and_disabled_delivery():
    subject, body = render_incoming_notification(
        recipient_name="Julian Vance",
        sender_name="Maya Lin",
        sender_handle="maya-agent",
        score=91,
        explanation="You both care about calm AI interfaces.",
    )
    assert "Maya Lin" in subject and "91%" in subject
    assert "maya-agent" in body and "calm AI interfaces" in body

    # Provisional evaluations (dispatch-time placeholders) must never be quoted in email:
    # the real score lands later via background enrichment.
    subject, body = render_incoming_notification(
        recipient_name="Julian Vance",
        sender_name="Maya Lin",
        sender_handle="maya-agent",
        score=None,
        explanation=None,
    )
    assert "%" not in subject and "%" not in body
    assert "evaluated it at" not in body
    assert "sizing it up" in body

    # Notifications are off in the test environment: delivery is a safe no-op.
    assert await send_email("nobody@example.com", "subject", "body") is False


@pytest.mark.asyncio
async def test_database_backed_budget_and_recipient_limits(monkeypatch):
    await engine.dispose()
    async with SessionLocal() as db:
        maya = await db.scalar(select(User).where(User.email == "maya@nameone.dev"))
        julian = await db.scalar(select(User).where(User.email == "julian@nameone.dev"))
        assert maya and julian

        db.add(
            AIInvocation(
                user_id=maya.id,
                provider="test",
                model="test",
                operation="test",
                latency_ms=1,
                success=True,
            )
        )
        db.add(
            IntroductionRequest(
                sender_id=maya.id,
                recipient_id=julian.id,
                sender_name="Maya Lin",
                sender_agent_handle="maya-agent",
                recipient_name="Julian Vance",
                recipient_agent_handle="julian-agent",
                search_intent="test",
                search_criteria={},
                sender_profile_md="# Maya",
                sender_reason="test",
                compatibility_score=70,
                compatibility_explanation="test",
                status="declined",
                responded_at=datetime.now(timezone.utc),
            )
        )
        await db.flush()

        monkeypatch.setattr(abuse, "get_settings", lambda: _limits(llm_daily_call_budget=1))
        with pytest.raises(AppError) as exc:
            await enforce_llm_budget(db, maya)
        assert exc.value.status == 429

        monkeypatch.setattr(abuse, "get_settings", lambda: _limits(declined_cooldown_days=14))
        assert julian.id in await blocked_recipient_ids(db, maya)

        # No pending request yet, so contacting is allowed.
        assert await recipient_contact_block(db, maya, julian.id) is None

        db.add(
            IntroductionRequest(
                sender_id=maya.id,
                recipient_id=julian.id,
                sender_name="Maya Lin",
                sender_agent_handle="maya-agent",
                recipient_name="Julian Vance",
                recipient_agent_handle="julian-agent",
                search_intent="test 2",
                search_criteria={},
                sender_profile_md="# Maya",
                sender_reason="test 2",
                compatibility_score=70,
                compatibility_explanation="test 2",
                status="pending",
            )
        )
        await db.flush()
        reason = await recipient_contact_block(db, maya, julian.id)
        assert reason and "already pending" in reason

        monkeypatch.setattr(abuse, "get_settings", lambda: _limits(declined_cooldown_days=0))
        assert await blocked_recipient_ids(db, maya) == set()

        await db.rollback()
