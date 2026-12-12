"""Search pipeline: deterministic criteria, cheap discovery, async compatibility.

The contract these tests protect:

- a plain "find me X" turn does not spend a model call on criteria extraction;
- dispatch returns immediately with a provisional score and settles asynchronously;
- only text the owner is willing to share reaches ranking and evaluation prompts.
"""

import asyncio
import uuid
from datetime import datetime, timezone

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.agent.engine import PersonalAgentEngine, enrich_compatibility
from app.agent.protocol import SenderEvaluationBatch
from app.agent.text import build_search_criteria, extract_domains, score_candidate_profile
from app.api.deps import provision_user_records
from app.core.database import SessionLocal, engine as db_engine
from app.main import app
from app.models.entities import AIInvocation, IntroductionRequest, Profile, User


async def _login(client: AsyncClient, email: str = "maya@nameone.dev") -> dict:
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


async def _delete_users(user_ids: list[uuid.UUID]) -> None:
    async with SessionLocal() as db:
        for user_id in user_ids:
            user = await db.get(User, user_id)
            if user is not None:
                await db.delete(user)
        await db.commit()


class _StubGateway:
    """Captures prompts instead of calling a provider."""

    def __init__(self) -> None:
        self.prompts: list[str] = []

    async def structured_output(self, messages, _schema, **_kwargs):
        self.prompts.append("\n".join(message.content for message in messages))
        return SenderEvaluationBatch(selected_matches=[], agent_summary_to_user="")

    async def embed(self, _texts, **_kwargs):
        return []


def test_build_search_criteria_is_deterministic():
    criteria = build_search_criteria("Find me musicians in Berlin to jam with")
    assert criteria.intent_summary == "Find me musicians in Berlin to jam with"
    assert "musicians" in criteria.keywords
    assert criteria.desired_skills == []
    assert criteria.desired_interests == []
    assert criteria.max_results == 5


def test_music_domain_is_recognised_and_boosted():
    assert "music_arts" in extract_domains("looking for musicians and composers")
    query = "singer songwriter for a band"
    musician = (
        "# Ada\n> Touring musician\n\n## Background & Skills\n- songwriter and singer in a band\n"
    )
    accountant = "# Bob\n> Accountant\n\n## Background & Skills\n- audits and spreadsheets\n"
    music = score_candidate_profile(query, musician, candidate_structured={})
    other = score_candidate_profile(query, accountant, candidate_structured={})
    assert music["heuristic_score"] > other["heuristic_score"]


@pytest.mark.asyncio
async def test_discovery_does_not_call_the_model_for_criteria():
    await db_engine.dispose()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test", timeout=60.0) as client:
        assert (await client.post("/api/auth/reset-demo")).status_code == 200
        headers = await _login(client)
        started = datetime.now(timezone.utc)

        res = await client.post(
            "/api/agent/chat",
            headers=headers,
            json={"content": "Find me a product designer interested in calm AI interfaces."},
        )
        assert res.status_code == 200
        meta = res.json()["assistant_message"]["metadata"]
        assert meta["requires_profile_approval"] is True
        assert meta["search_criteria"]["keywords"]

    async with SessionLocal() as db:
        operations = (
            await db.scalars(
                select(AIInvocation.operation).where(AIInvocation.created_at >= started)
            )
        ).all()
    assert "extract_search_criteria" not in operations
    assert "evaluate_candidates" in operations
    # The approval gate means nobody's agent has been asked to evaluate yet.
    assert "evaluate_compatibility" not in operations


@pytest.mark.asyncio
async def test_dispatch_returns_provisional_then_enriches():
    await db_engine.dispose()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test", timeout=60.0) as client:
        assert (await client.post("/api/auth/reset-demo")).status_code == 200
        headers = await _login(client)

        found = await client.post(
            "/api/agent/chat",
            headers=headers,
            json={"content": "Find me a product designer interested in calm AI interfaces."},
        )
        pending_id = found.json()["assistant_message"]["metadata"]["pending_outreach_id"]
        approved = await client.post(
            "/api/profile/approve",
            headers=headers,
            json={"pending_outreach_id": pending_id},
        )
        assert approved.status_code == 200
        dispatched = approved.json()["dispatched_requests"]
        assert dispatched
        assert all(item["compatibility_status"] == "provisional" for item in dispatched)

    # Enrichment runs as a queued job now; poll briefly for it to land.
    rows = []
    for _ in range(100):
        async with SessionLocal() as db:
            rows = (
                await db.scalars(
                    select(IntroductionRequest).where(
                        IntroductionRequest.id.in_([uuid.UUID(item["id"]) for item in dispatched])
                    )
                )
            ).all()
        if rows and all(row.compatibility_status == "evaluated" for row in rows):
            break
        await asyncio.sleep(0.1)
    assert rows
    assert all(row.compatibility_status == "evaluated" for row in rows)


