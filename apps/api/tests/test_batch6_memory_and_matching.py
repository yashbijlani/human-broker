"""Guards for the wiki memory contract and the deterministic matching index.

These tests encode the guarantees the product depends on:

- ingest never silently deletes Markdown the user wrote or approved;
- every bullet is traceable to the message that produced it;
- corrections supersede facts instead of erasing history;
- the profile stays inside its size budget;
- shared profiles are truncated on a clean boundary, never mid-word;
- the deterministic scorer prefers specific, structured matches over generic vocabulary.
"""

import pytest
from httpx import ASGITransport, AsyncClient

from app.agent.safety import sanitize_untrusted
from app.agent.text import score_candidate_profile
from app.agent.wiki import (
    MAX_PROFILE_CHARS,
    deterministic_profile_ingest,
    hydrate_structured_from_markdown,
)
from app.core.database import engine
from app.main import app


def _ingest(markdown: str, structured: dict | None, message: str, source_id: str | None = None):
    return deterministic_profile_ingest(
        display_name="Eval User",
        current_markdown=markdown,
        current_structured=structured or {},
        user_message=message,
        source_message_id=source_id,
    )


MANUAL_PROFILE = """# Eval User
> Hand-written headline the user approved

## Summary
A deliberately hand-written summary that must survive automated ingestion.

## Background & Skills
- Backend engineer working in Rust and Postgres

## Interests & Curiosity
- Jazz piano

## Current Goals
- Ship a local-first sync engine

## Personality & Working Style
- Direct and asynchronous

## Preferences & Who They Want to Meet
- Systems engineers who write

## Availability
- Weekday mornings only, Pacific time
"""


def test_ingest_preserves_manual_markdown_and_extra_sections():
    result = _ingest(MANUAL_PROFILE, {}, "I also love distributed systems and typography.")
    markdown = result.updated_profile_markdown

    assert "Hand-written headline the user approved" in markdown
    assert "deliberately hand-written summary" in markdown
    assert "## Availability" in markdown
    assert "Weekday mornings only" in markdown
    assert "Jazz piano" in markdown
    assert "distributed systems" in markdown


def test_ingest_with_empty_structured_data_does_not_erase_existing_content():
    """The previous fallback rebuilt the profile from structured data and lost everything."""
    second = _ingest(MANUAL_PROFILE, {}, "I love jazz piano.")

    assert second.should_update is False
    assert "Hand-written headline" in second.updated_profile_markdown
    assert "Backend engineer working in Rust and Postgres" in second.updated_profile_markdown
    assert "## Availability" in second.updated_profile_markdown


def test_facts_carry_provenance():
    result = _ingest(MANUAL_PROFILE, {}, "I am learning OCaml compilers.", source_id="msg-42")

    fact = next(
        (f for f in result.structured_data.facts if "ocaml" in f.text.lower()),
        None,
    )
    assert fact is not None
    assert "msg-42" in fact.source_message_ids


def test_one_clause_is_stored_under_one_category_only():
    """Buckets are independent `if`s, so a clause matching several must not be
    stored once per heading (live bug: the Austin fact appeared in both
    Background & Skills and Interests)."""
    result = _ingest(
        "# Eval User\n",
        {},
        "I am a backend engineer based in Austin. "
        "I am currently building a synthesizer and I love modular synths.",
    )
    active = [f for f in result.structured_data.facts if f.status == "active"]
    for needle in ("austin", "synthesizer"):
        hits = [f for f in active if needle in f.text.lower()]
        assert len(hits) == 1, f"{needle!r} stored {len(hits)} times: {[f.text for f in hits]}"


def test_correction_supersedes_instead_of_deleting():
    base = _ingest("# Eval User\n", {}, "I am a backend engineer based in Austin.")
    corrected = _ingest(
        base.updated_profile_markdown,
        base.structured_data.model_dump(),
        "Actually I moved to Seattle and now work on Rust compilers.",
    )

    assert "Seattle" in corrected.updated_profile_markdown
    assert "Austin" not in corrected.updated_profile_markdown

    old_facts = [f for f in corrected.structured_data.facts if "austin" in f.text.lower()]
    assert old_facts, "superseded history should be retained in the ledger"
    assert all(f.status == "superseded" for f in old_facts)
    assert all(f.superseded_by for f in old_facts)


