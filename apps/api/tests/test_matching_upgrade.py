"""Matching upgrade regression tests: bilateral fit, multi-intent, feedback loop."""

import uuid
from datetime import date, datetime, timezone
from types import SimpleNamespace

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select

from app.agent.bilateral import blended_rank_score, recipient_fit_score
from app.agent.engine import PersonalAgentEngine
from app.agent.intents import split_multi_intent_query
from app.agent.protocol import SenderEvaluationBatch
from app.agent.text import build_search_criteria_variants
from app.api.deps import provision_user_records
from app.core.database import SessionLocal, engine as db_engine
from app.core.security import create_token
from app.main import app
from app.models.entities import (
    Conversation,
    ConversationMessage,
    IntroductionRequest,
    Profile,
    User,
)


async def _provision(db, name: str, markdown: str | None = None) -> User:
    user = await provision_user_records(
        db,
        email=f"mq-{uuid.uuid4().hex[:10]}@test.local",
        display_name=name,
        password_hash="x",
    )
    user.email_verified_at = datetime.now(timezone.utc)
    user.adult_attested_at = datetime.now(timezone.utc)
    user.date_of_birth = date(1992, 3, 1)
    await db.flush()
    if markdown:
        profile = await db.scalar(select(Profile).where(Profile.user_id == user.id))
        profile.headline = markdown.splitlines()[1].lstrip("> ").strip() if len(markdown.splitlines()) > 1 else ""
        profile.profile_markdown = markdown
        profile.profile_approved = True
    await db.flush()
    return user


def _auth(user: User) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_token(user.id, email=user.email)}"}


async def _make_request(db, sender: User, recipient: User) -> IntroductionRequest:
    row = IntroductionRequest(
        sender_id=sender.id,
        recipient_id=recipient.id,
        sender_name=sender.display_name,
        sender_agent_handle=sender.agent_handle,
        recipient_name=recipient.display_name,
        recipient_agent_handle=recipient.agent_handle,
        search_intent="find someone",
        search_criteria={},
        sender_profile_md="# Sender\n",
        sender_reason="Shared interests.",
        sender_match_score=80,
        compatibility_score=80,
        compatibility_explanation="Shared interests.",
        compatibility_breakdown={},
        status="pending",
    )
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return row


async def _cleanup(db, users: list[User]) -> None:
    ids = [u.id for u in users]
    await db.execute(
        delete(ConversationMessage).where(ConversationMessage.sender_id.in_(ids))
    )
    await db.execute(
        delete(Conversation)
        .where((Conversation.user_a_id.in_(ids)) | (Conversation.user_b_id.in_(ids)))
        .execution_options(synchronize_session=False)
    )
    await db.execute(
        delete(IntroductionRequest).where(
            (IntroductionRequest.sender_id.in_(ids)) | (IntroductionRequest.recipient_id.in_(ids))
        )
    )
    for user in users:
        existing = await db.get(User, user.id)
        if existing:
            await db.delete(existing)
    await db.commit()


# ---------------- bilateral fit ----------------

def _sender_profile():
    return SimpleNamespace(
        headline="Backend engineer in Berlin",
        profile_markdown=(
            "# Sender\n> Backend engineer in Berlin\n\n## Summary\n"
            "Backend engineer in Berlin who loves hiking and jazz.\n"
        ),
        structured_data={"location": "Berlin", "skills": ["Python"], "interests": ["hiking", "jazz"]},
    )


