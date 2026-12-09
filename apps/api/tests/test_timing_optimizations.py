"""Timing work: patch-based ingest, token streaming, and the fast chat model."""

import json
import uuid

import pytest
from httpx import ASGITransport, AsyncClient

from app.agent.protocol import (
    ProfilePatchOperation,
    ProfileStructuredData,
    WikiPatchResult,
    WikiSynthesisResult,
)
from app.agent.wiki import build_initial_profile_markdown, ingest_turn_into_wiki
from app.core.config import Settings
from app.main import app

PRIOR_STRUCTURED = {
    "skills": ["welding"],
    "interests": ["ceramics"],
    "goals": ["teach a workshop"],
    "personality": ["patient"],
    "preferences": [],
    "looking_for": ["mentors"],
    "location": "Berlin",
    "domains": [],
    "facts": [],
}


def _prior_markdown() -> str:
    return build_initial_profile_markdown(
        "Test Person",
        headline="Maker of things",
        summary="Builds small useful objects.\n\nGender: woman",
        structured=ProfileStructuredData(**PRIOR_STRUCTURED),
    )


class _PatchGateway:
    """Answers the patch call; the full-rewrite call must never happen."""

    def __init__(self, patch: WikiPatchResult):
        self.patch = patch
        self.schemas: list[type] = []

    async def structured_output(self, messages, schema, **_kwargs):
        self.schemas.append(schema)
        if schema is WikiPatchResult:
            return self.patch
        raise AssertionError("patch path should not fall through to the full rewrite")


@pytest.mark.asyncio
async def test_patch_ingest_applies_operations_without_rewriting_the_profile():
    gateway = _PatchGateway(
        WikiPatchResult(
            should_update=True,
            change_summary="learned joinery",
            operations=[
                ProfilePatchOperation(section="skills", op="add", text="Rustic joinery"),
                ProfilePatchOperation(section="goals", op="replace", match="teach", text="Teach a joinery course"),
            ],
            agent_reply="Noted — joinery added.",
        )
    )
    result = await ingest_turn_into_wiki(
        gateway,
        "Test Person",
        _prior_markdown(),
        dict(PRIOR_STRUCTURED),
        "I learned rustic joinery and I want to teach a course.",
        [],
    )
    assert gateway.schemas == [WikiPatchResult]
    assert result.should_update
    assert "Rustic joinery" in result.updated_profile_markdown
    assert "Joinery course" in result.updated_profile_markdown or "joinery course" in result.updated_profile_markdown
    # The stated gender line rides in the summary prose and must survive a patch.
    assert "Gender: woman" in result.updated_profile_markdown
    assert "Rustic joinery" in result.structured_data.skills


@pytest.mark.asyncio
async def test_patch_ingest_falls_back_to_full_rewrite_when_asked():
    full_markdown = build_initial_profile_markdown(
        "Test Person",
        headline="Maker of things",
        summary="Builds small useful objects.\n\nGender: woman",
        structured=ProfileStructuredData(
            **{**PRIOR_STRUCTURED, "skills": ["welding", "Rustic joinery"]}
        ),
    )

    class _FallbackGateway:
        def __init__(self):
            self.schemas: list[type] = []

        async def structured_output(self, messages, schema, **_kwargs):
            self.schemas.append(schema)
            if schema is WikiPatchResult:
                return WikiPatchResult(
                    should_update=True,
                    change_summary="too big for a patch",
                    operations=[],
                    agent_reply="",
                    needs_full_rewrite=True,
                )
            assert schema is WikiSynthesisResult
            return WikiSynthesisResult(
                should_update=True,
                change_summary="full rewrite",
                headline="Maker of things",
                updated_profile_markdown=full_markdown,
                structured_data=dict(PRIOR_STRUCTURED),
                agent_reply="Noted.",
            )

    gateway = _FallbackGateway()
    result = await ingest_turn_into_wiki(
        gateway,
        "Test Person",
        _prior_markdown(),
        dict(PRIOR_STRUCTURED),
        "Actually, rewrite my whole profile around joinery.",
        [],
    )
    assert gateway.schemas == [WikiPatchResult, WikiSynthesisResult]
    assert "Rustic joinery" in result.updated_profile_markdown


def test_fast_model_defaults_to_ember_and_explicit_setting_wins_over_llm_model():
    defaults = Settings(_env_file=None, debug=True)
    assert defaults.ai_fast_model == "muse-ember-1.1-free"
    assert defaults.ai_reasoning_model == "glm-5.3-flash"

    pinned = Settings(_env_file=None, debug=True, llm_model="glm-5.3-flash")
    assert pinned.ai_fast_model == "glm-5.3-flash"

    explicit = Settings(
        _env_file=None,
        debug=True,
        llm_model="glm-5.3-flash",
        ai_fast_model="muse-ember-1.1-free",
    )
    assert explicit.ai_fast_model == "muse-ember-1.1-free"
    assert explicit.ai_reasoning_model == "glm-5.3-flash"


@pytest.mark.asyncio
async def test_agent_chat_stream_emits_token_events_for_plain_replies(monkeypatch):
    # Force the conversational (non-synthesized) reply path: the mock ingest always
    # returns a ready-made agent_reply, which correctly bypasses token streaming.
    async def _no_ingest(**_kwargs):
        return WikiSynthesisResult(
            should_update=False,
            change_summary="",
            headline="",
            updated_profile_markdown="",
            structured_data=ProfileStructuredData(),
            agent_reply="",
        )

    from app.agent import engine as engine_module

    monkeypatch.setattr(engine_module, "ingest_turn_into_wiki", _no_ingest)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test", timeout=60.0) as client:
        assert (await client.post("/api/auth/reset-demo")).status_code == 200
        login = await client.post(
            "/api/auth/demo-login", json={"email": "maya@nameone.dev"}
        )
        headers = {"Authorization": f"Bearer {login.json()['token']}"}

        frames: list[tuple[str, dict]] = []
        async with client.stream(
            "POST",
            "/api/agent/chat/stream",
            json={"content": "What is my favourite way to spend a Sunday?"},
            headers=headers,
        ) as response:
            assert response.status_code == 200
            event = ""
            async for line in response.aiter_lines():
                if line.startswith("event:"):
                    event = line[6:].strip()
                elif line.startswith("data:") and event:
                    frames.append((event, json.loads(line[5:])))
                    event = ""

    token_frames = [data["token"] for kind, data in frames if kind == "token"]
    message_frames = [data for kind, data in frames if kind == "message"]
    assert token_frames, f"expected token events for a plain-language reply; frames={frames!r}"
    assert message_frames, "expected a final message event"
    joined = "".join(token_frames)
    assert joined == message_frames[-1]["assistant_message"]["content"]
    assert uuid.UUID(message_frames[-1]["assistant_message"]["id"])
