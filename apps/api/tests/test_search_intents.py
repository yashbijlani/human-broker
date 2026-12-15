"""Search-intent taxonomy: classification, consent gates, hard filters, elicitation."""

import uuid
from datetime import date, datetime, timezone
from types import SimpleNamespace

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete

from app.agent.engine import PersonalAgentEngine
from app.agent.intents import (
    candidate_passes_hard_filters,
    classify_search_intent,
    elicitation_question,
    extract_age_range,
    intent_allows_recipient,
)
from app.agent.text import build_search_criteria, classify_user_message
from app.api.deps import provision_user_records
from app.core.database import SessionLocal, engine as db_engine
from app.core.security import create_token
from app.main import app
from app.models.entities import AgentMessage, IntroductionRequest, Profile, User


# --- Pure classification -------------------------------------------------------


@pytest.mark.parametrize(
    "query,expected",
    [
        ("find me a woman to date who enjoys hiking in Berlin", ("dating", "")),
        ("I want to meet a girlfriend who likes jazz", ("dating", "")),
        ("looking for a serious relationship with someone kind", ("dating", "")),
        ("I am looking for a job as a Rust engineer", ("hiring", "find_job")),
        ("I need a job, open to work from March", ("hiring", "find_job")),
        ("we are hiring a security researcher", ("hiring", "find_candidate")),
        ("hiring managers to interview candidates", ("hiring", "find_candidate")),
        ("find me a co-founder for my climate startup", ("cofounder", "")),
        ("find me a business partner to build a devtools startup", ("cofounder", "")),
        ("looking for a sparring partner for boxing", ("collaboration", "")),
        ("I need a training partner this weekend", ("collaboration", "")),
        ("find me musicians who play guitar", ("peer", "")),
        ("find me people who enjoy astrophotography", ("peer", "")),
        ("3 random people to talk to", ("peer", "")),
    ],
)
def test_classify_search_intent(query, expected):
    assert classify_search_intent(query) == expected


def test_build_search_criteria_carries_kind():
    criteria = build_search_criteria("hiring a Rust engineer for distributed systems")
    assert criteria.intent_kind == "hiring"
    assert criteria.hiring_direction == "find_candidate"
    peer = build_search_criteria("musicians who play guitar")
    assert peer.intent_kind == "peer"


def test_age_range_extraction():
    assert extract_age_range("a woman in her 30s who hikes") == (30, 39)
    assert extract_age_range("men aged 25-35") == (25, 35)
    assert extract_age_range("someone between 40 and 50") == (40, 50)
    assert extract_age_range("anyone at all") is None


def test_consent_gate():
    closed = SimpleNamespace(is_synthetic=False, dating_open=False, open_to_recruiter_contact=False)
    dating = SimpleNamespace(is_synthetic=False, dating_open=True, open_to_recruiter_contact=False)
    recruiter_open = SimpleNamespace(
        is_synthetic=False, dating_open=False, open_to_recruiter_contact=True
    )
    synthetic = SimpleNamespace(is_synthetic=True, dating_open=False, open_to_recruiter_contact=False)
    assert not intent_allows_recipient("dating", "", closed)
    assert intent_allows_recipient("dating", "", dating)
    assert not intent_allows_recipient("hiring", "find_candidate", closed)
    assert intent_allows_recipient("hiring", "find_candidate", recruiter_open)
    # Find-job is ordinary outreach: no recipient opt-in required.
    assert intent_allows_recipient("hiring", "find_job", closed)
    assert intent_allows_recipient("peer", "", closed)
    assert intent_allows_recipient("dating", "", synthetic)


def test_dating_hard_filters():
    candidate = SimpleNamespace(
        is_synthetic=False,
        dating_open=True,
        open_to_recruiter_contact=False,
        date_of_birth=date(2000, 1, 1),  # 26 in 2026
    )
    query = "a woman in her 30s to date"
    # Age band excludes her even though she opted in.
    assert not candidate_passes_hard_filters(
        "dating", "", query, candidate, candidate_gender="woman", wanted_genders=frozenset({"woman"})
    )
    # Gender mismatch fails; matching gender + no age band passes.
    assert not candidate_passes_hard_filters(
        "dating", "", "a woman to date", candidate, candidate_gender="man",
        wanted_genders=frozenset({"woman"}),
    )
    assert candidate_passes_hard_filters(
        "dating", "", "a woman to date", candidate, candidate_gender="woman",
        wanted_genders=frozenset({"woman"}),
    )
    # Unknown gender passes (never exclude on missing data).
    assert candidate_passes_hard_filters(
        "dating", "", "a woman to date", candidate, candidate_gender="",
        wanted_genders=frozenset({"woman"}),
    )


