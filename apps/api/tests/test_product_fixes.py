"""Product fixes: requested result counts, deterministic recommend turns, chat clearing."""

import json
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, func, select

from app.agent.engine import CHAT_HISTORY_MAX_MESSAGES, GREETING_REPLY, PersonalAgentEngine
from app.agent.protocol import SenderCandidateMatch, SenderEvaluationBatch
from app.agent.text import (
    build_search_criteria,
    classify_user_message,
    requested_result_count,
)
from app.api.deps import provision_user_records
from app.core.database import SessionLocal, engine as db_engine
from app.core.security import create_token
from app.main import app
from app.models.entities import AgentMessage, Profile, User


def test_requested_result_count_reads_digits_and_words():
    assert requested_result_count("recommend me 5 people") == 5
    assert requested_result_count("recommend me five people") == 5
    assert requested_result_count("find me 10 matches") == 10
    assert requested_result_count("find me 42 people") == 10
    assert requested_result_count("suggest a couple of people") == 2
    assert requested_result_count("suggest a few people") == 3
    assert requested_result_count("who should I meet") == 5


def test_recommendation_phrasing_is_discovery_only_for_people():
    assert classify_user_message("recommend me 5 people").intent == "discover_people"
    assert classify_user_message("recommend someone in Berlin").intent == "discover_people"
    assert classify_user_message("recommend a book about physics").intent != "discover_people"


def test_criteria_uses_the_default_count_and_honours_an_explicit_one():
    assert build_search_criteria("musicians in Berlin").max_results == 5
    assert build_search_criteria("musicians in Berlin", max_results=8).max_results == 8


class _EmptyRankingGateway:
    async def structured_output(self, _messages, _schema, **_kwargs):
        return SenderEvaluationBatch(selected_matches=[], agent_summary_to_user="")


@pytest.mark.asyncio
async def test_discovery_returns_the_requested_number_of_candidates(monkeypatch):
    await db_engine.dispose()
    monkeypatch.setattr("app.agent.engine.embeddings_available", lambda _settings: False)
    monkeypatch.setattr(
        PersonalAgentEngine,
        "_gateway",
        lambda self, _uid, _op: _EmptyRankingGateway(),
    )

    async with SessionLocal() as db:
        sender = await provision_user_records(
            db,
            email=f"count-sender-{uuid.uuid4().hex[:8]}@test.local",
            display_name="Count Sender",
            password_hash="x",
        )
        candidates = []
        for index in range(6):
            person = await provision_user_records(
                db,
                email=f"count-cand-{index}-{uuid.uuid4().hex[:6]}@test.local",
                display_name=f"Count Candidate {index}",
                password_hash="x",
            )
            profile = await db.scalar(select(Profile).where(Profile.user_id == person.id))
            profile.headline = "Musician and songwriter"
            profile.profile_markdown = (
                f"# Count Candidate {index}\n> Musician and songwriter\n\n"
                "## Summary\nTouring musician in Berlin looking to jam.\n"
            )
            candidates.append(person)
        await db.flush()
        user_ids = [sender.id, *(person.id for person in candidates)]

        engine = PersonalAgentEngine(db=db)
        sender_profile = await engine.ensure_profile(sender)
        criteria = build_search_criteria("find me musicians in Berlin", max_results=4)
        found, _summary = await engine.discover_and_rank_candidates(
            sender=sender, sender_profile=sender_profile, criteria=criteria
        )
        await db.rollback()

    try:
        assert len(found) == 4
    finally:
        async with SessionLocal() as db:
            for user_id in user_ids:
                person = await db.get(User, user_id)
                if person is not None:
                    await db.delete(person)
            await db.commit()


@pytest.mark.asyncio
async def test_a_short_model_shortlist_is_topped_up_to_the_requested_count(monkeypatch):
    await db_engine.dispose()
    monkeypatch.setattr("app.agent.engine.embeddings_available", lambda _settings: False)

    class _SingleMatchGateway:
        async def structured_output(self, messages, _schema, **_kwargs):
            payload = messages[-1].content.split("CANDIDATES_JSON:\n", 1)[1]
            first = json.loads(payload)[0]
            return SenderEvaluationBatch(
                selected_matches=[
                    SenderCandidateMatch(
                        candidate_user_id=first["user_id"],
                        match_score=70,
                        should_request_intro=True,
                        sender_reason="Strong overlap.",
                    )
                ],
                agent_summary_to_user="",
            )

    monkeypatch.setattr(
        PersonalAgentEngine,
        "_gateway",
        lambda self, _uid, _op: _SingleMatchGateway(),
    )

    async with SessionLocal() as db:
        sender = await provision_user_records(
            db,
            email=f"topup-sender-{uuid.uuid4().hex[:8]}@test.local",
            display_name="Topup Sender",
            password_hash="x",
        )
        candidates = []
        for index in range(5):
            person = await provision_user_records(
                db,
                email=f"topup-cand-{index}-{uuid.uuid4().hex[:6]}@test.local",
                display_name=f"Topup Candidate {index}",
                password_hash="x",
            )
            profile = await db.scalar(select(Profile).where(Profile.user_id == person.id))
            profile.headline = "Musician and songwriter"
            profile.profile_markdown = (
                f"# Topup Candidate {index}\n> Musician and songwriter\n\n"
                "## Summary\nTouring musician in Berlin looking to jam.\n"
            )
            candidates.append(person)
        await db.flush()
        user_ids = [sender.id, *(person.id for person in candidates)]

        engine = PersonalAgentEngine(db=db)
        sender_profile = await engine.ensure_profile(sender)
        criteria = build_search_criteria("find me musicians in Berlin", max_results=3)
        found, _summary = await engine.discover_and_rank_candidates(
            sender=sender, sender_profile=sender_profile, criteria=criteria
        )
        await db.rollback()

    try:
        assert len(found) == 3
    finally:
        async with SessionLocal() as db:
            for user_id in user_ids:
                person = await db.get(User, user_id)
                if person is not None:
                    await db.delete(person)
            await db.commit()


