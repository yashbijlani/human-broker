"""Conversational agent: vague-search gate, model discover reply, chat resume import."""

import uuid
from datetime import date, datetime, timezone

import pytest
from sqlalchemy import delete, func, select

from app.agent.engine import PersonalAgentEngine
from app.api.deps import provision_user_records
from app.core.database import SessionLocal, engine as db_engine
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
        db, f"conv-{uuid.uuid4().hex[:10]}@test.local", name, password_hash="x"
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
async def test_vague_job_search_asks_instead_of_dead_end(monkeypatch):
    # "can you help me find a job?" has no role/skills — the agent must ask
    # clarifying questions (deterministic fallback when the model is down),
    # not run a search and dead-end on a templated zero-match.
    from app.ai.gateway import AIGateway

    async def _boom(self, messages, **kw):
        raise RuntimeError("model down")

    monkeypatch.setattr(AIGateway, "chat", _boom)
    await db_engine.dispose()
    async with SessionLocal() as db:
        searcher = await _provision(db, "Vague Searcher", DRUMMER.format(name="Vague Searcher"))
        cand = await _provision(db, "Vague Candidate", DRUMMER.format(name="Vague Candidate"))
        await db.commit()
        ids = [searcher.id, cand.id]
        try:
            engine = PersonalAgentEngine(db=db)
            result = await engine.process_chat_message(searcher, "can you help me find a job?")
            meta = result["assistant_message"]["metadata"]
            assert meta.get("underspecified_search") is True
            assert meta.get("matched_candidates") in ([], None)
            reply = result["assistant_message"]["content"].lower()
            assert "resume" in reply or "role" in reply
            await db.commit()
            drafts = await db.scalar(
                select(func.count()).select_from(PendingOutreach)
                .where(PendingOutreach.user_id == searcher.id))
            assert drafts == 0
            events = await db.scalar(
                select(func.count()).select_from(SearchEvent)
                .where(SearchEvent.user_id == searcher.id))
            assert events == 0
        finally:
            await _cleanup(db, ids)


@pytest.mark.asyncio
async def test_vague_dating_search_asks_instead_of_searching(monkeypatch):
    from app.ai.gateway import AIGateway

    async def _boom(self, messages, **kw):
        raise RuntimeError("model down")

    monkeypatch.setattr(AIGateway, "chat", _boom)
    await db_engine.dispose()
    async with SessionLocal() as db:
        searcher = await _provision(db, "Vague Dater", DRUMMER.format(name="Vague Dater"))
        await db.commit()
        try:
            engine = PersonalAgentEngine(db=db)
            result = await engine.process_chat_message(searcher, "find me someone to date")
            meta = result["assistant_message"]["metadata"]
            assert meta.get("underspecified_search") is True
            assert meta.get("matched_candidates") in ([], None)
        finally:
            await _cleanup(db, [searcher.id])


@pytest.mark.asyncio
async def test_concrete_search_with_candidates_skips_model_reply(monkeypatch):
    # A concrete search with picks uses the deterministic shortlist reply; the
    # conversational model layer only runs on dead ends (no candidates / vague ask).
    from app.ai.gateway import AIGateway

    async def _boom(self, messages, **kw):
        raise AssertionError("chat model should not be called when candidates were found")

    monkeypatch.setattr(AIGateway, "chat", _boom)
    await db_engine.dispose()
    async with SessionLocal() as db:
        searcher = await _provision(db, "Model Searcher", DRUMMER.format(name="Model Searcher"))
        cand = await _provision(db, "Model Candidate", DRUMMER.format(name="Model Candidate"))
        await db.commit()
        ids = [searcher.id, cand.id]
        try:
            engine = PersonalAgentEngine(db=db)
            result = await engine.process_chat_message(searcher, "find me jazz drummers in Berlin")
            content = result["assistant_message"]["content"]
            assert "Nothing has been sent" in content
            matched = result["assistant_message"]["metadata"].get("matched_candidates") or []
            assert matched
        finally:
            await _cleanup(db, ids)


@pytest.mark.asyncio
async def test_chat_resume_paste_no_longer_imports():
    await db_engine.dispose()
    async with SessionLocal() as db:
        user = await _provision(db, "Resume Importer", DRUMMER.format(name="Resume Importer"))
        await db.commit()
        try:
            engine = PersonalAgentEngine(db=db)
            text = (
                "import my resume: Senior Rust engineer, 6+ years experience, remote, "
                "based in Berlin, available immediately, no sponsorship needed, $120k"
            )
            # File-upload only: a resume pasted in chat must NOT be imported.
            result = await engine.process_chat_message(user, text)
            meta = result["assistant_message"]["metadata"]
            assert meta.get("resume_imported") is not True
            await db.commit()
            profile = await engine.ensure_profile(user)
            assert profile.seniority is None
            skills = [str(s).lower() for s in (profile.structured_data or {}).get("skills") or []]
            assert "rust" not in skills
        finally:
            await _cleanup(db, [user.id])