def test_elicitation_questions():
    empty = SimpleNamespace(structured_data={}, profile_markdown="")
    assert "where are you based" in elicitation_question(
        None, empty, "I am looking for a job, feeling stuck"
    ).lower()
    assert "serious, casual" in elicitation_question(
        None, empty, "I would love to start dating again"
    )
    skills_missing = SimpleNamespace(
        structured_data={"location": "Berlin"}, profile_markdown="# X"
    )
    assert "skill" in elicitation_question(
        None, skills_missing, "I want to find a co-founder"
    ).lower()
    complete = SimpleNamespace(
        structured_data={
            "location": "Berlin",
            "skills": ["rust"],
            "looking_for": ["hiking partners"],
            "interests": ["jazz"],
        },
        profile_markdown="# X",
    )
    assert elicitation_question(None, complete, "I am looking for a job") == ""


# --- DB-backed discovery / dispatch ---------------------------------------------


async def _provision(
    db,
    name: str,
    markdown: str,
    *,
    dating_open: bool = False,
    recruiter_open: bool = False,
    dob: date = date(1992, 3, 1),
) -> User:
    user = await provision_user_records(
        db, f"intent-{uuid.uuid4().hex[:10]}@test.local", name, password_hash="x"
    )
    user.email_verified_at = datetime.now(timezone.utc)
    user.date_of_birth = dob
    user.adult_attested_at = datetime.now(timezone.utc)
    user.dating_open = dating_open
    user.open_to_recruiter_contact = recruiter_open
    engine = PersonalAgentEngine(db=db)
    profile = await engine.ensure_profile(user)
    profile.profile_markdown = markdown
    profile.headline = markdown.splitlines()[0][:120] if markdown else ""
    profile.profile_approved = True
    await db.flush()
    return user


async def _cleanup(db, user_ids: list[uuid.UUID]) -> None:
    await db.execute(
        delete(AgentMessage).where(AgentMessage.user_id.in_(user_ids))
    )
    await db.execute(
        delete(IntroductionRequest).where(
            IntroductionRequest.sender_id.in_(user_ids)
            | IntroductionRequest.recipient_id.in_(user_ids)
        )
    )
    await db.execute(delete(Profile).where(Profile.user_id.in_(user_ids)))
    for uid in user_ids:
        user = await db.get(User, uid)
        if user:
            await db.delete(user)
    await db.commit()


@pytest.mark.asyncio
async def test_dating_discovery_respects_opt_in_gender_and_age():
    await db_engine.dispose()
    ids: list[uuid.UUID] = []
    try:
        async with SessionLocal() as db:
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test", timeout=120.0) as client:
                await client.post("/api/auth/reset-demo")
            seeker = await _provision(
                db, "Intent Seeker",
                "# Seeker\n\nBackend engineer in Berlin. Enjoys hiking, jazz records and long rides.",
            )
            open_woman = await _provision(
                db, "Open Olivia",
                "# Olivia\n\nGender: woman\n\nLives in Berlin. Enjoys hiking, jazz records and film photography. "
                "Looking for a serious relationship.",
                dating_open=True,
            )
            closed_twin = await _provision(
                db, "Closed Clara",
                "# Clara\n\nGender: woman\n\nLives in Berlin. Enjoys hiking, jazz records and film photography. "
                "Looking for a serious relationship.",
                dating_open=False,
            )
            open_man = await _provision(
                db, "Open Omar",
                "# Omar\n\nGender: man\n\nLives in Berlin. Enjoys hiking, jazz records and film photography.",
                dating_open=True,
            )
            await db.commit()
            ids = [seeker.id, open_woman.id, closed_twin.id, open_man.id]

            engine = PersonalAgentEngine(db=db)
            query = (
                "find me a woman in her 30s to date in Berlin who enjoys hiking "
                "and jazz records"
            )
            criteria = build_search_criteria(query, max_results=5)
            assert criteria.intent_kind == "dating"
            selected, _summary = await engine.discover_and_rank_candidates(
                sender=seeker, sender_profile=await engine.ensure_profile(seeker),
                criteria=criteria,
            )
            matched = {s["recipient_user_id"] for s in selected}
            assert str(open_woman.id) in matched, selected
            assert str(closed_twin.id) not in matched
            assert str(open_man.id) not in matched
    finally:
        if ids:
            async with SessionLocal() as db:
                await _cleanup(db, ids)


