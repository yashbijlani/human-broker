"""Audit hardening follow-ups: auth rate limits + refresh binding, past_due caps,
webhook event dedup."""

import hashlib
import hmac
import json
import time
import uuid
from types import SimpleNamespace

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select

from app.api.deps import provision_user_records
from app.core.billing import PLAN_CAPS, caps_for_user
from app.core.config import get_settings
from app.core.database import SessionLocal, engine as db_engine
from app.core.security import create_token
from app.main import app
from app.models.entities import IdempotencyKey, Profile, User

PLUS_LIVE_MONTHLY = "pri_01mb3shv1gkr1tnbt67v0fweaf"


def _client() -> AsyncClient:
    return AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test", timeout=60.0
    )


async def _provision(db, name: str) -> User:
    user = await provision_user_records(
        db,
        f"harden-{uuid.uuid4().hex[:10]}@test.local",
        name,
        password_hash="x",
    )
    from datetime import date, datetime, timezone

    user.email_verified_at = datetime.now(timezone.utc)
    user.date_of_birth = date(1992, 3, 1)
    user.adult_attested_at = datetime.now(timezone.utc)
    await db.flush()
    return user


async def _cleanup(db, user_id) -> None:
    await db.execute(delete(IdempotencyKey).where(IdempotencyKey.user_id == user_id))
    await db.execute(delete(Profile).where(Profile.user_id == user_id))
    user = await db.get(User, user_id)
    if user is not None:
        await db.delete(user)
    await db.commit()


def test_past_due_and_paused_demote_to_free_caps():
    paid = SimpleNamespace(plan="plus", subscription_status="active")
    assert caps_for_user(paid) == PLAN_CAPS["plus"]
    for status in ("past_due", "paused", "canceled", "expired"):
        user = SimpleNamespace(plan="plus", subscription_status=status)
        assert caps_for_user(user) == PLAN_CAPS["free"], status
    # Operator/test users with a plan but no subscription status keep their plan.
    manual = SimpleNamespace(plan="team", subscription_status=None)
    assert caps_for_user(manual) == PLAN_CAPS["team"]


@pytest.mark.asyncio
async def test_session_exchange_rejects_mismatched_refresh_subject(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "supabase_url", "https://example.supabase.co")
    owner = uuid.uuid4()
    other = uuid.uuid4()
    async with _client() as client:
        res = await client.post(
            "/api/auth/session",
            json={
                "access_token": create_token(owner),
                "refresh_token": create_token(other),
            },
        )
    assert res.status_code == 401, res.text
    assert res.json()["error"]["code"] == "token_mismatch"


@pytest.mark.asyncio
async def test_session_and_refresh_are_rate_limited(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "supabase_url", "https://example.supabase.co")
    monkeypatch.setattr(settings, "auth_rate_limit_max", 2)
    monkeypatch.setattr(settings, "auth_global_rate_limit_max", 2)
    body = {"access_token": "x" * 24, "refresh_token": "y" * 24}
    async with _client() as client:
        assert (await client.post("/api/auth/session", json=body)).status_code == 401
        assert (await client.post("/api/auth/session", json=body)).status_code == 401
        limited = await client.post("/api/auth/session", json=body)
    assert limited.status_code == 429, limited.text


def _signed(body: bytes, secret: str) -> dict:
    ts = int(time.time())
    digest = hmac.new(secret.encode(), f"{ts}:".encode() + body, hashlib.sha256).hexdigest()
    return {"paddle-signature": f"ts={ts};h1={digest}", "content-type": "application/json"}


def _event(event_type: str, status: str, event_id: str, user_id) -> bytes:
    return json.dumps(
        {
            "event_id": event_id,
            "event_type": event_type,
            "data": {
                "id": "sub_01htest",
                "status": status,
                "customer_id": "cus_01htest",
                "custom_data": {"user_id": str(user_id)},
                "items": [{"price": {"price_id": PLUS_LIVE_MONTHLY}}],
            },
        }
    ).encode()


@pytest.mark.asyncio
async def test_webhook_replayed_grant_does_not_resurrect_plan(monkeypatch):
    await db_engine.dispose()
    settings = get_settings()
    monkeypatch.setattr(settings, "paddle_webhook_secret", "whsec_harden_test")
    async with SessionLocal() as db:
        user = await _provision(db, "Harden Person")
        user_id = user.id
        await db.commit()
    try:
        async with _client() as client:
            grant = _event("subscription.activated", "active", "evt_grant_1", user_id)
            res = await client.post(
                "/api/billing/webhooks/paddle", content=grant, headers=_signed(grant, "whsec_harden_test")
            )
            assert res.status_code == 200, res.text

            async with SessionLocal() as check:
                row = await check.get(User, user_id)
                assert row.plan == "plus"

            cancel = _event("subscription.canceled", "canceled", "evt_cancel_1", user_id)
            res = await client.post(
                "/api/billing/webhooks/paddle", content=cancel, headers=_signed(cancel, "whsec_harden_test")
            )
            assert res.status_code == 200, res.text

            replay = await client.post(
                "/api/billing/webhooks/paddle", content=grant, headers=_signed(grant, "whsec_harden_test")
            )
            assert replay.status_code == 200, replay.text
            assert replay.json().get("duplicate") is True

        async with SessionLocal() as check:
            row = await check.get(User, user_id)
            assert row.plan == "free"
            assert row.subscription_status == "canceled"
    finally:
        async with SessionLocal() as db:
            await _cleanup(db, user_id)
