"""P0.5 audit remediation: hidden_sections owner control (API + chat + discovery redaction)."""

import uuid
from datetime import date, datetime, timezone

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete

from app.agent.engine import PersonalAgentEngine
from app.agent.safety import redacted_structured
from app.agent.text import build_search_criteria
from app.api.deps import provision_user_records
from app.core.database import SessionLocal, engine as db_engine
from app.core.security import create_token
from app.main import app
from app.models.entities import (
    AgentMessage,
    IntroductionRequest,
    PendingOutreach,
    Profile,
    ProfileImpression,
    SearchEvent,
    User,
)

CANDIDATE_MD = (
    "# Candidate\n> Jazz drummer in Berlin\n\n"
    "## Summary\nJazz drummer in Berlin who loves live improvisation.\n\n"
    "## Background & Skills\n- Drummer and percussionist\n\n"
    "## Current Goals\n- Underwater unicycle racing championships\n"
)
SEARCHER_MD = "# Searcher\n\nProduct designer in Berlin who loves electronic music.\n"


async def _provision(db, name: str, markdown: str) -> User:
    user = await provision_user_records(
        db, f"auditp05-{uuid.uuid4().hex[:10]}@test.local", name, password_hash="x"
    )
    user.email_verified_at = datetime.now(timezone.utc)
    user.date_of_birth = date(1992, 3, 1)
    user.adult_attested_at = datetime.now(timezone.utc)
    profile = await PersonalAgentEngine(db=db).ensure_profile(user)
    profile.profile_markdown = markdown
    profile.headline = markdown.splitlines()[1].lstrip("> ").strip()[:120]
    profile.profile_approved = True
    await db.flush()
    return user


async def _cleanup(db, user_ids: list[uuid.UUID]) -> None:
    await db.execute(delete(ProfileImpression).where(
        ProfileImpression.profile_user_id.in_(user_ids)
        | ProfileImpression.viewer_id.in_(user_ids)
    ))
    await db.execute(delete(SearchEvent).where(SearchEvent.user_id.in_(user_ids)))
    await db.execute(delete(AgentMessage).where(AgentMessage.user_id.in_(user_ids)))
    await db.execute(delete(PendingOutreach).where(PendingOutreach.user_id.in_(user_ids)))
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


def _headers(user: User) -> dict:
    return {"Authorization": f"Bearer {create_token(user.id, email=user.email)}"}


@pytest.mark.asyncio
async def test_visibility_patch_roundtrip_and_owner_payload():
    await db_engine.dispose()
    async with SessionLocal() as db:
        cand = await _provision(db, "Candidate", CANDIDATE_MD)
        ids = [cand.id]
        try:
            await db.commit()  # API runs in its own session; make rows visible
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                r = await client.patch(
                    "/api/profile/visibility",
                    json={"hidden_sections": ["Current Goals"]},
                    headers=_headers(cand),
                )
                assert r.status_code == 200, r.text
                assert r.json()["hidden_sections"] == ["Current Goals"]

                r2 = await client.get("/api/profile", headers=_headers(cand))
                assert r2.status_code == 200
                body = r2.json()
                assert body["hidden_sections"] == ["Current Goals"]
                assert "Current Goals" in body["section_titles"]
                # Hidden section content stays out of the owner summary sections too.
                titles = [s["title"] for s in body["sections"]]
                assert "Current Goals" not in titles

                r3 = await client.patch(
                    "/api/profile/visibility",
                    json={"hidden_sections": []},
                )
                assert r3.status_code == 401
        finally:
            await db.rollback()
        await _cleanup(db, ids)


