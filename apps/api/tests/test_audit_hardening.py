"""Regressions for the audit-hardening batch (see migrations 0017/0018)."""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.agent.engine import PersonalAgentEngine
from app.agent.profile_view import build_profile_summary
from app.api.deps import provision_user_records
from app.core.config import Settings, get_settings
from app.core.database import SessionLocal, engine as db_engine
from app.core.errors import AppError
from app.main import app
from app.models.entities import PendingOutreach, User
from app.services.account_email import consume_token, issue_token


def _client() -> AsyncClient:
    return AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test", timeout=60.0
    )


async def _signup(client: AsyncClient, prefix: str) -> tuple[str, uuid.UUID, str]:
    email = f"{prefix}-{uuid.uuid4().hex[:8]}@example.com"
    res = await client.post(
        "/api/auth/signup",
        json={
            "email": email,
            "password": "correct-horse-9",
            "display_name": "Audit Person",
            "date_of_birth": "1990-01-01",
            "accept_terms": True,
        },
    )
    assert res.status_code == 200, res.text
    assert res.json() == {"status": "verification_sent"}
    login = await client.post(
        "/api/auth/login",
        json={"email": email, "password": "correct-horse-9"},
    )
    assert login.status_code == 200, login.text
    body = login.json()
    return email, uuid.UUID(body["user"]["id"]), body["token"]


@pytest.mark.asyncio
async def test_password_reset_revokes_prior_tokens():
    async with _client() as client:
        _, user_id, old_token = await _signup(client, "audit-reset")
        me = await client.get(
            "/api/auth/me", headers={"Authorization": f"Bearer {old_token}"}
        )
        assert me.status_code == 200

        async with SessionLocal() as db:
            raw = await issue_token(db, user_id, "reset_password", 30)
            await db.commit()

        reset = await client.post(
            "/api/auth/password/reset",
            json={"token": raw, "password": "brand-new-horse-9"},
        )
        assert reset.status_code == 200, reset.text

        # Pre-reset token version is dead; a fresh login mints the new version.
        stale = await client.get(
            "/api/auth/me", headers={"Authorization": f"Bearer {old_token}"}
        )
        assert stale.status_code == 401
        assert stale.json()["error"]["code"] == "token_revoked"


@pytest.mark.asyncio
async def test_issuing_a_token_invalidates_prior_siblings():
    async with _client() as client:
        _, user_id, _ = await _signup(client, "audit-tokens")
    async with SessionLocal() as db:
        first = await issue_token(db, user_id, "reset_password", 30)
        await db.commit()
        second = await issue_token(db, user_id, "reset_password", 30)
        await db.commit()
        with pytest.raises(AppError):
            await consume_token(db, first, "reset_password")
        await db.rollback()
        token = await consume_token(db, second, "reset_password")
        assert token.user_id == user_id
        # And the spent token cannot be spent twice (atomic claim).
        with pytest.raises(AppError):
            await consume_token(db, second, "reset_password")
        await db.rollback()


@pytest.mark.asyncio
async def test_cookie_session_exchange_and_refresh_without_cookie():
    settings = get_settings()
    previous = settings.supabase_url
    settings.supabase_url = "https://example.supabase.co"
    try:
        async with _client() as client:
            _, user_id, access = await _signup(client, "audit-cookie")
            from app.core.security import create_token

            exchanged = await client.post(
                "/api/auth/session",
                json={
                    "access_token": access,
                    # JWT-shaped refresh bound to the same subject (opaque Supabase
                    # refresh tokens take the upstream-validation path instead).
                    "refresh_token": create_token(user_id),
                },
            )
            assert exchanged.status_code == 200, exchanged.text
            cookie = exchanged.headers.get("set-cookie", "")
            assert "nb_refresh" in cookie and "HttpOnly" in cookie

        async with _client() as fresh:
            no_cookie = await fresh.post("/api/auth/refresh")
            assert no_cookie.status_code == 401
    finally:
        settings.supabase_url = previous


def test_profile_boilerplate_is_blanked():
    md = (
        "# Audit Person\n\n"
        "## Summary\n"
        "Audit Person is building their personal knowledge profile through "
        "conversations with their agent.\n"
    )
    summary = build_profile_summary(md, None, "Audit Person", headline="Audit Person on NameOne")
    assert summary["headline"] == ""
    assert summary["summary"] == ""


