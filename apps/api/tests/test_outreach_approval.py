"""Outreach is a draft until the human sends it, and drafts can be refined in chat."""

import json
import re
import uuid

import pytest
from sqlalchemy import func, select

from app.agent.engine import PersonalAgentEngine
from app.agent.protocol import (
    OutgoingDraftSelection,
    SenderCandidateMatch,
    SenderEvaluationBatch,
)
from app.agent.protocol import ProfileStructuredData
from app.agent.text import classify_user_message, requested_result_count
from app.agent.wiki import MAX_PROFILE_CHARS, apply_profile_budget
from app.api.deps import provision_user_records
from app.core.database import SessionLocal, engine as db_engine
from app.models.entities import (
    PENDING_OUTREACH_STATUS,
    IntroductionRequest,
    PendingOutreach,
    Profile,
    User,
)


DRAFT_QUERY = "find me zygomorphic musicians"


class _DraftGateway:
    def __init__(self):
        self.filter_ids: list[str] | None = None

    async def structured_output(self, messages, schema, **_kwargs):
        if schema is SenderEvaluationBatch:
            raw = re.search(r"CANDIDATES_JSON:\s*(\[.*\])", messages[-1].content, re.S)
            candidates = json.loads(raw.group(1)) if raw else []
            return SenderEvaluationBatch(
                selected_matches=[
                    SenderCandidateMatch(
                        candidate_user_id=item["user_id"],
                        match_score=80,
                        should_request_intro=True,
                        sender_reason="Shared interest in music.",
                    )
                    for item in candidates
                ],
                agent_summary_to_user="",
            )
        if schema is OutgoingDraftSelection:
            return OutgoingDraftSelection(matching_candidate_ids=self.filter_ids or [])
        raise AssertionError(f"unexpected schema: {schema}")


@pytest.fixture(autouse=True)
async def _purge_stale_draft_users():
    async def wipe():
        async with SessionLocal() as db:
            users = (
                await db.scalars(select(User).where(User.email.like("draft-%")))
            ).all()
            for user in users:
                await db.delete(user)
            await db.commit()

    await wipe()
    yield
    await wipe()


@pytest.fixture
def gateway(monkeypatch):
    await_engine = PersonalAgentEngine

    class _Wrapper:
        pass

    instance = _DraftGateway()
    monkeypatch.setattr(
        await_engine, "_gateway", lambda self, _uid, _op: instance
    )
    monkeypatch.setattr("app.agent.engine.embeddings_available", lambda _s: False)
    return instance


async def _seed(db, *, candidates: int = 2, approved: bool = True, auto_send: bool = False):
    sender = await provision_user_records(
        db,
        email=f"draft-sender-{uuid.uuid4().hex[:8]}@test.local",
        display_name="Draft Sender",
        password_hash="x",
    )
    sender_profile = await db.scalar(select(Profile).where(Profile.user_id == sender.id))
    sender_profile.profile_approved = approved
    # Search requires a complete own profile (audit P0.1): give the sender a real one.
    sender_profile.profile_markdown = (
        "# Draft Sender\n> Musician and jam organizer\n\n"
        "## Summary\nBerlin musician looking to jam with other musicians.\n"
    )
    sender_profile.headline = "Musician and jam organizer"
    sender.auto_send_outreach = auto_send

    people = []
    for index in range(candidates):
        person = await provision_user_records(
            db,
            email=f"draft-cand-{index}-{uuid.uuid4().hex[:6]}@test.local",
            display_name=["Nadia Quist", "Kofi Grimald", "Lena Voss"][index],
            password_hash="x",
        )
        profile = await db.scalar(select(Profile).where(Profile.user_id == person.id))
        profile.headline = "Zygomorphic musician"
        profile.profile_markdown = (
            f"# {person.display_name}\n> Zygomorphic musician\n\n"
            "## Summary\nTouring zygomorphic musician in Berlin looking to jam.\n"
        )
        people.append(person)
    await db.flush()
    return sender, people


def _stub_discovery(monkeypatch, people):
    async def fake(self, **_kwargs):
        return (
            [
                {
                    "recipient_user_id": str(person.id),
                    "recipient_name": person.display_name,
                    "recipient_agent_handle": person.agent_handle,
                    "recipient_headline": "Zygomorphic musician",
                    "match_score": 80,
                    "sender_reason": "Shared interest in music.",
                }
                for person in people
            ],
            "I found the people you asked about.",
        )

    monkeypatch.setattr(
        PersonalAgentEngine, "discover_and_rank_candidates", fake
    )


async def _cleanup(user_ids):
    async with SessionLocal() as db:
        for user_id in user_ids:
            user = await db.get(User, user_id)
            if user is not None:
                await db.delete(user)
        await db.commit()


def test_oversized_profile_output_is_rebuilt_within_budget():
    bullets = "\n".join(
        f"- Interest number {index} with a great deal of supporting detail "
        + "x" * 200
        for index in range(60)
    )
    markdown = (
        "# Ada Lovelace\n> Mathematician\n\n## Summary\n"
        + "Ada writes about engines. " * 60
        + "\n\n## Interests & Curiosity\n"
        + bullets
    )
    assert len(markdown) > MAX_PROFILE_CHARS
    out = apply_profile_budget(
        markdown,
        display_name="Ada Lovelace",
        structured=ProfileStructuredData(
            interests=[f"Interest number {i}" for i in range(60)]
        ),
    )
    assert len(out) <= MAX_PROFILE_CHARS
    assert out.startswith("# Ada Lovelace")