@pytest.mark.asyncio
async def test_clear_chat_only_removes_the_callers_messages():
    await db_engine.dispose()
    async with SessionLocal() as db:
        owner = await provision_user_records(
            db,
            email=f"clear-owner-{uuid.uuid4().hex[:8]}@test.local",
            display_name="Clear Owner",
            password_hash="x",
        )
        other = await provision_user_records(
            db,
            email=f"clear-other-{uuid.uuid4().hex[:8]}@test.local",
            display_name="Clear Other",
            password_hash="x",
        )
        db.add_all(
            [
                AgentMessage(user_id=owner.id, role="user", content="keep me", metadata_={}),
                AgentMessage(user_id=owner.id, role="assistant", content="and me", metadata_={}),
                AgentMessage(user_id=other.id, role="user", content="not mine", metadata_={}),
            ]
        )
        await db.commit()
        token = create_token(owner.id, email=owner.email)
        owner_id, other_id = owner.id, other.id
        owner_before = await db.scalar(
            select(func.count())
            .select_from(AgentMessage)
            .where(AgentMessage.user_id == owner_id)
        )
        other_before = await db.scalar(
            select(func.count())
            .select_from(AgentMessage)
            .where(AgentMessage.user_id == other_id)
        )
        assert owner_before >= 2 and other_before >= 1

    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test", timeout=60.0) as client:
            response = await client.delete(
                "/api/agent/chat", headers={"Authorization": f"Bearer {token}"}
            )
        assert response.status_code == 200
        assert response.json()["cleared"] == owner_before

        async with SessionLocal() as db:
            assert (
                await db.scalar(
                    select(func.count())
                    .select_from(AgentMessage)
                    .where(AgentMessage.user_id == owner_id)
                )
                == 0
            )
            assert (
                await db.scalar(
                    select(func.count())
                    .select_from(AgentMessage)
                    .where(AgentMessage.user_id == other_id)
                )
                == other_before
            )
    finally:
        async with SessionLocal() as db:
            for user_id in (owner_id, other_id):
                person = await db.get(User, user_id)
                if person is not None:
                    await db.delete(person)
            await db.commit()


@pytest.mark.asyncio
async def test_long_chat_is_pruned_to_the_newest_messages(monkeypatch):
    await db_engine.dispose()
    monkeypatch.setattr("app.agent.engine.CHAT_HISTORY_MAX_MESSAGES", 3)

    async with SessionLocal() as db:
        user = await provision_user_records(
            db,
            email=f"prune-{uuid.uuid4().hex[:8]}@test.local",
            display_name="Prune Person",
            password_hash="x",
        )
        for index in range(6):
            db.add(
                AgentMessage(
                    user_id=user.id,
                    role="user" if index % 2 == 0 else "assistant",
                    content=f"old message {index}",
                    metadata_={},
                    created_at=datetime.now(timezone.utc) - timedelta(minutes=10 - index),
                )
            )
        await db.commit()

        engine = PersonalAgentEngine(db=db)
        await engine.process_chat_message(user=user, content="hi")
        await db.commit()

        rows = (
            await db.scalars(
                select(AgentMessage)
                .where(AgentMessage.user_id == user.id)
                .order_by(AgentMessage.created_at.asc())
            )
        ).all()
        user_id = user.id

    try:
        # The new user turn + greeting reply survive; older rows are trimmed away.
        assert len(rows) == 3
        contents = {m.content for m in rows}
        assert GREETING_REPLY in contents
        assert "hi" in contents
    finally:
        async with SessionLocal() as db:
            await db.execute(delete(AgentMessage).where(AgentMessage.user_id == user_id))
            person = await db.get(User, user_id)
            if person is not None:
                await db.delete(person)
            await db.commit()


def test_chat_history_constant_is_sane():
    assert CHAT_HISTORY_MAX_MESSAGES >= 100
