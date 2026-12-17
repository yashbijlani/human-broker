"""P0.1/P0.2 audit remediation: completeness-gated discovery, server-authoritative intent."""

import uuid
from datetime import date, datetime, timezone

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete

from app.agent.engine import PersonalAgentEngine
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
    User,
)


async def _provision(
    db,
    name: str,
    markdown: str | None = None,
    *,
    approved: bool = True,
    dating_open: bool = False,
    recruiter_open: bool = False,
) -> User:
    user = await provision_user_records(
        db, f"auditp0-{uuid.uuid4().hex[:10]}@test.local", name, password_hash="x"
    )
    user.email_verified_at = datetime.now(timezone.utc)
    user.date_of_birth = date(1992, 3, 1)
    user.adult_attested_at = datetime.now(timezone.utc)
    user.dating_open = dating_open
    user.open_to_recruiter_contact = recruiter_open
    if markdown is not None:
        profile = await PersonalAgentEngine(db=db).ensure_profile(user)
        profile.profile_markdown = markdown
        profile.headline = markdown.splitlines()[0][:120] if markdown else ""
        profile.profile_approved = approved
    await db.flush()
    return user


async def _cleanup(db, user_ids: list[uuid.UUID]) -> None:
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


COMPLETE = "# {name}\n\nJazz drummer in Berlin who loves live improvisation and vinyl records."


@pytest.mark.asyncio
async def test_blank_profile_never_discoverable_or_topped_up():
    await db_engine.dispose()
    async with SessionLocal() as db:
        searcher = await _provision(db, "Searcher One", COMPLETE.format(name="Searcher One"))
        blank = await _provision(db, "Blank Person")  # untouched init template
        complete = await _provision(db, "Complete Person", COMPLETE.format(name="Complete Person"))
        await db.commit()
        ids = [searcher.id, blank.id, complete.id]
        try:
            engine = PersonalAgentEngine(db=db)
            profile = await engine.ensure_profile(searcher)
            criteria = build_search_criteria("jazz drummers in Berlin", max_results=5)
            selected, _ = await engine.discover_and_rank_candidates(searcher, profile, criteria)
            got = {c["recipient_user_id"] for c in selected}
            assert str(blank.id) not in got
            assert str(complete.id) in got
        finally:
            await _cleanup(db, ids)


@pytest.mark.asyncio
async def test_complete_but_unapproved_profile_is_discoverable():
    await db_engine.dispose()
    async with SessionLocal() as db:
        searcher = await _provision(db, "Searcher Two", COMPLETE.format(name="Searcher Two"))
        cand = await _provision(
            db, "Una Unapproved", COMPLETE.format(name="Una Unapproved"), approved=False
        )
        await db.commit()
        try:
            engine = PersonalAgentEngine(db=db)
            profile = await engine.ensure_profile(searcher)
            criteria = build_search_criteria("jazz drummers in Berlin", max_results=5)
            selected, _ = await engine.discover_and_rank_candidates(searcher, profile, criteria)
            assert str(cand.id) in {c["recipient_user_id"] for c in selected}
        finally:
            await _cleanup(db, [searcher.id, cand.id])


@pytest.mark.asyncio
async def test_dispatch_to_incomplete_recipient_has_no_recipient_summary():
    await db_engine.dispose()
    async with SessionLocal() as db:
        sender = await _provision(db, "Sender Three", COMPLETE.format(name="Sender Three"))
        blank = await _provision(db, "Blank Recipient")
        await db.commit()
        try:
            engine = PersonalAgentEngine(db=db)
            profile = await engine.ensure_profile(sender)
            reqs = await engine.prepare_outreach(
                sender=sender,
                sender_profile=profile,
                search_intent="find jazz people in Berlin",
                search_criteria={"intent_summary": "jazz"},
                candidates=[
                    {"recipient_user_id": str(blank.id), "match_score": 80, "sender_reason": "jazz"}
                ],
            )
            await db.commit()
            assert len(reqs) == 1
            assert reqs[0].recipient_profile_summary == {}
        finally:
            await _cleanup(db, [sender.id, blank.id])


@pytest.mark.asyncio
async def test_blank_own_profile_search_prompts_elicitation_no_draft():
    await db_engine.dispose()
    async with SessionLocal() as db:
        blank = await _provision(db, "Blank Searcher")
        other = await _provision(db, "Other Person", COMPLETE.format(name="Other Person"))
        await db.commit()
        try:
            engine = PersonalAgentEngine(db=db)
            result = await engine.process_chat_message(blank, "find me jazz drummers in Berlin")
            meta = result["assistant_message"]["metadata"]
            assert meta.get("profile_incomplete") is True
            assert meta.get("matched_candidates") == []
            assert "The more information you give me about yourself, the better" in (
                result["assistant_message"]["content"]
            )
            from sqlalchemy import func, select

            count = await db.scalar(
                select(func.count()).select_from(PendingOutreach).where(
                    PendingOutreach.user_id == blank.id
                )
            )
            assert count == 0
        finally:
            await _cleanup(db, [blank.id, other.id])


@pytest.mark.asyncio
async def test_stored_peer_criteria_cannot_bypass_dating_or_recruiter_consent():
    await db_engine.dispose()
    async with SessionLocal() as db:
        sender = await _provision(db, "Sender Five", COMPLETE.format(name="Sender Five"))
        dater = await _provision(
            db, "Dater Five", COMPLETE.format(name="Dater Five"), dating_open=False
        )
        cand = await _provision(
            db, "Cand Five", COMPLETE.format(name="Cand Five"), recruiter_open=False
        )
        cand_open = await _provision(
            db, "Cand Open", COMPLETE.format(name="Cand Open"), recruiter_open=True
        )
        await db.commit()
        ids = [sender.id, dater.id, cand.id, cand_open.id]
        stored_peer = {"intent_summary": "x", "intent_kind": "peer", "hiring_direction": ""}
        try:
            engine = PersonalAgentEngine(db=db)
            profile = await engine.ensure_profile(sender)
            reqs = await engine.prepare_outreach(
                sender=sender,
                sender_profile=profile,
                search_intent="find me a woman to date in Berlin",
                search_criteria=stored_peer,
                candidates=[
                    {"recipient_user_id": str(dater.id), "match_score": 80, "sender_reason": "x"}
                ],
            )
            assert reqs == []
            reqs = await engine.prepare_outreach(
                sender=sender,
                sender_profile=profile,
                search_intent="we are hiring a Rust engineer for our team",
                search_criteria=stored_peer,
                candidates=[
                    {"recipient_user_id": str(cand.id), "match_score": 80, "sender_reason": "x"},
                    {"recipient_user_id": str(cand_open.id), "match_score": 80, "sender_reason": "x"},
                ],
            )
            assert [str(r.recipient_id) for r in reqs] == [str(cand_open.id)]
        finally:
            await _cleanup(db, ids)


@pytest.mark.asyncio
async def test_external_packet_endpoint_is_gone():
    await db_engine.dispose()
    async with SessionLocal() as db:
        user = await _provision(db, "Packet User", COMPLETE.format(name="Packet User"))
        await db.commit()
        uid = user.id
        try:
            headers = {"Authorization": f"Bearer {create_token(uid)}"}
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                res = await client.post("/api/agent/external-packet", json={}, headers=headers)
            assert res.status_code == 404
        finally:
            await _cleanup(db, [uid])