@pytest.mark.asyncio
async def test_hiring_discovery_requires_recruiter_opt_in():
    await db_engine.dispose()
    ids: list[uuid.UUID] = []
    try:
        async with SessionLocal() as db:
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test", timeout=120.0) as client:
                await client.post("/api/auth/reset-demo")
            seeker = await _provision(
                db, "Intent Founder",
                "# Founder\n\nStartup founder in Berlin hiring for a platform team.",
            )
            open_eng = await _provision(
                db, "Rust Rosa",
                "# Rosa\n\nRust engineer. Builds distributed systems in Rust. "
                "Previously backend platform work, databases and observability.",
                recruiter_open=True,
            )
            closed_eng = await _provision(
                db, "Rust Rolf",
                "# Rolf\n\nRust engineer. Builds distributed systems in Rust. "
                "Previously backend platform work, databases and observability.",
                recruiter_open=False,
            )
            await db.commit()
            ids = [seeker.id, open_eng.id, closed_eng.id]

            engine = PersonalAgentEngine(db=db)
            criteria = build_search_criteria(
                "we are hiring a Rust engineer to work on distributed systems",
                max_results=5,
            )
            assert criteria.intent_kind == "hiring"
            assert criteria.hiring_direction == "find_candidate"
            selected, _summary = await engine.discover_and_rank_candidates(
                sender=seeker, sender_profile=await engine.ensure_profile(seeker),
                criteria=criteria,
            )
            matched = {s["recipient_user_id"] for s in selected}
            assert str(open_eng.id) in matched, selected
            assert str(closed_eng.id) not in matched
    finally:
        if ids:
            async with SessionLocal() as db:
                await _cleanup(db, ids)


@pytest.mark.asyncio
async def test_prepare_outreach_gates_consent_and_stamps_kind():
    await db_engine.dispose()
    ids: list[uuid.UUID] = []
    try:
        async with SessionLocal() as db:
            sender = await _provision(
                db, "Intent Sender",
                "# Sender\n\nProduct person in Berlin. Enjoys hiking and jazz records.",
            )
            open_recipient = await _provision(
                db, "Intent Open",
                "# Open\n\nGender: woman\n\nLives in Berlin. Enjoys hiking and jazz records.",
                dating_open=True,
            )
            closed_recipient = await _provision(
                db, "Intent Closed",
                "# Closed\n\nGender: woman\n\nLives in Berlin. Enjoys hiking and jazz records.",
                dating_open=False,
            )
            await db.commit()
            ids = [sender.id, open_recipient.id, closed_recipient.id]

            engine = PersonalAgentEngine(db=db)
            sender_profile = await engine.ensure_profile(sender)
            intent_text = "find me a woman to date in Berlin who enjoys hiking"
            criteria = build_search_criteria(intent_text)
            candidates = [
                {
                    "recipient_user_id": str(closed_recipient.id),
                    "recipient_name": closed_recipient.display_name,
                    "recipient_agent_handle": closed_recipient.agent_handle,
                    "recipient_headline": "",
                    "match_score": 90,
                    "sender_reason": "Shares hiking in Berlin.",
                },
                {
                    "recipient_user_id": str(open_recipient.id),
                    "recipient_name": open_recipient.display_name,
                    "recipient_agent_handle": open_recipient.agent_handle,
                    "recipient_headline": "",
                    "match_score": 88,
                    "sender_reason": "Shares hiking in Berlin.",
                },
            ]
            dispatched = await engine.prepare_outreach(
                sender=sender,
                sender_profile=sender_profile,
                search_intent=intent_text,
                search_criteria=criteria.model_dump(),
                candidates=candidates,
            )
            await db.commit()
            assert [str(r.recipient_id) for r in dispatched] == [str(open_recipient.id)]
            assert dispatched[0].compatibility_breakdown["intent_kind"] == "dating"
            assert dispatched[0].search_criteria["intent_kind"] == "dating"
    finally:
        if ids:
            async with SessionLocal() as db:
                await _cleanup(db, ids)