def test_production_validator_rejects_fallback_and_missing_redis():
    base = dict(
        demo_mode=False,
        debug=False,
        jwt_secret="x" * 40,
        llm_provider="openai_compatible",
        llm_api_key="sk-test",
        redis_url="redis://127.0.0.1:6379/0",
        llm_fallback_to_mock=False,
        database_url="postgresql+asyncpg://u:p@db.internal:5432/nameone",
    )
    Settings(**base)  # sane production config boots
    with pytest.raises(ValueError):
        Settings(**{**base, "llm_fallback_to_mock": True})
    with pytest.raises(ValueError):
        Settings(**{**base, "redis_url": ""})
    with pytest.raises(ValueError):
        Settings(**{**base, "jwt_secret": "short"})


@pytest.mark.asyncio
async def test_only_latest_draft_dispatches_others_superseded():
    await db_engine.dispose()
    tag = uuid.uuid4().hex[:6]
    async with SessionLocal() as db:
        sender = await provision_user_records(
            db, f"audit-sender-{tag}@example.com", "Audit Sender", password_hash="x"
        )
        old_recipient = await provision_user_records(
            db, f"audit-old-{tag}@example.com", "Old Person", password_hash="x"
        )
        new_recipient = await provision_user_records(
            db, f"audit-new-{tag}@example.com", "New Person", password_hash="x"
        )
        now = datetime.now(timezone.utc)
        sender.email_verified_at = now
        sender.adult_attested_at = now
        await db.flush()

        def draft(recipient: User, minutes_ago: int) -> PendingOutreach:
            return PendingOutreach(
                user_id=sender.id,
                search_intent="find auditors",
                search_criteria={},
                selected_candidates=[
                    {
                        "recipient_user_id": str(recipient.id),
                        "sender_reason": "Shared interest.",
                        "match_score": 80,
                    }
                ],
                status="awaiting_approval",
                created_at=now - timedelta(minutes=minutes_ago),
            )

        db.add_all([draft(old_recipient, 10), draft(new_recipient, 1)])
        await db.commit()

        engine = PersonalAgentEngine(db=db)
        await engine.approve_profile_and_dispatch_pending(sender)
        await db.commit()

        rows = (
            await db.scalars(
                select(PendingOutreach)
                .where(PendingOutreach.user_id == sender.id)
                .order_by(PendingOutreach.created_at.asc())
            )
        ).all()
        assert [r.status for r in rows] == ["superseded", "dispatched"]

        from app.models.entities import IntroductionRequest

        sent_to = (
            await db.scalars(
                select(IntroductionRequest.recipient_id).where(
                    IntroductionRequest.sender_id == sender.id
                )
            )
        ).all()
        assert [str(r) for r in sent_to] == [str(new_recipient.id)]

        for uid in (sender.id, old_recipient.id, new_recipient.id):
            await db.delete(await db.get(User, uid))
        await db.commit()


@pytest.mark.asyncio
async def test_pending_sender_injection_is_capped_newest_first():
    """Search injects pending senders into the pool; at scale that list must stay bounded."""
    from app.agent.engine import INCOMING_INJECT_LIMIT
    from app.models.entities import IntroductionRequest

    await db_engine.dispose()
    base = datetime(2026, 1, 1, tzinfo=timezone.utc)
    async with SessionLocal() as db:
        recipient = await provision_user_records(
            db, f"cap-rec-{uuid.uuid4().hex[:8]}@test.local", "Cap Recipient", password_hash="x"
        )
        sender_ids = []
        for i in range(INCOMING_INJECT_LIMIT + 5):
            sender = await provision_user_records(
                db,
                f"cap-snd-{uuid.uuid4().hex[:6]}@test.local",
                f"Cap Sender {i}",
                password_hash="x",
            )
            sender_ids.append(sender.id)
            db.add(
                IntroductionRequest(
                    sender_id=sender.id,
                    recipient_id=recipient.id,
                    sender_name=f"Cap Sender {i}",
                    sender_agent_handle="sender-agent",
                    recipient_name="Cap Recipient",
                    recipient_agent_handle="recipient-agent",
                    search_intent="intent",
                    search_criteria={},
                    sender_profile_md="# Sender\n",
                    sender_reason="reason",
                    sender_match_score=80,
                    compatibility_score=70,
                    compatibility_explanation="x",
                    compatibility_breakdown={},
                    compatibility_status="evaluated",
                    status="pending",
                    created_at=base + timedelta(minutes=i),
                )
            )
        await db.commit()

        got = await PersonalAgentEngine(db=db)._recent_pending_sender_ids(recipient.id)
        assert len(got) == INCOMING_INJECT_LIMIT
        assert got[0] == sender_ids[-1]  # newest first
        assert sender_ids[0] not in got  # oldest five fall off
        assert sender_ids[4] not in got
        assert sender_ids[5] in got