def test_bilateral_fit_rewards_recipient_open_to_sender():
    sender = SimpleNamespace(date_of_birth=date(1992, 3, 1))
    sender_profile = _sender_profile()
    good = SimpleNamespace(remote_preference="")
    good_profile = SimpleNamespace(headline="Hiker", profile_markdown="# Good\nLives in Berlin.")
    good_data = {
        "location": "Berlin",
        "looking_for": ["Looking for friends who enjoy hiking and jazz"],
    }
    bad_profile = SimpleNamespace(headline="Chef", profile_markdown="# Bad\nLives in Tokyo.")
    bad_data = {
        "location": "Tokyo",
        "looking_for": ["Looking for a woman to date who is a chef"],
    }
    good_res = recipient_fit_score(
        sender,
        sender_profile,
        good,
        good_profile,
        recipient_structured=good_data,
        intent_kind="peer",
        query_text="find friends who hike",
    )
    bad_res = recipient_fit_score(
        sender,
        sender_profile,
        good,
        bad_profile,
        recipient_structured=bad_data,
        intent_kind="peer",
        query_text="find friends who hike",
    )
    assert good_res["used_preferences"] is True
    assert good_res["recipient_relevant"] is True
    assert good_res["score"] >= 70
    assert bad_res["recipient_relevant"] is False
    assert bad_res["score"] <= 35
    assert good_res["score"] > bad_res["score"]


def test_bilateral_fit_neutral_when_recipient_has_no_preferences():
    sender = SimpleNamespace()
    res = recipient_fit_score(
        sender,
        _sender_profile(),
        SimpleNamespace(remote_preference=""),
        SimpleNamespace(headline="", profile_markdown=""),
        recipient_structured={"location": "Berlin"},
        intent_kind="peer",
        query_text="find friends",
    )
    assert res["used_preferences"] is False
    assert res["score"] == 55


def test_blended_rank_score():
    assert blended_rank_score(90, 90) == 90
    assert blended_rank_score(90, 20) < blended_rank_score(80, 80)
    assert blended_rank_score(75, 90) == 80


# ---------------- multi-intent ----------------

def test_split_multi_intent_query_and_criteria_variants():
    utterance = "I want to meet friends, potential partners (relationship) & investors"
    segments = split_multi_intent_query(utterance)
    assert len(segments) == 3
    assert [kind for kind, _direction, _text in segments] == ["peer", "dating", "peer"]
    variants = build_search_criteria_variants(utterance)
    assert [v.intent_kind for v in variants] == ["peer", "dating", "peer"]
    assert "friends" in variants[0].intent_summary
    assert "partners" in variants[1].intent_summary
    assert "investors" in variants[2].intent_summary
    # A normal single query with a conjunction does not get shredded.
    single = split_multi_intent_query("find me a backend engineer in Berlin and remote")
    assert len(single) == 1


@pytest.mark.asyncio
async def test_multi_intent_search_returns_balanced_matches(monkeypatch):
    await db_engine.dispose()
    monkeypatch.setattr("app.agent.engine.embeddings_available", lambda _settings: False)

    class _EmptyGateway:
        async def structured_output(self, _messages, _schema, **_kwargs):
            return SenderEvaluationBatch(selected_matches=[], agent_summary_to_user="")

    monkeypatch.setattr(PersonalAgentEngine, "_gateway", lambda self, _uid, _op: _EmptyGateway())

    async with SessionLocal() as db:
        sender = await _provision(
            db,
            "Multi Sender",
            "# Multi Sender\n> Product designer in Berlin\n\n## Summary\n"
            "Product designer in Berlin who loves hiking, jazz and zxqwoodworking.\n",
        )
        friend = await _provision(
            db,
            "Friend Cand",
            "# Friend Cand\n> Hiker in Berlin\n\n## Summary\n"
            "Loves hiking, jazz and zxqwoodworking. Looking for friends to explore trails with.\n",
        )
        partner = await _provision(
            db,
            "Partner Cand",
            "# Partner Cand\n> Designer in Berlin\n\n## Summary\n"
            "Product designer in Berlin who loves zxqwoodworking. Looking for a serious relationship partner.\n",
        )
        partner.dating_open = True
        await db.flush()
        user_ids = [sender.id, friend.id, partner.id]
        engine = PersonalAgentEngine(db=db)
        sender_profile = await engine.ensure_profile(sender)
        criteria = build_search_criteria_variants(
            "I want to meet friends who love zxqwoodworking, "
            "potential partners (relationship) who love zxqwoodworking "
            "& investors who love zxqwoodworking",
            max_results=2,
        )
        found, _summary = await engine.discover_and_rank_candidates(
            sender=sender,
            sender_profile=sender_profile,
            criteria=criteria[0],
            criteria_variants=criteria,
        )
        funnel = engine._last_funnel
        ids = {c["recipient_user_id"] for c in found}
        await db.rollback()
        try:
            assert funnel["multi_intent"] is True
            assert "peer" in funnel["intents"] and "dating" in funnel["intents"]
            assert ids == {str(friend.id), str(partner.id)}
        finally:
            async with SessionLocal() as clean:
                await _cleanup(clean, [sender, friend, partner])


