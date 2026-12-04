"""Latency work: a small ranking prompt, stage progress, and first-party outreach access."""

import json
import uuid

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.agent.engine import PersonalAgentEngine
from app.agent.protocol import SenderEvaluationBatch
from app.agent.text import build_search_criteria
from app.api.deps import provision_user_records
from app.core.abuse import enforce_outreach_daily_cap
from app.core.config import get_settings
from app.core.database import SessionLocal
from app.core.errors import AppError
from app.core.security import create_token
from app.main import app
from app.models.entities import IntroductionRequest, Profile, User

MARKER = "PROFILE-BODY-MARKER-"


class _CapturingGateway:
    def __init__(self):
        self.messages = []

    async def structured_output(self, messages, schema, **_kwargs):
        self.messages = messages
        if schema is SenderEvaluationBatch:
            return SenderEvaluationBatch(selected_matches=[], agent_summary_to_user="")
        raise AssertionError(f"unexpected schema: {schema}")


@pytest.fixture
def captured(monkeypatch):
    gateway = _CapturingGateway()
    monkeypatch.setattr(PersonalAgentEngine, "_gateway", lambda self, _uid, _op: gateway)
    monkeypatch.setattr("app.agent.engine.embeddings_available", lambda _s: False)
    return gateway


async def _make_person(db, name: str, *, headline: str, marker: str):
    user = await provision_user_records(
        db,
        email=f"latency-{uuid.uuid4().hex[:8]}@test.local",
        display_name=name,
        password_hash="x",
    )
    profile = await db.scalar(select(Profile).where(Profile.user_id == user.id))
    profile.headline = headline
    profile.profile_markdown = (
        f"# {name}\n> {headline}\n\n## Summary\nA short human summary.\n\n"
        "## Background & Skills\n- " + (marker * 40) + "\n"
    )
    profile.structured_data = {
        "interests": ["ceramics", "jazz"],
        "skills": ["glazing", "piano"],
        "goals": ["teach a workshop"],
        "personality": ["patient"],
        "preferences": ["quiet rooms"],
        "looking_for": ["collaborators"],
        "location": "Berlin",
        "domains": [],
        "facts": [],
    }
    await db.flush()
    return user, profile


@pytest.mark.asyncio
async def test_ranking_prompt_carries_facts_not_full_profiles(captured, monkeypatch):
    async with SessionLocal() as db:
        sender, _ = await _make_person(db, "Sender Person", headline="Builder", marker="SENDER")
        candidates = [
            await _make_person(
                db, f"Candidate {index}", headline="Ceramicist", marker=f"{MARKER}{index}"
            )
            for index in range(3)
        ]

        async def fake_recall(self, _query, _sender_id):
            return [(user, profile) for user, profile in candidates]

        monkeypatch.setattr(PersonalAgentEngine, "_lexical_recall", fake_recall)
        engine = PersonalAgentEngine(db=db)
        await engine.discover_and_rank_candidates(
            sender=sender,
            sender_profile=await db.scalar(select(Profile).where(Profile.user_id == sender.id)),
            criteria=build_search_criteria("find me ceramicists", max_results=3),
        )

        prompt = captured.messages[-1].content
        assert "SENDER_PROFILE (compact)" in prompt
        assert MARKER not in prompt
        # Formerly ~26k characters for a ten-person ask; this must stay in the low thousands.
        assert len(prompt) < 9_000
        await db.rollback()


@pytest.mark.asyncio
async def test_chat_reports_stages_while_it_works(monkeypatch):
    async with SessionLocal() as db:
        user = await provision_user_records(
            db,
            email=f"stages-{uuid.uuid4().hex[:8]}@test.local",
            display_name="Stage Person",
            password_hash="x",
        )
        await db.flush()
        stages: list[str] = []

        async def on_stage(stage: str) -> None:
            stages.append(stage)

        engine = PersonalAgentEngine(db=db)
        await engine.process_chat_message(user, "hello", on_stage=on_stage)
        assert stages[0] == "thinking"
        assert "reading" in stages
        assert "writing" in stages
        await db.rollback()


@pytest.mark.asyncio
async def test_stream_endpoint_sends_stage_then_the_turn():
    async with SessionLocal() as db:
        user = await provision_user_records(
            db,
            email=f"stream-{uuid.uuid4().hex[:8]}@test.local",
            display_name="Stream Person",
            password_hash="x",
        )
        await db.commit()
        token = create_token(user.id, email=user.email)

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test", timeout=60.0) as client:
        async with client.stream(
            "POST",
            "/api/agent/chat/stream",
            headers={"Authorization": f"Bearer {token}"},
            json={"content": "hello"},
        ) as response:
            assert response.status_code == 200
            body = "".join([chunk async for chunk in response.aiter_text()])
    assert "event: stage" in body
    assert "event: message" in body
    assert '"role": "assistant"' in body


@pytest.mark.asyncio
async def test_unlimited_outreach_bypasses_the_daily_ceiling():
    settings = get_settings()
    previous = settings.outreach_daily_cap
    settings.outreach_daily_cap = 1
    try:
        async with SessionLocal() as db:
            sender, _ = await _make_person(db, "Ceiling Sender", headline="x", marker="x")
            recipient, _ = await _make_person(db, "Ceiling Recipient", headline="y", marker="y")
            db.add(
                IntroductionRequest(
                    sender_id=sender.id,
                    recipient_id=recipient.id,
                    sender_name=sender.display_name,
                    sender_agent_handle=sender.agent_handle,
                    recipient_name=recipient.display_name,
                    recipient_agent_handle=recipient.agent_handle,
                    search_intent="x",
                    search_criteria={},
                    sender_profile_md="# x\n",
                    sender_reason="x",
                    sender_match_score=80,
                    compatibility_score=80,
                    compatibility_explanation="x",
                    compatibility_breakdown={},
                    status="pending",
                )
            )
            await db.flush()

            with pytest.raises(AppError):
                await enforce_outreach_daily_cap(db, sender)

            sender.unlimited_outreach = True
            await db.flush()
            await enforce_outreach_daily_cap(db, sender)  # no raise for a first-party account
            await db.rollback()
    finally:
        settings.outreach_daily_cap = previous
