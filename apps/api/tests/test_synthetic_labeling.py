"""Synthetic (demo-population) accounts must be labeled as such in request payloads."""

import uuid

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select

from app.api.deps import provision_user_records
from app.core.database import SessionLocal, engine as db_engine
from app.core.security import create_token
from app.main import app
from app.models.entities import AgentMessage, IntroductionRequest, User


def _request(sender: User, recipient: User, intent: str) -> IntroductionRequest:
    return IntroductionRequest(
        sender_id=sender.id,
        recipient_id=recipient.id,
        sender_name=sender.display_name,
        sender_agent_handle=sender.agent_handle,
        recipient_name=recipient.display_name,
        recipient_agent_handle=recipient.agent_handle,
        search_intent=intent,
        search_criteria={"intent_summary": intent},
        sender_profile_md="# Sender\n",
        sender_reason="reason",
        sender_match_score=80,
        compatibility_score=80,
        compatibility_explanation="x",
        compatibility_breakdown={},
        compatibility_status="evaluated",
    )


@pytest.mark.asyncio
async def test_incoming_payload_flags_synthetic_senders():
    await db_engine.dispose()
    tag = uuid.uuid4().hex[:8]
    async with SessionLocal() as db:
        recipient = await provision_user_records(
            db, f"label-recipient-{tag}@test.local", "Label Recipient", password_hash="x"
        )
        synthetic_sender = await provision_user_records(
            db, f"label-synth-{tag}@test.local", "Synthetic Sender", password_hash=""
        )
        synthetic_sender.is_synthetic = True
        synthetic_sender.is_demo = True
        real_sender = await provision_user_records(
            db, f"label-real-{tag}@test.local", "Real Sender", password_hash="x"
        )
        await db.flush()
        db.add(_request(synthetic_sender, recipient, "synthetic intent"))
        db.add(_request(real_sender, recipient, "real intent"))
        await db.commit()
        recipient_id, synth_id, real_id = recipient.id, synthetic_sender.id, real_sender.id
        recipient_email = recipient.email

    headers = {
        "Authorization": f"Bearer {create_token(recipient_id, email=recipient_email)}"
    }
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test", timeout=60.0
        ) as client:
            response = await client.get("/api/requests/incoming", headers=headers)
        assert response.status_code == 200
        by_sender = {
            item["sender_id"]: item for item in response.json()["incoming_requests"]
        }
        assert by_sender[str(synth_id)]["sender_is_synthetic"] is True
        assert by_sender[str(synth_id)]["recipient_is_synthetic"] is False
        assert by_sender[str(real_id)]["sender_is_synthetic"] is False
    finally:
        async with SessionLocal() as db:
            await db.execute(
                delete(AgentMessage).where(
                    AgentMessage.user_id.in_([recipient_id, synth_id, real_id])
                )
            )
            await db.execute(
                delete(IntroductionRequest).where(
                    IntroductionRequest.recipient_id == recipient_id
                )
            )
            for uid in (recipient_id, synth_id, real_id):
                user = await db.get(User, uid)
                if user:
                    await db.delete(user)
            await db.commit()
