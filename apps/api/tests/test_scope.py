"""Scope gate: the agent exists to learn about its human and to match them with people.

Contracts under test:

- general questions, coding, writing, and translation are rejected *deterministically* —
  no model call, no ingestion, no profile write;
- a terse self-description still reaches the model instead of being turned away;
- the persistence gate discards a `should_update=true` that changes nothing.
"""

import uuid
from datetime import datetime, timezone

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.agent.text import classify_user_message
from app.agent.wiki import profile_gained_facts
from app.core.database import SessionLocal, engine as db_engine
from app.main import app
from app.models.entities import AIInvocation, Profile, User

OUT_OF_SCOPE = [
    "why is the sky blue?",
    "what's the capital of France",
    "write me a poem",
    "write me a python function",
    "tell me a joke",
    "find me a joke",
    "translate this to French",
    "explain how TLS works",
    "what is 2+2",
]

IN_SCOPE = [
    "I just moved to Berlin and I'm into modular synths",
    "backend engineer in Berlin, into modular synths",
    "I work on distributed systems",
    "I enjoy building local-first software, calm interfaces, and hiking on weekends.",
    "find me a product designer or frontend architect",
    "find me a script writer",
    "who should I meet",
    "what do you know about me",
    "rank my incoming requests",
]


async def _login(client: AsyncClient, email: str = "maya@nameone.dev") -> dict:
    login = await client.post("/api/auth/demo-login", json={"email": email})
    assert login.status_code == 200
    return {"Authorization": f"Bearer {login.json()['token']}"}


async def _profile_version(db, email: str) -> tuple[int, str]:
    user = await db.scalar(select(User).where(User.email == email))
    profile = await db.scalar(select(Profile).where(Profile.user_id == user.id))
    return profile.version, profile.profile_markdown


@pytest.mark.parametrize("message", OUT_OF_SCOPE)
def test_general_requests_are_rejected_without_a_model(message):
    assert classify_user_message(message).intent == "out_of_scope"


@pytest.mark.parametrize("message", IN_SCOPE)
def test_personal_and_matching_turns_stay_in_scope(message):
    assert classify_user_message(message).intent != "out_of_scope"


def test_greetings_and_opening_questions_are_cheap():
    for message in ("hi", "hello there!"):
        assert classify_user_message(message).intent == "greeting"
    # Opening capability questions get the full use-case list, not the greeting stub.
    for message in ("what can you do", "how does this work"):
        assert classify_user_message(message).intent == "capabilities"


@pytest.mark.asyncio
async def test_off_topic_turn_costs_nothing_and_leaves_the_profile_alone():
    async def run():
        await db_engine.dispose()
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test", timeout=60.0) as client:
            assert (await client.post("/api/auth/reset-demo")).status_code == 200
            headers = await _login(client)

            async with SessionLocal() as db:
                version_before, markdown_before = await _profile_version(
                    db, "maya@nameone.dev"
                )

            started = datetime.now(timezone.utc)
            res = await client.post(
                "/api/agent/chat",
                headers=headers,
                json={"content": "why is the sky blue?"},
            )
            assert res.status_code == 200
            body = res.json()["assistant_message"]
            assert body["metadata"]["intent"] == "out_of_scope"
            assert body["metadata"]["rejected"] is True
            assert body["metadata"]["wiki_updated"] is False
            assert "two things" in body["content"]

        async with SessionLocal() as db:
            operations = (
                await db.scalars(
                    select(AIInvocation.operation).where(AIInvocation.created_at >= started)
                )
            ).all()
            version_after, markdown_after = await _profile_version(db, "maya@nameone.dev")

        assert operations == []
        assert version_after == version_before
        assert markdown_after == markdown_before

    await run()


@pytest.mark.asyncio
async def test_personal_turn_still_teaches_the_agent():
    await db_engine.dispose()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test", timeout=60.0) as client:
        assert (await client.post("/api/auth/reset-demo")).status_code == 200
        headers = await _login(client)

        async with SessionLocal() as db:
            version_before, _ = await _profile_version(db, "maya@nameone.dev")

        res = await client.post(
            "/api/agent/chat",
            headers=headers,
            json={"content": "I just moved to Berlin and I'm into modular synths."},
        )
        assert res.status_code == 200
        body = res.json()["assistant_message"]
        assert body["metadata"]["intent"] == "chat_and_learn"

    async with SessionLocal() as db:
        version_after, markdown_after = await _profile_version(db, "maya@nameone.dev")

    assert version_after > version_before
    assert "modular synths" in markdown_after


@pytest.mark.asyncio
async def test_greeting_answers_without_calling_a_model():
    await db_engine.dispose()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test", timeout=60.0) as client:
        assert (await client.post("/api/auth/reset-demo")).status_code == 200
        headers = await _login(client)
        started = datetime.now(timezone.utc)

        res = await client.post("/api/agent/chat", headers=headers, json={"content": "hi"})
        assert res.status_code == 200
        assert res.json()["assistant_message"]["metadata"]["intent"] == "greeting"

    async with SessionLocal() as db:
        operations = (
            await db.scalars(
                select(AIInvocation.operation).where(AIInvocation.created_at >= started)
            )
        ).all()
    assert operations == []


def test_persistence_gate_discards_an_empty_update():
    original = (
        "# Maya\n> Product designer\n\n"
        "## Summary\nMaya designs calm interfaces.\n\n"
        "## Interests & Curiosity\n- Typography\n"
    )
    assert profile_gained_facts(original, original) is False
    assert profile_gained_facts(original, original + "\n\n") is False
    assert profile_gained_facts("", original) is True
    assert (
        profile_gained_facts(
            original, original.replace("- Typography", "- Typography\n- Modular synths")
        )
        is True
    )
    assert (
        profile_gained_facts(
            original, original.replace("Maya designs calm interfaces.", "Maya designs quiet tools.")
        )
        is True
    )
