"""Gender in profiles, draft routing for "that list", and the compact ranking payload."""

import re
import uuid

import pytest
from sqlalchemy import select

from app.agent.engine import (
    PersonalAgentEngine,
    _compact_candidate,
    _profile_gender,
)
from app.agent.protocol import (
    OutgoingDraftSelection,
    SenderCandidateMatch,
    SenderEvaluationBatch,
)
from app.synthetic import GENDERS, build_synthetic_personas
from app.agent.text import classify_user_message
from app.api.deps import provision_user_records
from app.core.database import SessionLocal, engine as db_engine
from app.models.entities import (
    PENDING_OUTREACH_STATUS,
    IntroductionRequest,
    PendingOutreach,
    User,
)


def test_stated_gender_is_read_and_normalised():
    assert _profile_gender("# A\n\n## Summary\nBuilder.\n\nGender: woman\n") == "woman"
    assert _profile_gender("Gender: Non Binary") == "other"
    assert _profile_gender("gender: nonbinary") == "other"
    assert _profile_gender("Gender: female") == "woman"
    assert _profile_gender("Gender: man") == "man"
    # A name is not evidence, and neither is silence.
    assert _profile_gender("# Cleo Ellery\n\n## Summary\nFrontend architect.\n") == ""


def test_every_synthetic_persona_carries_its_gender_line():
    personas = build_synthetic_personas(12)
    for persona in personas:
        assert persona["summary"].endswith(f"Gender: {GENDERS[persona['index'] % 3]}")


def test_compact_candidate_keeps_the_stated_gender_without_the_body():
    compact = _compact_candidate(
        {
            "user_id": str(uuid.uuid4()),
            "display_name": "Cleo Ellery",
            "headline": "Frontend architect",
            "summary": "Builds calm software in Tokyo.",
            "structured": {"interests": ["choir"], "skills": ["TypeScript"]},
            "gender": "woman",
            "matched_terms": ["calm"],
        }
    )
    assert compact["gender"] == "woman"
    assert compact["display_name"] == "Cleo Ellery"
    # The ranking prompt gets typed facts, never the full prose profile.
    assert "profile_markdown" not in compact


def test_draft_filter_on_that_list_routes_to_manage_outgoing():
    text = "can you only filter females from that list?"
    assert classify_user_message(text, has_pending_outreach=True).intent == "manage_outgoing"
    # Without a draft there is nothing to trim, so it must not steal a discovery turn.
    assert classify_user_message(text, has_pending_outreach=False).intent != "manage_outgoing"


class _GenderGateway:
    async def structured_output(self, messages, schema, **_kwargs):
        if schema is SenderEvaluationBatch:
            return SenderEvaluationBatch(selected_matches=[], agent_summary_to_user="")
        if schema is OutgoingDraftSelection:
            raw = re.search(r'"id": "([^"]+)"', messages[-1].content)
            return OutgoingDraftSelection(
                matching_candidate_ids=[raw.group(1)] if raw else []
            )
        raise AssertionError(f"unexpected schema: {schema}")


@pytest.mark.asyncio
async def test_filter_by_gender_keeps_only_the_matching_pick(monkeypatch):
    await db_engine.dispose()
    suffix = uuid.uuid4().hex[:8]
    async with SessionLocal() as db:
        owner = await provision_user_records(
            db, f"gender-owner-{suffix}@test.local", "Gender Owner", password_hash="x"
        )
        picks = []
        for index, gender in enumerate(("woman", "man")):
            person = await provision_user_records(
                db,
                f"gender-pick-{index}-{suffix}@test.local",
                f"Pick {index}",
                password_hash="x",
            )
            picks.append(
                {
                    "recipient_user_id": str(person.id),
                    "recipient_name": person.display_name,
                    "recipient_agent_handle": f"pick-{index}",
                    "recipient_headline": "Builder",
                    "recipient_gender": gender,
                    "sender_reason": "Shared interest.",
                    "match_score": 80,
                    "gender": gender,
                }
            )
        draft = PendingOutreach(
            user_id=owner.id,
            search_intent="find me someone",
            search_criteria={},
            selected_candidates=picks,
            status=PENDING_OUTREACH_STATUS,
        )
        db.add(draft)
        await db.commit()

        engine = PersonalAgentEngine(db=db)
        monkeypatch.setattr(engine, "_gateway", lambda _uid, _op: _GenderGateway())
        # The prefilter hands the model both picks; it answers with the first ("woman").
        monkeypatch.setattr(
            engine, "_select_draft_matches", engine._select_draft_matches
        )
        reply, meta = await engine.handle_manage_outgoing(
            user=owner, profile=await engine.ensure_profile(owner),
            instruction="only women from that list",
        )
        assert "Kept 1 of 2" in reply
        assert meta["pending_outreach_updated"] is True

        refreshed = await db.scalar(
            select(PendingOutreach).where(PendingOutreach.id == draft.id)
        )
        assert len(refreshed.selected_candidates) == 1
        assert refreshed.selected_candidates[0]["recipient_name"] == "Pick 0"

        for person in [owner, *[await db.get(User, uuid.UUID(p["recipient_user_id"])) for p in picks]]:
            if person is not None:
                await db.delete(person)
        await db.commit()