# ---------------- feedback loop API ----------------

@pytest.mark.asyncio
async def test_decline_reason_and_outcome_feedback_flow():
    await db_engine.dispose()
    async with SessionLocal() as db:
        sender = await _provision(db, "Loop Sender")
        recipient = await _provision(db, "Loop Recipient")
        stranger = await _provision(db, "Loop Stranger")
        req_declined = await _make_request(db, sender, recipient)
        user_ids = [sender.id, recipient.id, stranger.id]
    try:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test", timeout=60.0
        ) as client:
            # Invalid decline reason is rejected without consuming the request.
            bad = await client.post(
                f"/api/requests/{req_declined.id}/respond",
                json={"decision": "declined", "decline_reason": "bogus"},
                headers=_auth(recipient),
            )
            assert bad.status_code == 400
            declined = await client.post(
                f"/api/requests/{req_declined.id}/respond",
                json={"decision": "declined", "decline_reason": "too_far"},
                headers=_auth(recipient),
            )
            assert declined.status_code == 200, declined.text
            assert declined.json()["request"]["decline_reason"] == "too_far"

            # A second pending request becomes possible after the first is resolved.
            async with SessionLocal() as db:
                req_accepted = await _make_request(db, sender, recipient)

            # Outcome feedback requires an accepted request and a participant.
            pending_outcome = await client.post(
                f"/api/requests/{req_accepted.id}/outcome",
                json={"outcome": "met"},
                headers=_auth(recipient),
            )
            assert pending_outcome.status_code == 409

            accepted = await client.post(
                f"/api/requests/{req_accepted.id}/respond",
                json={"decision": "accepted"},
                headers=_auth(recipient),
            )
            assert accepted.status_code == 200, accepted.text

            stranger_res = await client.post(
                f"/api/requests/{req_accepted.id}/outcome",
                json={"outcome": "met"},
                headers=_auth(stranger),
            )
            assert stranger_res.status_code == 404
            invalid_outcome = await client.post(
                f"/api/requests/{req_accepted.id}/outcome",
                json={"outcome": "nonsense"},
                headers=_auth(sender),
            )
            assert invalid_outcome.status_code == 400
            outcome = await client.post(
                f"/api/requests/{req_accepted.id}/outcome",
                json={"outcome": "met"},
                headers=_auth(sender),
            )
            assert outcome.status_code == 200, outcome.text
            assert outcome.json()["outcome_feedback"] == "met"

            convs = await client.get("/api/conversations", headers=_auth(recipient))
            assert convs.status_code == 200
            item = convs.json()["conversations"][0]
            assert item["request_id"] == str(req_accepted.id)
            assert item["outcome_feedback"] == "met"

        async with SessionLocal() as check:
            row = await check.get(IntroductionRequest, req_declined.id)
            assert row.decline_reason == "too_far"
            accepted_row = await check.get(IntroductionRequest, req_accepted.id)
            assert accepted_row.outcome_feedback == "met"
    finally:
        async with SessionLocal() as clean:
            await clean.execute(
                delete(IntroductionRequest).where(
                    (IntroductionRequest.sender_id.in_(user_ids))
                    | (IntroductionRequest.recipient_id.in_(user_ids))
                )
            )
            await clean.execute(delete(Conversation).where(Conversation.user_a_id.in_(user_ids)))
            await clean.execute(delete(ConversationMessage).where(ConversationMessage.sender_id.in_(user_ids)))
            for uid in user_ids:
                user = await clean.get(User, uid)
                if user:
                    await clean.delete(user)
            await clean.commit()
