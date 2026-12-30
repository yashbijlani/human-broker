"""Consent pushdown: recall predicates mirror the Python consent gate.

Opted-out profiles must not enter the dating/recruiter recall pools at all
(lexical SQL, semantic SQL, top-up), while the Python hard filter and the
dispatch recheck stay authoritative.
"""

import uuid
from datetime import date, datetime, timezone

import pytest
from sqlalchemy import delete, select

from app.agent.embeddings import semantic_recall_ids
from app.agent.engine import PersonalAgentEngine
from app.agent.intents import consent_recall_predicate
from app.api.deps import provision_user_records
from app.core.config import get_settings
from app.core.database import SessionLocal, engine as db_engine
from app.models.entities import (
    AgentMessage,
    IntroductionRequest,
    PendingOutreach,
    Profile,
    ProfileEmbedding,
    ProfileImpression,
    SearchEvent,
    User,
)


async def _provision(db, name: str, markdown: str, *, dating_open: bool = False) -> User:
    user = await provision_user_records(
        db, f"consent-{uuid.uuid4().hex[:10]}@test.local", name, password_hash="x"
    )
    user.email_verified_at = datetime.now(timezone.utc)
    user.date_of_birth = date(1992, 3, 1)
    user.adult_attested_at = datetime.now(timezone.utc)
    user.dating_open = dating_open
    profile = await PersonalAgentEngine(db=db).ensure_profile(user)
    profile.profile_markdown = markdown
    profile.headline = markdown.splitlines()[0][:120]
    profile.profile_approved = True
    await db.flush()
    return user


async def _cleanup(db, user_ids: list[uuid.UUID]) -> None:
    await db.execute(delete(ProfileEmbedding).where(ProfileEmbedding.user_id.in_(user_ids)))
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


HIKER = (
    "# {name}\n\n## Summary\nGender: woman\n"
    "Woman in Berlin who likes hiking and trail running."
)
QUERY = "women in Berlin who like hiking to date"


def test_consent_recall_predicate_shape():
    assert consent_recall_predicate("peer", "", User) is None
    assert consent_recall_predicate("collaboration", "", User) is None
    assert consent_recall_predicate("cofounder", "", User) is None
    assert consent_recall_predicate("hiring", "find_job", User) is None
    assert consent_recall_predicate("dating", "", User) is not None
    assert consent_recall_predicate("hiring", "find_candidate", User) is not None


@pytest.mark.asyncio
async def test_lexical_recall_consent_predicate_excludes_opted_out():
    await db_engine.dispose()
    async with SessionLocal() as db:
        searcher = await _provision(db, "Consent Searcher", HIKER.format(name="Consent Searcher"))
        opted_out = await _provision(db, "Opted Out", HIKER.format(name="Opted Out"))
        opted_in = await _provision(
            db, "Opted In", HIKER.format(name="Opted In"), dating_open=True)
        await db.commit()
        ids = [searcher.id, opted_out.id, opted_in.id]
        try:
            engine = PersonalAgentEngine(db=db)
            pred = consent_recall_predicate("dating", "", User)
            rows = await engine._lexical_recall(
                QUERY, searcher.id, consent_predicate=pred)
            row_ids = [u.id for u, _ in rows]
            assert opted_in.id in row_ids
            assert opted_out.id not in row_ids

            # Without the predicate both strong matches recall (predicate does the work).
            rows_all = await engine._lexical_recall(QUERY, searcher.id)
            all_ids = [u.id for u, _ in rows_all]
            assert opted_in.id in all_ids
            assert opted_out.id in all_ids
        finally:
            await _cleanup(db, ids)


class _FakeGateway:
    async def embed(self, texts, allow_fallback=True):
        return [[1.0] + [0.0] * 1535]


@pytest.mark.asyncio
async def test_semantic_recall_consent_predicate_excludes_opted_out():
    await db_engine.dispose()
    async with SessionLocal() as db:
        opted_out = await _provision(db, "Sem Out", HIKER.format(name="Sem Out"))
        opted_in = await _provision(
            db, "Sem In", HIKER.format(name="Sem In"), dating_open=True)
        await db.commit()
        ids = [opted_out.id, opted_in.id]
        try:
            model = get_settings().ai_embedding_model or "default"
            db.add(ProfileEmbedding(
                user_id=opted_out.id, model=model, dim=1536,
                content_hash="x" * 64, embedding=[1.0] + [0.0] * 1535))
            db.add(ProfileEmbedding(
                user_id=opted_in.id, model=model, dim=1536,
                content_hash="y" * 64, embedding=[0.8, 0.6] + [0.0] * 1534))
            await db.commit()

            pred = consent_recall_predicate("dating", "", User)
            got = await semantic_recall_ids(db, _FakeGateway(), "anything", consent_predicate=pred)
            assert opted_out.id not in got
            assert opted_in.id in got

            got_all = await semantic_recall_ids(db, _FakeGateway(), "anything")
            assert opted_out.id in got_all
        finally:
            await _cleanup(db, ids)


@pytest.mark.asyncio
async def test_funnel_records_consent_skipped_key():
    await db_engine.dispose()
    async with SessionLocal() as db:
        searcher = await _provision(db, "Funnel Searcher", HIKER.format(name="Funnel Searcher"))
        opted_out = await _provision(db, "Funnel Out", HIKER.format(name="Funnel Out"))
        opted_in = await _provision(
            db, "Funnel In", HIKER.format(name="Funnel In"), dating_open=True)
        await db.commit()
        ids = [searcher.id, opted_out.id, opted_in.id]
        try:
            engine = PersonalAgentEngine(db=db)
            await engine.process_chat_message(
                searcher, "find me women in Berlin who like hiking to date")
            await db.commit()
            events = list((await db.scalars(
                select(SearchEvent).where(SearchEvent.user_id == searcher.id))).all())
            assert events, "expected a recorded search"
            funnel = events[-1].funnel or {}
            assert "consent_skipped" in funnel
            assert isinstance(funnel["consent_skipped"], int)
            assert str(opted_out.id) not in [str(x) for x in events[-1].result_user_ids]
        finally:
            await _cleanup(db, ids)