@pytest.mark.asyncio
async def test_enrichment_skips_when_budget_is_exhausted(monkeypatch):
    await db_engine.dispose()
    async with SessionLocal() as db:
        sender = await _provision(db, "Sender Person")
        recipient = await _provision(db, "Recipient Person")
        await db.commit()
        request = IntroductionRequest(
            sender_id=sender.id,
            recipient_id=recipient.id,
            sender_name=sender.display_name,
            sender_agent_handle=sender.agent_handle,
            recipient_name=recipient.display_name,
            recipient_agent_handle=recipient.agent_handle,
            search_intent="find collaborators",
            search_criteria={"intent_summary": "find collaborators"},
            sender_profile_md="# Sender Person\n> engineer\n",
            sender_profile_summary={},
            sender_reason="Shares systems interests",
            sender_match_score=80,
            compatibility_score=70,
            compatibility_explanation="Provisional explanation.",
            compatibility_breakdown={},
            compatibility_status="provisional",
        )
        db.add(request)
        await db.commit()
        request_id = request.id
        user_ids = [sender.id, recipient.id]

    async def exhausted(*_args, **_kwargs):
        from app.core.errors import AppError

        raise AppError(429, "llm_budget_exhausted", "budget")

    monkeypatch.setattr("app.agent.engine.enforce_llm_budget", exhausted)
    try:
        await enrich_compatibility([str(request_id)])
        async with SessionLocal() as db:
            row = await db.get(IntroductionRequest, request_id)
        assert row is not None
        assert row.compatibility_status == "provisional"
        assert row.compatibility_explanation == "Provisional explanation."
    finally:
        await _delete_users(user_ids)


@pytest.mark.asyncio
async def test_private_sections_never_reach_the_ranking_prompt(monkeypatch):
    await db_engine.dispose()
    monkeypatch.setattr("app.agent.engine.embeddings_available", lambda _settings: False)

    async with SessionLocal() as db:
        sender = await _provision(db, "Prompt Sender")
        candidate = await _provision(db, "Prompt Candidate")
        candidate_profile = await db.scalar(
            select(Profile).where(Profile.user_id == candidate.id)
        )
        candidate_profile.headline = "Musician and songwriter"
        candidate_profile.profile_markdown = (
            "# Prompt Candidate\n> Musician and songwriter\n\n"
            "## Summary\nTouring musician in Berlin.\n\n"
            "## Private Notes\n- salary expectations are secret-token-42\n"
        )
        candidate_profile.hidden_sections = ["Private Notes"]
        await db.flush()

        engine = PersonalAgentEngine(db=db)
        sender_profile = await engine.ensure_profile(sender)
        stub = _StubGateway()
        monkeypatch.setattr(PersonalAgentEngine, "_gateway", lambda self, _uid, _op: stub)

        criteria = build_search_criteria("musicians in Berlin")
        candidates, _summary = await engine.discover_and_rank_candidates(
            sender=sender, sender_profile=sender_profile, criteria=criteria
        )
        await db.rollback()
        user_ids = [sender.id, candidate.id]

    try:
        assert candidates, "the candidate should be recalled"
        assert stub.prompts, "ranking should have asked the model"
        prompt = "\n".join(stub.prompts)
        assert "secret-token-42" not in prompt
        assert "Private Notes" not in prompt
        assert "Touring musician" in prompt
    finally:
        await _delete_users(user_ids)


@pytest.mark.asyncio
async def test_matching_incoming_sender_tops_the_shortlist(monkeypatch):
    """A pending-incoming sender who matches the ask outranks a stronger stranger."""
    await db_engine.dispose()
    monkeypatch.setattr("app.agent.engine.embeddings_available", lambda _settings: False)

    async with SessionLocal() as db:
        sender = await _provision(db, "Inbox Owner")
        incoming = await _provision(db, "Already Wrote")
        stranger = await _provision(db, "Strong Stranger")

        incoming_profile = await db.scalar(
            select(Profile).where(Profile.user_id == incoming.id)
        )
        incoming_profile.profile_markdown = (
            "# Already Wrote\n> Musician in Berlin\n\n## Summary\nMusician in Berlin.\n"
        )
        stranger_profile = await db.scalar(
            select(Profile).where(Profile.user_id == stranger.id)
        )
        stranger_profile.profile_markdown = (
            "# Strong Stranger\n> Musician in Berlin\n\n## Summary\n"
            "Touring musician and singer songwriter in Berlin who plays in a band "
            "and composes music for films in Berlin.\n"
        )
        db.add(
            IntroductionRequest(
                sender_id=incoming.id,
                recipient_id=sender.id,
                sender_name=incoming.display_name,
                sender_agent_handle=incoming.agent_handle,
                recipient_name=sender.display_name,
                recipient_agent_handle=sender.agent_handle,
                search_intent="meet musicians",
                search_criteria={},
                sender_profile_md=incoming_profile.profile_markdown,
                sender_reason="reason",
                sender_match_score=80,
                compatibility_score=80,
                compatibility_explanation="x",
                compatibility_breakdown={},
                compatibility_status="evaluated",
                status="pending",
            )
        )
        await db.flush()

        engine = PersonalAgentEngine(db=db)
        sender_profile = await engine.ensure_profile(sender)
        stub = _StubGateway()
        monkeypatch.setattr(PersonalAgentEngine, "_gateway", lambda self, _uid, _op: stub)

        criteria = build_search_criteria("musicians in Berlin")
        candidates, _summary = await engine.discover_and_rank_candidates(
            sender=sender, sender_profile=sender_profile, criteria=criteria
        )
        await db.rollback()
        user_ids = [sender.id, incoming.id, stranger.id]

    try:
        ids = [c["recipient_user_id"] for c in candidates]
        assert str(incoming.id) in ids
        assert ids[0] == str(incoming.id)
    finally:
        await _delete_users(user_ids)
