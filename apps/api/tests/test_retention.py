"""Retention: bounded threads, deduped reports, pruned ledgers and tokens."""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.ai import gateway as gateway_module
from app.api.deps import provision_user_records
from app.core.config import get_settings
from app.core.database import SessionLocal, engine as db_engine
from app.core.errors import AppError
from app.core.moderation import create_report
from app.core.security import create_token
from app.main import app
from app.models.entities import (
    AIInvocation,
    Conversation,
    ConversationMessage,
    EmailToken,
    IntroductionRequest,
)
from app.services.account_email import issue_token


async def _pair(db):
    tag = uuid.uuid4().hex[:8]
    a = await provision_user_records(db, f"ret-a-{tag}@test.local", "Ret A", password_hash="x")
    b = await provision_user_records(db, f"ret-b-{tag}@test.local", "Ret B", password_hash="x")
    await db.flush()
    return a, b


def _auth(user) -> dict:
    return {"Authorization": f"Bearer {create_token(user.id, email=user.email)}"}


@pytest.mark.asyncio
async def test_prune_keeps_only_recent_invocations():
    await db_engine.dispose()
    async with SessionLocal() as db:
        tag = uuid.uuid4().hex[:8]
        user = await provision_user_records(
            db, f"ret-inv-{tag}@test.local", "Ret Inv", password_hash="x"
        )
        await db.flush()
        now = datetime.now(timezone.utc)
        db.add_all(
            [
                AIInvocation(
                    user_id=user.id,
                    provider="mock",
                    model="m",
                    operation="chat",
                    latency_ms=1,
                    success=True,
                    metadata_={},
                    created_at=now - timedelta(days=400),
                ),
                AIInvocation(
                    user_id=user.id,
                    provider="mock",
                    model="m",
                    operation="chat",
                    latency_ms=1,
                    success=True,
                    metadata_={},
                    created_at=now,
                ),
            ]
        )
        await db.flush()
        # The prune is throttled per process; other tests may already have spent the hour.
        gateway_module._last_invocation_prune = 0.0
        await gateway_module._prune_invocations(db, 30)
        await db.commit()
        left = (
            await db.scalars(select(AIInvocation).where(AIInvocation.user_id == user.id))
        ).all()
        assert len(left) == 1
        assert (now - left[0].created_at).days < 1


@pytest.mark.asyncio
async def test_issuing_a_token_drops_spent_and_expired_ones():
    await db_engine.dispose()
    async with SessionLocal() as db:
        tag = uuid.uuid4().hex[:8]
        user = await provision_user_records(
            db, f"ret-tok-{tag}@test.local", "Ret Tok", password_hash="x"
        )
        await db.flush()
        now = datetime.now(timezone.utc)
        db.add_all(
            [
                EmailToken(
                    user_id=user.id,
                    purpose="verify",
                    token_hash="a" * 64,
                    expires_at=now - timedelta(minutes=1),
                ),
                EmailToken(
                    user_id=user.id,
                    purpose="verify",
                    token_hash="b" * 64,
                    expires_at=now + timedelta(hours=1),
                    used_at=now - timedelta(minutes=5),
                ),
            ]
        )
        await db.flush()
        await issue_token(db, user.id, "verify", 60)
        await db.commit()
        hashes = (
            await db.scalars(select(EmailToken.token_hash).where(EmailToken.user_id == user.id))
        ).all()
        assert len(hashes) == 1
        assert "a" * 64 not in hashes and "b" * 64 not in hashes


@pytest.mark.asyncio
async def test_a_second_open_report_about_the_same_person_is_refused():
    await db_engine.dispose()
    async with SessionLocal() as db:
        reporter, subject = await _pair(db)
        await create_report(db, reporter, subject.id, "spam", "first")
        await db.commit()
        with pytest.raises(AppError) as error:
            await create_report(db, reporter, subject.id, "spam", "again")
        assert error.value.code == "already_reported"
        await db.rollback()


@pytest.mark.asyncio
async def test_sending_prunes_the_thread_to_the_configured_window():
    await db_engine.dispose()
    settings = get_settings()
    previous = settings.conversation_message_retention
    settings.conversation_message_retention = 3
    try:
        async with SessionLocal() as db:
            a, b = await _pair(db)
            request = IntroductionRequest(
                sender_id=a.id,
                recipient_id=b.id,
                sender_name=a.display_name,
                sender_agent_handle=a.agent_handle,
                recipient_name=b.display_name,
                recipient_agent_handle=b.agent_handle,
                search_intent="retention",
                search_criteria={},
                sender_profile_md="# A\n",
                sender_reason="reason",
                sender_match_score=80,
                compatibility_score=80,
                compatibility_explanation="x",
                compatibility_breakdown={},
                agent_rank=1,
                matches_active_filter=True,
                compatibility_status="evaluated",
                status="accepted",
            )
            db.add(request)
            await db.flush()
            db.add(
                Conversation(request_id=request.id, user_a_id=a.id, user_b_id=b.id)
            )
            await db.commit()
            a_id, b_id = a.id, b.id
            headers = _auth(a)

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test", timeout=60.0) as client:
            conversation_id = (await client.get("/api/conversations", headers=headers)).json()[
                "conversations"
            ][0]["id"]
            for index in range(6):
                response = await client.post(
                    f"/api/conversations/{conversation_id}/messages",
                    json={"body": f"m{index}"},
                    headers=headers,
                )
                assert response.status_code == 200

        async with SessionLocal() as db:
            bodies = (
                await db.scalars(
                    select(ConversationMessage.body)
                    .where(ConversationMessage.conversation_id == uuid.UUID(conversation_id))
                    .order_by(ConversationMessage.created_at.asc())
                )
            ).all()
            assert list(bodies) == ["m3", "m4", "m5"]
            assert {a_id, b_id}
    finally:
        settings.conversation_message_retention = previous
