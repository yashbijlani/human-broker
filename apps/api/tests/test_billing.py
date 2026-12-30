"""Billing slice: per-plan caps, monthly token budget, recipient exemption, Paddle webhooks."""

import hashlib
import hmac
import json
import time
import uuid
from datetime import date, datetime, timezone

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select

from app.api.deps import provision_user_records
from app.core.abuse import (
    enforce_discovery_quota,
    enforce_llm_budget,
    enforce_outreach_daily_cap,
)
from app.core.config import get_settings
from app.core.database import SessionLocal, engine as db_engine
from app.core.errors import AppError
from app.core.security import create_token
from app.main import app
from app.models.entities import (
    AIInvocation,
    AgentMessage,
    IntroductionRequest,
    PendingOutreach,
    Profile,
    ProfileImpression,
    SearchEvent,
    User,
)

PLUS_MONTHLY = "pri_01mb3shv1gkr1tnbt67v0fweaf"
STARTER_MONTHLY = "pri_01mb3shtcvvst4h4t38600sw7y"
# Legacy sandbox IDs: still recognized by plan_for_price during transition.
SANDBOX_PLUS_MONTHLY = "pri_01m9zxpefsgz0pr8g29jh9hxk9"


async def _provision(db, name: str, plan: str = "free") -> User:
    user = await provision_user_records(
        db, f"billing-{uuid.uuid4().hex[:10]}@test.local", name, password_hash="x"
    )
    user.email_verified_at = datetime.now(timezone.utc)
    user.date_of_birth = date(1992, 3, 1)
    user.adult_attested_at = datetime.now(timezone.utc)
    user.plan = plan
    await db.flush()
    return user


async def _cleanup(db, user_ids: list[uuid.UUID]) -> None:
    await db.execute(delete(AIInvocation).where(AIInvocation.user_id.in_(user_ids)))
    await db.execute(delete(ProfileImpression).where(
        ProfileImpression.profile_user_id.in_(user_ids)
        | ProfileImpression.viewer_id.in_(user_ids)
    ))
    await db.execute(delete(SearchEvent).where(SearchEvent.user_id.in_(user_ids)))
    await db.execute(delete(AgentMessage).where(AgentMessage.user_id.in_(user_ids)))
    await db.execute(delete(PendingOutreach).where(PendingOutreach.user_id.in_(user_ids)))
    await db.execute(delete(IntroductionRequest).where(
        IntroductionRequest.sender_id.in_(user_ids)
        | IntroductionRequest.recipient_id.in_(user_ids)
    ))
    await db.execute(delete(Profile).where(Profile.user_id.in_(user_ids)))
    for uid in user_ids:
        user = await db.get(User, uid)
        if user:
            await db.delete(user)
    await db.commit()


def _headers(user: User) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_token(user.id, email=user.email)}"}


async def _seed_searches(db, user: User, count: int) -> None:
    for _ in range(count):
        db.add(SearchEvent(user_id=user.id, query_hash="0" * 64, result_count=0))
    await db.flush()


@pytest.mark.asyncio
async def test_per_plan_discovery_quota():
    await db_engine.dispose()
    async with SessionLocal() as db:
        starter = await _provision(db, "Starter User", plan="starter")
        plus = await _provision(db, "Plus User", plan="plus")
        ids = [starter.id, plus.id]
        try:
            await _seed_searches(db, starter, 40)
            await _seed_searches(db, plus, 40)
            with pytest.raises(AppError) as exc:
                await enforce_discovery_quota(db, starter)
            assert exc.value.status == 429
            assert exc.value.code == "discovery_quota_exceeded"
            await enforce_discovery_quota(db, plus)  # 60/day cap: 40 passes
        finally:
            await db.rollback()
        await _cleanup(db, ids)


@pytest.mark.asyncio
async def test_per_plan_outreach_cap():
    await db_engine.dispose()
    async with SessionLocal() as db:
        starter = await _provision(db, "Starter Sender", plan="starter")
        recip = await _provision(db, "Recipient")
        ids = [starter.id, recip.id]
        try:
            for _ in range(20):
                db.add(IntroductionRequest(
                    sender_id=starter.id, recipient_id=recip.id,
                    sender_name=starter.display_name, sender_agent_handle=starter.agent_handle,
                    recipient_name=recip.display_name, recipient_agent_handle=recip.agent_handle,
                    search_intent="seed", search_criteria={}, sender_profile_md="x",
                    sender_profile_summary={}, recipient_profile_summary={},
                    sender_reason="x", sender_match_score=1, compatibility_score=1,
                    compatibility_explanation="x", compatibility_breakdown={},
                    compatibility_status="evaluated", agent_rank=1,
                    matches_active_filter=True, status="declined",
                ))
            await db.flush()
            with pytest.raises(AppError) as exc:
                await enforce_outreach_daily_cap(db, starter)
            assert exc.value.code == "outreach_daily_limit"
        finally:
            await db.rollback()
        await _cleanup(db, ids)


