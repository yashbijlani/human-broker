"""P0.3 audit remediation: search/impression audit log, discovery quota, verified-to-search."""

import hashlib
import uuid
from datetime import date, datetime, timezone

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, func, select

from app.agent.engine import PersonalAgentEngine
from app.api.deps import provision_user_records
from app.core.config import get_settings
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

COMPLETE = "# {name}\n\nJazz drummer in Berlin who loves live improvisation and vinyl records.\n"
SEARCHER_MD = "# Searcher\n\nProduct designer in Berlin who loves electronic music and typography.\n"


async def _provision(
    db,
    name: str,
    markdown: str | None = None,
    *,
    verified: bool = True,
) -> User:
    user = await provision_user_records(
        db, f"auditp03-{uuid.uuid4().hex[:10]}@test.local", name, password_hash="x"
    )
    if verified:
        user.email_verified_at = datetime.now(timezone.utc)
    user.date_of_birth = date(1992, 3, 1)
    user.adult_attested_at = datetime.now(timezone.utc)
    if markdown is not None:
        profile = await PersonalAgentEngine(db=db).ensure_profile(user)
        profile.profile_markdown = markdown
        profile.headline = markdown.splitlines()[0][:120] if markdown else ""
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


@pytest.mark.asyncio
async def test_search_records_event_and_impressions():
    await db_engine.dispose()
    async with SessionLocal() as db:
        searcher = await _provision(db, "Searcher", SEARCHER_MD)
        cand = await _provision(db, "Drummer One", COMPLETE.format(name="Drummer One"))
        ids = [searcher.id, cand.id]
        try:
            engine = PersonalAgentEngine(db=db)
            out = await engine.process_chat_message(
                user=searcher, content="find me jazz drummers in Berlin"
            )
            meta = out["assistant_message"]["metadata"]
            assert meta.get("matched_candidates"), meta

            await db.flush()
            event = await db.scalar(
                select(SearchEvent).where(SearchEvent.user_id == searcher.id)
            )
            assert event is not None
            assert event.result_count >= 1
            assert str(cand.id) in (event.result_user_ids or [])
            # Raw query text is never stored — hash only.
            expected = hashlib.sha256(
                "find me jazz drummers in berlin".encode()
            ).hexdigest()
            assert event.query_hash == expected

            impressions = (
                await db.scalars(
                    select(ProfileImpression).where(
                        ProfileImpression.viewer_id == searcher.id,
                        ProfileImpression.profile_user_id == cand.id,
                    )
                )
            ).all()
            assert len(impressions) == 1
            assert impressions[0].search_event_id == event.id
        finally:
            await db.rollback()
        await _cleanup(db, ids)


@pytest.mark.asyncio
async def test_discovery_quota_blocks_after_cap(monkeypatch):
    await db_engine.dispose()
    monkeypatch.setattr(get_settings(), "discovery_daily_search_cap", 2)
    async with SessionLocal() as db:
        searcher = await _provision(db, "Searcher", SEARCHER_MD)
        cand = await _provision(db, "Drummer Two", COMPLETE.format(name="Drummer Two"))
        ids = [searcher.id, cand.id]
        try:
            engine = PersonalAgentEngine(db=db)
            out = await engine.process_chat_message(
                user=searcher, content="find me jazz drummers in Berlin"
            )
            assert out["assistant_message"]["metadata"].get("matched_candidates")
            # Second identical search: picks already in the draft are excluded, so
            # the result may be empty — but the search still runs and is recorded.
            await engine.process_chat_message(
                user=searcher, content="find me jazz drummers in Berlin"
            )
            await db.flush()
            out = await engine.process_chat_message(
                user=searcher, content="find me jazz drummers in Berlin"
            )
            meta = out["assistant_message"]["metadata"]
            assert meta.get("discovery_quota_exceeded") is True
            assert meta.get("matched_candidates") == []
            count = await db.scalar(
                select(func.count()).select_from(SearchEvent).where(
                    SearchEvent.user_id == searcher.id
                )
            )
            assert count == 2  # blocked attempt does not consume/record
        finally:
            await db.rollback()
        await _cleanup(db, ids)


@pytest.mark.asyncio
async def test_unverified_user_cannot_search():
    await db_engine.dispose()
    async with SessionLocal() as db:
        searcher = await _provision(db, "Unverified", SEARCHER_MD, verified=False)
        # provision_user_records auto-verifies in DEBUG; force the unverified state.
        searcher.email_verified_at = None
        await db.flush()
        cand = await _provision(db, "Drummer Three", COMPLETE.format(name="Drummer Three"))
        ids = [searcher.id, cand.id]
        try:
            engine = PersonalAgentEngine(db=db)
            out = await engine.process_chat_message(
                user=searcher, content="find me jazz drummers in Berlin"
            )
            meta = out["assistant_message"]["metadata"]
            assert meta.get("email_unverified") is True
            assert meta.get("matched_candidates") == []
            assert "verif" in out["assistant_message"]["content"].lower()
            count = await db.scalar(
                select(func.count()).select_from(SearchEvent).where(
                    SearchEvent.user_id == searcher.id
                )
            )
            assert count == 0
        finally:
            await db.rollback()
        await _cleanup(db, ids)


@pytest.mark.asyncio
async def test_empty_search_still_recorded():
    await db_engine.dispose()
    async with SessionLocal() as db:
        searcher = await _provision(db, "Searcher", SEARCHER_MD)
        ids = [searcher.id]
        try:
            engine = PersonalAgentEngine(db=db)
            await engine.process_chat_message(
                user=searcher,
                content="find me underwater basket weavers in Ulaanbaatar",
            )
            await db.flush()
            event = await db.scalar(
                select(SearchEvent).where(SearchEvent.user_id == searcher.id)
            )
            assert event is not None
            assert event.result_count == 0
        finally:
            await db.rollback()
        await _cleanup(db, ids)


@pytest.mark.asyncio
async def test_who_found_me_lists_viewer_only_for_owner():
    await db_engine.dispose()
    async with SessionLocal() as db:
        searcher = await _provision(db, "Searcher", SEARCHER_MD)
        cand = await _provision(db, "Drummer Four", COMPLETE.format(name="Drummer Four"))
        bystander = await _provision(db, "Bystander", SEARCHER_MD)
        ids = [searcher.id, cand.id, bystander.id]
        try:
            engine = PersonalAgentEngine(db=db)
            await engine.process_chat_message(
                user=searcher, content="find me jazz drummers in Berlin"
            )
            await db.flush()
            await db.commit()

            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                r = await client.get(
                    "/api/account/who-found-me",
                    headers={"Authorization": f"Bearer {create_token(cand.id, email=cand.email)}"},
                )
                assert r.status_code == 200, r.text
                rows = r.json()["viewers"]
                assert len(rows) == 1
                assert rows[0]["user_id"] == str(searcher.id)
                assert rows[0]["times_found"] >= 1

                r2 = await client.get(
                    "/api/account/who-found-me",
                    headers={"Authorization": f"Bearer {create_token(bystander.id, email=bystander.email)}"},
                )
                assert r2.status_code == 200
                assert r2.json()["viewers"] == []

                r3 = await client.get("/api/account/who-found-me")
                assert r3.status_code == 401
        finally:
            await db.rollback()
        await _cleanup(db, ids)