@pytest.mark.asyncio
async def test_hidden_section_excluded_from_discovery_and_shared_summary():
    await db_engine.dispose()
    async with SessionLocal() as db:
        searcher = await _provision(db, "Searcher", SEARCHER_MD)
        cand = await _provision(db, "Candidate", CANDIDATE_MD)
        ids = [searcher.id, cand.id]
        try:
            profile = await db.scalar(select_profile(cand))
            profile.hidden_sections = ["Current Goals"]
            await db.flush()

            # The hidden goals text must not make the candidate discoverable.
            engine = PersonalAgentEngine(db=db)
            found, _ = await engine.discover_and_rank_candidates(
                sender=searcher,
                sender_profile=await engine.ensure_profile(searcher),
                criteria=build_search_criteria("underwater unicycle racing"),
            )
            assert all(f["recipient_user_id"] != str(cand.id) for f in found)

            # Dispatch snapshot (what the recipient sees) excludes the section.
            cand_profile = await engine.ensure_profile(cand)
            sender_profile = await engine.ensure_profile(searcher)
            reqs = await engine.prepare_outreach(
                sender=searcher,
                sender_profile=sender_profile,
                search_intent="find jazz drummers in Berlin",
                search_criteria={"intent_summary": "jazz drummers"},
                candidates=[
                    {
                        "recipient_user_id": str(cand.id),
                        "match_score": 80,
                        "sender_reason": "Berlin jazz drummer",
                    }
                ],
            )
            assert len(reqs) == 1
            # Sender's own snapshot is of the sender; candidate-as-sender snapshot:
            reqs2 = await engine.prepare_outreach(
                sender=cand,
                sender_profile=cand_profile,
                search_intent="find designers in Berlin",
                search_criteria={"intent_summary": "designers"},
                candidates=[
                    {
                        "recipient_user_id": str(searcher.id),
                        "match_score": 80,
                        "sender_reason": "Berlin designer",
                    }
                ],
            )
            assert len(reqs2) == 1
            summary = reqs2[0].sender_profile_summary or {}
            titles = [s.get("title") for s in summary.get("sections", [])]
            assert "Current Goals" not in titles
            assert "unicycle" not in str(summary).lower()
        finally:
            await db.rollback()
        await _cleanup(db, ids)


def select_profile(user: User):
    from sqlalchemy import select

    return select(Profile).where(Profile.user_id == user.id)


@pytest.mark.asyncio
async def test_chat_hide_and_unhide_commands():
    await db_engine.dispose()
    async with SessionLocal() as db:
        user = await _provision(db, "Candidate", CANDIDATE_MD)
        ids = [user.id]
        try:
            engine = PersonalAgentEngine(db=db)
            out = await engine.process_chat_message(
                user=user, content="please hide my current goals from matches"
            )
            profile = await engine.ensure_profile(user)
            assert "Current Goals" in (profile.hidden_sections or [])
            meta = out["assistant_message"]["metadata"]
            assert "Current Goals" in meta.get("hidden_sections", [])

            out2 = await engine.process_chat_message(
                user=user, content="show my goals again"
            )
            profile = await engine.ensure_profile(user)
            assert "Current Goals" not in (profile.hidden_sections or [])
            meta2 = out2["assistant_message"]["metadata"]
            assert meta2.get("hidden_sections") is not None
        finally:
            await db.rollback()
        await _cleanup(db, ids)


@pytest.mark.asyncio
async def test_visibility_patch_only_affects_caller():
    await db_engine.dispose()
    async with SessionLocal() as db:
        a = await _provision(db, "Owner A", CANDIDATE_MD)
        b = await _provision(db, "Owner B", CANDIDATE_MD)
        ids = [a.id, b.id]
        try:
            await db.commit()  # API runs in its own session; make rows visible
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                r = await client.patch(
                    "/api/profile/visibility",
                    json={"hidden_sections": ["Current Goals", "Bogus Section"]},
                    headers=_headers(a),
                )
                assert r.status_code == 200, r.text
                # Unknown titles are dropped, not stored.
                assert r.json()["hidden_sections"] == ["Current Goals"]

                r2 = await client.get("/api/profile", headers=_headers(b))
                assert r2.json()["hidden_sections"] == []
        finally:
            await db.rollback()
        await _cleanup(db, ids)


def test_redacted_structured_blanks_hidden_categories():
    structured = {
        "skills": ["go"],
        "interests": ["jazz"],
        "goals": ["secret startup"],
        "looking_for": ["cofounders"],
        "personality": ["calm"],
        "preferences": ["remote"],
        "location": "Berlin",
    }
    redacted = redacted_structured(structured, ["Current Goals", "Summary"])
    assert redacted["goals"] == []
    assert redacted["location"] == ""
    # Untouched categories survive, and the source dict is not mutated.
    assert redacted["skills"] == ["go"]
    assert redacted["looking_for"] == ["cofounders"]
    assert structured["goals"] == ["secret startup"]
    assert structured["location"] == "Berlin"

    redacted2 = redacted_structured(structured, ["Background & Skills"])
    assert redacted2["skills"] == []
    assert redacted2["interests"] == ["jazz"]