def test_profile_stays_within_size_and_bullet_budget():
    message = " ".join(f"I love topic{i} and detail{i}." for i in range(1, 13))
    result = _ingest("# Eval User\n", {}, message)
    markdown = result.updated_profile_markdown

    assert len(markdown) <= MAX_PROFILE_CHARS
    interests = markdown.split("## Interests & Curiosity")[-1].split("##")[0]
    assert interests.count("\n- ") <= 8
    # Compacted bullets leave the document but must survive as superseded ledger history.
    assert any(f.status == "superseded" for f in result.structured_data.facts)


def test_preferences_round_trip_into_a_single_section():
    result = _ingest(
        "# Eval User\n",
        {"preferences": ["Prefers concise asynchronous messages"]},
        "I am a systems engineer.",
    )
    markdown = result.updated_profile_markdown

    assert "Prefers concise asynchronous messages" in markdown
    assert markdown.count("Prefers concise asynchronous messages") == 1
    assert result.structured_data.preferences == []
    assert "Prefers concise asynchronous messages" in result.structured_data.looking_for


def test_sanitize_truncates_on_a_clean_boundary():
    long_profile = "# Long\n\n" + "\n".join(
        f"- Bullet {i}: a reasonably long sentence about distributed systems and design."
        for i in range(200)
    )
    truncated = sanitize_untrusted(long_profile, max_chars=1000)

    assert truncated.endswith("…[truncated]")
    body = truncated.removesuffix("\n…[truncated]")
    last_line = body.splitlines()[-1].strip()
    assert last_line.endswith("."), f"truncation cut mid-sentence: {last_line!r}"


def test_scorer_prefers_specific_over_generic_ai_profiles():
    query = "engineer working on local inference and quantization for on-device models"
    specific = score_candidate_profile(
        query,
        "ML researcher. Local model inference in Rust, quantization and structured reasoning benchmarks.",
    )
    generic = score_candidate_profile(
        query,
        "AI engineer building LLM products with agents and prompting.",
    )

    assert specific["heuristic_score"] > generic["heuristic_score"]


def test_scorer_uses_structured_location_and_domains():
    query = "computational biologist in Boston working on protein folding"
    match = score_candidate_profile(
        query,
        "Computational biologist. Protein folding and genomics.",
        candidate_structured={"location": "Boston", "domains": ["biotech"]},
    )
    wrong_city = score_candidate_profile(
        query,
        "ML researcher. Local inference and quantization.",
        candidate_structured={"location": "San Francisco", "domains": ["ml_ai"]},
    )

    assert match["heuristic_score"] > wrong_city["heuristic_score"]
    assert match["location_match"] is True
    assert wrong_city["location_match"] is False


def test_hydration_folds_preferences_without_duplication():
    markdown = """# Eval User

## Preferences & Who They Want to Meet
- Prefers concise asynchronous messages
- Wants to meet systems engineers
"""
    _, _, structured, _ = hydrate_structured_from_markdown(
        markdown,
        {"preferences": ["Prefers concise asynchronous messages"]},
    )

    assert structured.preferences == []
    assert structured.looking_for.count("Prefers concise asynchronous messages") == 1
    assert "Wants to meet systems engineers" in structured.looking_for


@pytest.mark.asyncio
async def test_manual_profile_edit_refreshes_the_typed_index():
    await engine.dispose()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test", timeout=60.0) as client:
        assert (await client.post("/api/auth/reset-demo")).status_code == 200
        login = await client.post(
            "/api/auth/demo-login", json={"email": "maya@nameone.dev"}
        )
        headers = {"Authorization": f"Bearer {login.json()['token']}"}

        edited = """# Maya Lin

## Summary
Systems engineer in Berlin building local-first agent memory.

## Background & Skills
- Rust and distributed systems engineering

## Interests & Curiosity
- Local-first software and calm computing

## Current Goals
- Ship an agent memory pipeline

## Personality & Working Style
- Direct and prototype-driven

## Preferences & Who They Want to Meet
- Design-minded product builders
"""
        updated = await client.put(
            "/api/profile", headers=headers, json={"profile_markdown": edited}
        )
        assert updated.status_code == 200, updated.text

        fetched = (await client.get("/api/profile", headers=headers)).json()
        structured = fetched["structured_data"]
        assert structured["location"] == "Berlin"
        assert "systems" in structured["domains"]
        assert any("rust" in skill.lower() for skill in structured["skills"])