@pytest.mark.asyncio
async def test_preferences_flags_roundtrip_and_external_packet_gate():
    await db_engine.dispose()
    ids: list[uuid.UUID] = []
    try:
        async with SessionLocal() as db:
            sender = await _provision(
                db, "Intent External Sender",
                "# External\n\nBackend engineer in Berlin. Enjoys hiking.",
            )
            recipient = await _provision(
                db, "Intent External Recipient",
                "# Recipient\n\nGender: woman\n\nLives in Berlin. Enjoys hiking.",
                dating_open=False,
            )
            await db.commit()
            ids = [sender.id, recipient.id]
            sender_token = create_token(sender.id, email=sender.email)
            headers = {"Authorization": f"Bearer {sender_token}"}

            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test", timeout=120.0) as client:
                patched = await client.patch(
                    "/api/account", headers=headers,
                    json={"dating_open": True, "open_to_recruiter_contact": True},
                )
                assert patched.status_code == 200, patched.text
                body = patched.json()
                assert body["dating_open"] is True
                assert body["open_to_recruiter_contact"] is True

                packet = {
                    "protocol_version": "human-broker-a2a/1.0",
                    "packet_id": str(uuid.uuid4()),
                    "sender_user_id": str(sender.id),
                    "sender_name": sender.display_name,
                    "sender_agent_handle": sender.agent_handle,
                    "recipient_user_id": str(recipient.id),
                    "recipient_name": recipient.display_name,
                    "recipient_agent_handle": recipient.agent_handle,
                    "search_intent": "find me a woman to date in Berlin",
                    "search_criteria": {"intent_summary": "woman to date in Berlin"},
                    "sender_profile_md": "# forged",
                    "sender_reason": "We both enjoy hiking in Berlin.",
                    "sender_match_score": 85,
                }
                refused = await client.post(
                    "/api/agent/external-packet", headers=headers, json=packet
                )
                assert refused.status_code == 403, refused.text
                assert refused.json()["error"]["code"] == "consent_required"

                # Flip the recipient's opt-in server-side; the same packet now passes.
                async with SessionLocal() as db2:
                    row = await db2.get(User, recipient.id)
                    row.dating_open = True
                    await db2.commit()
                sent = await client.post(
                    "/api/agent/external-packet", headers=headers, json=packet
                )
                assert sent.status_code == 200, sent.text
    finally:
        if ids:
            async with SessionLocal() as db:
                await _cleanup(db, ids)


@pytest.mark.parametrize(
    "text",
    [
        "tell me what can you do for me",
        "what can you do for me?",
        "What do you do?",
        "how can you help me find people?",
        "what are the use cases?",
        "tell me what you can do",
    ],
)
def test_capabilities_question_is_not_a_memory_query(text):
    # Regression: "tell me what can you do for me" was answered with the profile summary.
    assert classify_user_message(text).intent == "capabilities"


def test_search_request_is_not_swallowed_by_capabilities():
    assert classify_user_message("find me a cofounder who does go-to-market").intent != "capabilities"
    assert classify_user_message("what do you know about me").intent == "ask_memory"


@pytest.mark.asyncio
async def test_capabilities_turn_lists_use_cases_without_model_or_memory_dump():
    # Regression: the deterministic label fell through to the model classifier, which
    # answered "what can you do for me?" with the ask_memory profile summary.
    await db_engine.dispose()
    ids: list[uuid.UUID] = []
    try:
        async with SessionLocal() as db:
            user = await _provision(
                db, "Intent Capabilities User",
                "# Capabilities\n\nBackend engineer in Berlin.",
            )
            await db.commit()
            ids = [user.id]
            headers = {"Authorization": f"Bearer {create_token(user.id, email=user.email)}"}

            started = datetime.now(timezone.utc)
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test", timeout=120.0) as client:
                res = await client.post(
                    "/api/agent/chat", headers=headers,
                    json={"content": "what can you do for me"},
                )
            assert res.status_code == 200, res.text
            message = res.json()["assistant_message"]
            assert message["metadata"]["intent"] == "capabilities"
            content = message["content"].lower()
            assert "here's what i know about you" not in content
            for expected in ("co-founder", "hiring", "dating", "inbox"):
                assert expected in content

            from sqlalchemy import select as _select
            from app.models.entities import AIInvocation
            async with SessionLocal() as db2:
                operations = (
                    await db2.scalars(
                        _select(AIInvocation.operation).where(
                            AIInvocation.user_id == user.id,
                            AIInvocation.created_at >= started,
                        )
                    )
                ).all()
            assert operations == []
    finally:
        if ids:
            async with SessionLocal() as db:
                await _cleanup(db, ids)