@pytest.mark.asyncio
async def test_monthly_token_budget_and_recipient_exemption():
    await db_engine.dispose()
    async with SessionLocal() as db:
        user = await _provision(db, "Free Heavy", plan="free")
        ids = [user.id]
        try:
            db.add(AIInvocation(
                user_id=user.id, provider="test", model="m",
                operation="classify_intent", latency_ms=1,
                input_tokens=3_000_000, output_tokens=0, success=True,
            ))
            await db.flush()
            with pytest.raises(AppError) as exc:
                await enforce_llm_budget(db, user)
            assert exc.value.code == "llm_budget_exhausted"
            # Recipient-side evals never consume the recipient's budget (P1 decision).
            await enforce_llm_budget(db, user, exempt_recipient=True)
        finally:
            await db.rollback()
        await _cleanup(db, ids)


def _sign(secret: str, body: bytes) -> str:
    ts = str(int(time.time()))
    sig = hmac.new(secret.encode(), f"{ts}:".encode() + body, hashlib.sha256).hexdigest()
    return f"ts={ts};h1={sig}"


@pytest.mark.asyncio
async def test_paddle_webhook_syncs_plan(monkeypatch):
    await db_engine.dispose()
    secret = "whsec_test_secret"
    monkeypatch.setattr(get_settings(), "paddle_webhook_secret", secret)
    async with SessionLocal() as db:
        user = await _provision(db, "Webhook User")
        ids = [user.id]
        try:
            await db.commit()
            payload = {
                "event_type": "subscription.activated",
                "data": {
                    "id": "sub_01htest",
                    "status": "active",
                    "customer_id": "cus_01htest",
                    "custom_data": {"user_id": str(user.id)},
                    "items": [{"price": {"price_id": PLUS_MONTHLY}}],
                },
            }
            body = json.dumps(payload).encode()
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                r = await client.post(
                    "/api/billing/webhooks/paddle", content=body,
                    headers={"Paddle-Signature": "ts=1;h1=deadbeef"},
                )
                assert r.status_code == 401

                r = await client.post(
                    "/api/billing/webhooks/paddle", content=body,
                    headers={"Paddle-Signature": _sign(secret, body)},
                )
                assert r.status_code == 200, r.text

                # Cancelled event reverts to free.
                payload2 = json.loads(body)
                payload2["event_type"] = "subscription.canceled"
                payload2["data"]["status"] = "canceled"
                body2 = json.dumps(payload2).encode()
                r = await client.post(
                    "/api/billing/webhooks/paddle", content=body2,
                    headers={"Paddle-Signature": _sign(secret, body2)},
                )
                assert r.status_code == 200, r.text

            await db.rollback()
            async with SessionLocal() as check_db:
                fresh = await check_db.get(User, user.id)
                assert fresh.plan == "free"
                assert fresh.paddle_customer_id == "cus_01htest"
                assert fresh.subscription_status == "canceled"
        finally:
            await db.rollback()
        await _cleanup(db, ids)


@pytest.mark.asyncio
async def test_billing_config_and_me_include_plan():
    await db_engine.dispose()
    async with SessionLocal() as db:
        user = await _provision(db, "Config User")
        ids = [user.id]
        try:
            await db.commit()
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                r = await client.get("/api/billing/config", headers=_headers(user))
                assert r.status_code == 200, r.text
                cfg = r.json()
                assert cfg["prices"]["starter"]["monthly"] == STARTER_MONTHLY
                assert cfg["current_plan"] == "free"

                # Sandbox legacy IDs still resolve during the transition.
                from app.core.billing import plan_for_price

                assert plan_for_price(SANDBOX_PLUS_MONTHLY) == "plus"
                assert plan_for_price(PLUS_MONTHLY) == "plus"

                r = await client.get("/api/auth/me", headers=_headers(user))
                assert r.json()["user"]["plan"] == "free"
        finally:
            await db.rollback()
        await _cleanup(db, ids)
