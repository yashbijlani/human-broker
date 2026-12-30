"""Hire phrasing routes to discovery; browse asks sample honestly; evidence lines are clean content."""

import uuid
from datetime import date, datetime, timezone

import pytest
from sqlalchemy import delete, select

import app.ai.gateway as gateway_module
from app.agent import engine as engine_module
from app.agent.engine import PersonalAgentEngine
from app.agent.text import classify_user_message, search_is_underspecified
from app.api.deps import provision_user_records
from app.core.database import SessionLocal, engine as db_engine
from app.models.entities import (
    AgentMessage,
    PendingOutreach,
    Profile,
    ProfileImpression,
    SearchEvent,
    IntroductionRequest,
    User,
)


async def _provision(db, name: str, markdown: str) -> User:
    user = await provision_user_records(
        db=db,
        email=f"browsefix-{uuid.uuid4().hex[:10]}@test.local",
        display_name=name,
        password_hash="x",
    )
    user.email_verified_at = datetime.now(timezone.utc)
    user.date_of_birth = date(1992, 3, 1)
    user.adult_attested_at = datetime.now(timezone.utc)
    engine = PersonalAgentEngine(db=db)
    profile = await engine.ensure_profile(user)
    profile.profile_markdown = markdown
    profile.headline = markdown.splitlines()[0][:120]
    profile.profile_approved = True
    await db.flush()
    return user


async def _cleanup(db, user_ids) -> None:
    ids = list(user_ids)
    await db.execute(
        delete(ProfileImpression).where(
            ProfileImpression.profile_user_id.in_(ids) | ProfileImpression.viewer_id.in_(ids)
        )
    )
    await db.execute(delete(SearchEvent).where(SearchEvent.user_id.in_(ids)))
    await db.execute(delete(AgentMessage).where(AgentMessage.user_id.in_(ids)))
    await db.execute(delete(PendingOutreach).where(PendingOutreach.user_id.in_(ids)))
    await db.execute(
        delete(IntroductionRequest).where(
            IntroductionRequest.sender_id.in_(ids) | IntroductionRequest.recipient_id.in_(ids)
        )
    )
    await db.execute(delete(Profile).where(Profile.user_id.in_(ids)))
    for uid in ids:
        user = await db.get(User, uid)
        if user:
            await db.delete(user)
    await db.commit()


COMPLETE = "# {name}\n\n## Summary\n{body}"


def test_hire_phrasing_classifies_and_is_underspecified():
    assert classify_user_message("can you help me hire somone?").intent == "discover_people"
    assert classify_user_message("can you help me hire someone?").intent == "discover_people"
    assert search_is_underspecified("help me hire someone") is True
    assert search_is_underspecified("help me hire a senior rust engineer remote") is False
    assert classify_user_message("show me 10 random people").intent == "discover_people"
    assert classify_user_message("show me 25 random people").intent == "discover_people"


def test_evidence_lines_skip_headings_blockquotes_and_placeholders():
    markdown = (
        "# Jazz Person\n\n## Current Goals about jazz goals\n\n"
        "> jazz quote line here\n\n"
        "- _Share your background, craft, or domain expertise in chat._\n\n"
        "- Real jazz drumming line about jazz gigs in Berlin\n"
    )
    lines = engine_module._evidence_lines(markdown, ["jazz"])
    assert lines, "expected one evidence line"
    assert all(not ln.startswith("#") and not ln.startswith(">") for ln in lines)
    assert any("Real jazz drumming" in ln for ln in lines)


@pytest.mark.asyncio
async def test_vague_hire_asks_questions_instead_of_rejecting(monkeypatch):
    await db_engine.dispose()
    async def _boom(self, messages, **kwargs):
        raise RuntimeError("forced fallback")

    monkeypatch.setattr(gateway_module.AIGateway, "chat", _boom)
    async with SessionLocal() as db:
        searcher = await _provision(
            db, "Hiring Manager", COMPLETE.format(name="Hiring Manager", body="Founder in Berlin building a startup.")
        )
        await db.commit()
        try:
            engine = PersonalAgentEngine(db=db)
            result = await engine.process_chat_message(searcher, "can you help me hire somone?")
            await db.commit()
            meta = result["assistant_message"].get("metadata") or {}
            assert meta.get("underspecified_search") is True
            assert meta.get("matched_candidates") == []
            reply = result["assistant_message"]["content"].lower()
            assert any(w in reply for w in ("skills", "seniority", "remote"))
            drafts = await db.scalar(
                select(PendingOutreach).where(PendingOutreach.user_id == searcher.id)
            )
            assert drafts is None
        finally:
            await _cleanup(db, [searcher.id])


@pytest.mark.asyncio
async def test_browse_request_samples_full_count(monkeypatch):
    await db_engine.dispose()

    async def _boom(self, messages, **kwargs):
        raise RuntimeError("forced fallback")

    monkeypatch.setattr(gateway_module.AIGateway, "chat", _boom)
    async with SessionLocal() as db:
        searcher = await _provision(
            db, "Browse Searcher", COMPLETE.format(name="Browse Searcher", body="Curious person in Berlin.")
        )
        seeded = []
        for i in range(12):
            cand = await _provision(
                db,
                f"Browse Person {i}",
                COMPLETE.format(
                    name=f"Browse Person {i}",
                    body=f"Person number {i} in Berlin. Interests vary: topic {i}, hobby {i}, craft {i}.",
                ),
            )
            seeded.append(cand.id)
        await db.commit()
        try:
            engine = PersonalAgentEngine(db=db)
            result = await engine.process_chat_message(searcher, "show me 10 random people")
            await db.commit()
            meta = result["assistant_message"].get("metadata") or {}
            matched = meta.get("matched_candidates") or []
            assert len(matched) == 10, f"expected 10 sampled, got {len(matched)}"
            ids = [c["recipient_user_id"] for c in matched]
            assert len(set(ids)) == 10
            assert str(searcher.id) not in ids
            reply = result["assistant_message"]["content"].lower()
            assert "random" in reply
        finally:
            await _cleanup(db, [searcher.id, *seeded])
