"""Regressions for the audit fixes: recent history, atomic responses, scoring parity."""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select

from app.agent.engine import PersonalAgentEngine
from app.agent.text import prepare_scoring_context, score_candidate_profile
from app.api.deps import provision_user_records
from app.core.database import SessionLocal, engine as db_engine
from app.main import app
from app.models.entities import AgentMessage, IntroductionRequest, User


async def _login(client: AsyncClient, email: str) -> dict:
    login = await client.post("/api/auth/demo-login", json={"email": email})
    assert login.status_code == 200
    return {"Authorization": f"Bearer {login.json()['token']}"}


async def _provision(db, display_name: str) -> User:
    return await provision_user_records(
        db,
        email=f"{uuid.uuid4().hex[:10]}@test.local",
        display_name=display_name,
        password_hash="x",
    )


@pytest.mark.asyncio
async def test_conversation_history_returns_the_newest_messages():
    """`limit` used to return the first N messages ever written, freezing the agent's memory."""
    await db_engine.dispose()
    async with SessionLocal() as db:
        user = await _provision(db, "History Person")
        # Provisioning writes its own welcome turns; this test is about ordering only.
        await db.execute(delete(AgentMessage).where(AgentMessage.user_id == user.id))
        base = datetime.now(timezone.utc) - timedelta(minutes=60)
        for index in range(30):
            db.add(
                AgentMessage(
                    user_id=user.id,
                    role="user",
                    content=f"message-{index}",
                    created_at=base + timedelta(seconds=index),
                )
            )
        await db.commit()

        engine = PersonalAgentEngine(db=db)
        history = await engine.get_conversation_history(user.id, limit=5)
        assert [m.content for m in history] == [
            "message-25",
            "message-26",
            "message-27",
            "message-28",
            "message-29",
        ]

        user_id = user.id
        await db.delete(user)
        await db.commit()


@pytest.mark.asyncio
async def test_responding_twice_is_rejected_instead_of_re_notifying():
    await db_engine.dispose()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test", timeout=60.0) as client:
        assert (await client.post("/api/auth/reset-demo")).status_code == 200
        julian = await _login(client, "julian@humanbroker.dev")

        async with SessionLocal() as db:
            recipient = await db.scalar(
                select(User).where(User.email == "julian@humanbroker.dev")
            )
            sender = await db.scalar(
                select(User).where(User.email == "maya@humanbroker.dev")
            )
            request = IntroductionRequest(
                sender_id=sender.id,
                recipient_id=recipient.id,
                sender_name=sender.display_name,
                sender_agent_handle=sender.agent_handle,
                recipient_name=recipient.display_name,
                recipient_agent_handle=recipient.agent_handle,
                search_intent="find collaborators",
                search_criteria={"intent_summary": "find collaborators"},
                sender_profile_md="# Maya\n> designer\n",
                sender_profile_summary={},
                sender_reason="Shares design interests",
                sender_match_score=80,
                compatibility_score=80,
                compatibility_explanation="Provisional.",
                compatibility_breakdown={},
                compatibility_status="evaluated",
            )
            db.add(request)
            await db.commit()
            request_id = str(request.id)

        first = await client.post(
            f"/api/requests/{request_id}/respond",
            headers=julian,
            json={"decision": "accepted"},
        )
        assert first.status_code == 200
        assert first.json()["request"]["status"] == "accepted"

        second = await client.post(
            f"/api/requests/{request_id}/respond",
            headers=julian,
            json={"decision": "declined"},
        )
        assert second.status_code == 409
        assert second.json()["error"]["code"] == "request_already_resolved"


def test_prepared_scoring_context_matches_inline_scoring():
    query = "product designer interested in calm AI interfaces in Berlin"
    sender = "# Maya\n> designer in Berlin\n\n## Background & Skills\n- product design, interfaces\n"
    candidate = "# Julian\n> engineer in Berlin\n\n## Background & Skills\n- calm AI interfaces\n"
    structured = {"skills": ["product design"], "interests": ["interfaces"]}

    inline = score_candidate_profile(
        query,
        candidate,
        sender_text=sender,
        sender_structured=structured,
        candidate_structured=structured,
    )
    prepared = score_candidate_profile(
        query,
        candidate,
        candidate_structured=structured,
        prepared=prepare_scoring_context(query, sender_text=sender, sender_structured=structured),
    )
    assert inline == prepared
