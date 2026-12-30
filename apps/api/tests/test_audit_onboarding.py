"""Onboarding goals checklist: persisted once per account, re-openable, dating consent untouched."""

import uuid
from datetime import date, datetime, timezone

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete

from app.agent.engine import PersonalAgentEngine
from app.api.deps import provision_user_records
from app.core.database import SessionLocal, engine as db_engine
from app.core.security import create_token
from app.main import app
from app.models.entities import (
    AgentMessage,
    IntroductionRequest,
    PendingOutreach,
    Profile,
    ProfileImpression,
    SearchEvent,
    User,
)


async def _provision(db, name: str) -> User:
    user = await provision_user_records(
        db, f"onboard-{uuid.uuid4().hex[:10]}@test.local", name, password_hash="x"
    )
    user.email_verified_at = datetime.now(timezone.utc)
    user.date_of_birth = date(1992, 3, 1)
    user.adult_attested_at = datetime.now(timezone.utc)
    await db.flush()
    return user


async def _cleanup(db, user_ids: list[uuid.UUID]) -> None:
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


def _headers(user: User) -> dict:
    return {"Authorization": f"Bearer {create_token(user.id, email=user.email)}"}


@pytest.mark.asyncio
async def test_onboarding_goals_roundtrip_and_completed_once():
    await db_engine.dispose()
    async with SessionLocal() as db:
        user = await _provision(db, "New Joiner")
        ids = [user.id]
        try:
            await db.commit()
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                r = await client.get("/api/auth/me", headers=_headers(user))
                assert r.status_code == 200, r.text
                assert r.json()["user"]["onboarding_completed_at"] is None
                assert r.json()["user"]["onboarding_goals"] == []

                r = await client.patch(
                    "/api/account/onboarding-goals",
                    json={"goals": ["job", "dating", "bogus-goal"]},
                    headers=_headers(user),
                )
                assert r.status_code == 400, r.text

                r = await client.patch(
                    "/api/account/onboarding-goals",
                    json={"goals": ["job", "dating"]},
                    headers=_headers(user),
                )
                assert r.status_code == 200, r.text
                body = r.json()
                assert body["onboarding_goals"] == ["job", "dating"]
                assert body["onboarding_completed_at"] is not None
                # Picking Dating flips the consent gate on (user decision).
                assert body["dating_open"] is True
                first_completed = body["onboarding_completed_at"]

                # Updating later keeps the original completion timestamp.
                r = await client.patch(
                    "/api/account/onboarding-goals",
                    json={"goals": ["people"]},
                    headers=_headers(user),
                )
                assert r.status_code == 200
                assert r.json()["onboarding_goals"] == ["people"]
                assert r.json()["onboarding_completed_at"] == first_completed
                # Unpicking Dating flips the gate back off.
                assert r.json()["dating_open"] is False

                r = await client.get("/api/auth/me", headers=_headers(user))
                assert r.json()["user"]["onboarding_goals"] == ["people"]
                assert r.json()["user"]["dating_open"] is False

                r = await client.patch(
                    "/api/account/onboarding-goals", json={"goals": []}
                )
                assert r.status_code == 401
        finally:
            await db.rollback()
        await _cleanup(db, ids)


@pytest.mark.asyncio
async def test_chat_change_goals_phrase_reopens_checklist():
    await db_engine.dispose()
    async with SessionLocal() as db:
        user = await _provision(db, "Reopener")
        ids = [user.id]
        try:
            engine = PersonalAgentEngine(db=db)
            out = await engine.process_chat_message(
                user=user, content="change what I'm looking for"
            )
            meta = out["assistant_message"]["metadata"]
            assert meta.get("show_goals_checklist") is True
            assert "looking for" in out["assistant_message"]["content"].lower()
        finally:
            await db.rollback()
        await _cleanup(db, ids)


@pytest.mark.asyncio
async def test_signup_with_numeric_age_derives_dob_and_rejects_underage():
    await db_engine.dispose()
    suffix = uuid.uuid4().hex[:8]
    async with SessionLocal() as db:
        created_id = None
        try:
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                r = await client.post(
                    "/api/auth/signup",
                    json={
                        "email": f"age-signup-{suffix}@example.com",
                        "password": "a-long-enough-password",
                        "display_name": "Age Tester",
                        "age": 34,
                        "accept_terms": True,
                    },
                )
                assert r.status_code == 200, r.text
                assert r.json() == {"status": "verification_sent"}
                login = await client.post(
                    "/api/auth/login",
                    json={
                        "email": f"age-signup-{suffix}@example.com",
                        "password": "a-long-enough-password",
                    },
                )
                assert login.status_code == 200, login.text
                created_id = uuid.UUID(login.json()["user"]["id"])
                assert login.json()["user"]["onboarding_completed_at"] is None

                r2 = await client.post(
                    "/api/auth/signup",
                    json={
                        "email": f"age-minor-{suffix}@example.com",
                        "password": "a-long-enough-password",
                        "display_name": "Too Young",
                        "age": 17,
                        "accept_terms": True,
                    },
                )
                assert r2.status_code == 400, r2.text
            await db.commit()

            from app.agent.intents import age_on

            user = await db.get(User, created_id)
            assert user is not None
            assert age_on(user.date_of_birth) == 34
        finally:
            await db.rollback()
        if created_id is not None:
            await _cleanup(db, [created_id])