def test_count_understands_recommendations():
    assert requested_result_count("give me 10 recommendations") == 10
    assert requested_result_count("show me three suggestions") == 3
    assert requested_result_count("give me 8") == 8


def test_draft_instructions_are_classified_only_when_a_draft_exists():
    assert (
        classify_user_message("drop Nadia", has_pending_outreach=True).intent
        == "manage_outgoing"
    )
    assert classify_user_message("drop Nadia").intent != "manage_outgoing"
    # A new search is not an edit of the current shortlist.
    assert (
        classify_user_message(
            "send an introduction to Maya", has_pending_outreach=True
        ).intent
        != "manage_outgoing"
    )


@pytest.mark.asyncio
async def test_approved_user_still_gets_a_draft_not_a_send(gateway, monkeypatch):
    await db_engine.dispose()
    async with SessionLocal() as db:
        sender, people = await _seed(db)
        user_ids = [sender.id, *(p.id for p in people)]
        _stub_discovery(monkeypatch, people)
        try:
            engine = PersonalAgentEngine(db=db)
            out = await engine.process_chat_message(
                user=sender, content=DRAFT_QUERY
            )
            response = out["assistant_message"]["content"]
            meta = out["assistant_message"]["metadata"]
            assert "Nothing has been sent" in response
            assert meta.get("pending_outreach_id")
            assert not meta.get("dispatched_requests")

            draft = await db.scalar(
                select(PendingOutreach).where(PendingOutreach.user_id == sender.id)
            )
            assert draft is not None
            assert draft.status == PENDING_OUTREACH_STATUS
            assert len(draft.selected_candidates) == 2
            sent = await db.scalar(
                select(func.count())
                .select_from(IntroductionRequest)
                .where(IntroductionRequest.sender_id == sender.id)
            )
            assert sent == 0
        finally:
            await db.rollback()
        await _cleanup(user_ids)


@pytest.mark.asyncio
async def test_auto_send_preference_dispatches_immediately(gateway, monkeypatch):
    await db_engine.dispose()
    async with SessionLocal() as db:
        sender, people = await _seed(db, auto_send=True)
        user_ids = [sender.id, *(p.id for p in people)]
        _stub_discovery(monkeypatch, people)
        try:
            engine = PersonalAgentEngine(db=db)
            out = await engine.process_chat_message(
                user=sender, content=DRAFT_QUERY
            )
            meta = out["assistant_message"]["metadata"]
            assert len(meta.get("dispatched_requests", [])) == 2
            draft = await db.scalar(
                select(PendingOutreach).where(PendingOutreach.user_id == sender.id)
            )
            assert draft is None
        finally:
            await db.rollback()
        await _cleanup(user_ids)


@pytest.mark.asyncio
async def test_draft_can_be_trimmed_by_name_and_sent_from_chat(gateway, monkeypatch):
    await db_engine.dispose()
    async with SessionLocal() as db:
        sender, people = await _seed(db)
        user_ids = [sender.id, *(p.id for p in people)]
        _stub_discovery(monkeypatch, people)
        try:
            engine = PersonalAgentEngine(db=db)
            await engine.process_chat_message(user=sender, content=DRAFT_QUERY)

            dropped_name = people[0].display_name
            out = await engine.process_chat_message(
                user=sender, content=f"drop {dropped_name}"
            )
            assert "Dropped 1" in out["assistant_message"]["content"]
            draft = await db.scalar(
                select(PendingOutreach).where(PendingOutreach.user_id == sender.id)
            )
            remaining = {c["recipient_user_id"] for c in draft.selected_candidates}
            assert remaining == {str(people[1].id)}

            out = await engine.process_chat_message(user=sender, content="send them")
            assert "Sent 1 introduction request" in out["assistant_message"]["content"]
            assert len(out["assistant_message"]["metadata"]["dispatched_requests"]) == 1
            await db.flush()
            assert draft.status == "dispatched"
            sent = (
                await db.scalars(
                    select(IntroductionRequest).where(
                        IntroductionRequest.sender_id == sender.id
                    )
                )
            ).all()
            assert len(sent) == 1
            assert sent[0].recipient_id == people[1].id
        finally:
            await db.rollback()
        await _cleanup(user_ids)


@pytest.mark.asyncio
async def test_draft_can_be_filtered_by_criterion(gateway, monkeypatch):
    await db_engine.dispose()
    async with SessionLocal() as db:
        sender, people = await _seed(db)
        user_ids = [sender.id, *(p.id for p in people)]
        _stub_discovery(monkeypatch, people)
        try:
            engine = PersonalAgentEngine(db=db)
            await engine.process_chat_message(user=sender, content=DRAFT_QUERY)
            gateway.filter_ids = [str(people[1].id)]

            out = await engine.process_chat_message(
                user=sender, content="keep only the designers"
            )
            assert "Kept 1 of 2" in out["assistant_message"]["content"]
            draft = await db.scalar(
                select(PendingOutreach).where(PendingOutreach.user_id == sender.id)
            )
            assert [c["recipient_user_id"] for c in draft.selected_candidates] == [
                str(people[1].id)
            ]
        finally:
            await db.rollback()
        await _cleanup(user_ids)
