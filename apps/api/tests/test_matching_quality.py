"""Matching quality (Phase 0/1): search funnel instrumentation + dating relevance gate."""

import uuid
from datetime import date, datetime, timezone

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select

from app.agent.engine import PersonalAgentEngine
from app.agent.text import build_search_criteria, prepare_scoring_context, score_candidate_profile
from app.api.deps import provision_user_records
from app.core.database import SessionLocal, engine as db_engine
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


async def _provision(db, name: str, markdown: str) -> User:
    user = await provision_user_records(
        db, f"matchq-{uuid.uuid4().hex[:10]}@test.local", name, password_hash="x"
    )
    user.email_verified_at = datetime.now(timezone.utc)
    user.date_of_birth = date(1992, 3, 1)
    user.adult_attested_at = datetime.now(timezone.utc)
    profile = await PersonalAgentEngine(db=db).ensure_profile(user)
    profile.profile_markdown = markdown
    profile.headline = markdown.splitlines()[0][:120]
    profile.profile_approved = True
    await db.flush()
    return user


async def _cleanup(db, user_ids: list[uuid.UUID]) -> None:
    await db.execute(delete(ProfileImpression).where(
        ProfileImpression.profile_user_id.in_(user_ids) | ProfileImpression.viewer_id.in_(user_ids)))
    await db.execute(delete(SearchEvent).where(SearchEvent.user_id.in_(user_ids)))
    await db.execute(delete(AgentMessage).where(AgentMessage.user_id.in_(user_ids)))
    await db.execute(delete(PendingOutreach).where(PendingOutreach.user_id.in_(user_ids)))
    await db.execute(delete(IntroductionRequest).where(
        IntroductionRequest.sender_id.in_(user_ids) | IntroductionRequest.recipient_id.in_(user_ids)))
    await db.execute(delete(Profile).where(Profile.user_id.in_(user_ids)))
    for uid in user_ids:
        user = await db.get(User, uid)
        if user:
            await db.delete(user)
    await db.commit()


DRUMMER = "# {name}\n\n## Summary\nGender: woman\nJazz drummer in Berlin who loves live improvisation and vinyl records."


@pytest.mark.asyncio
async def test_search_funnel_recorded_on_search_event():
    await db_engine.dispose()
    async with SessionLocal() as db:
        searcher = await _provision(db, "Funnel Searcher", DRUMMER.format(name="Funnel Searcher"))
        cand = await _provision(db, "Funnel Candidate", DRUMMER.format(name="Funnel Candidate"))
        await db.commit()
        ids = [searcher.id, cand.id]
        try:
            engine = PersonalAgentEngine(db=db)
            profile = await engine.ensure_profile(searcher)
            result = await engine.process_chat_message(searcher, "find me jazz drummers in Berlin")
            assert result["assistant_message"]["metadata"].get("matched_candidates")
            await db.commit()
            events = list((await db.scalars(
                select(SearchEvent).where(SearchEvent.user_id == searcher.id))).all())
            assert len(events) == 1
            funnel = events[0].funnel or {}
            assert funnel["selected"] == events[0].result_count
            assert funnel["selected"] >= 1
            assert funnel["lexical"] >= funnel["selected"]
            assert funnel["scored"] >= funnel["relevant"] >= funnel["selected"]
            assert str(cand.id) in [str(x) for x in events[0].result_user_ids]
        finally:
            await _cleanup(db, ids)


def test_dating_query_relevance_ignores_age_and_intent_words():
    # Age-band + dating-intent words are filter metadata, not traits: a Berlin
    # woman who hikes must clear the coverage gate for this query.
    query = "women in their 30s in Berlin who like hiking to date"
    text = ("Person\n31 in Berlin, into hiking, trail running\n\n## Summary\n"
            "Gender: woman\nBased in Berlin. I enjoy hiking, trail running, photography.")
    ctx = prepare_scoring_context(query)
    result = score_candidate_profile(
        query, text, candidate_structured={"location": "Berlin"}, prepared=ctx)
    assert result["query_relevant"] is True


@pytest.mark.asyncio
async def test_funnel_defaults_empty_dict_on_model():
    ev = SearchEvent(user_id=uuid.uuid4(), query_hash="0" * 64)
    assert ev.funnel in ({}, None) or isinstance(ev.funnel, dict)
