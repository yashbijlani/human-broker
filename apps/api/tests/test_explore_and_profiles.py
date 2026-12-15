"""Explore-count ceiling and the recipient profile snapshot."""

import uuid
from datetime import datetime, timezone

import pytest

from app.agent.engine import PersonalAgentEngine
from app.agent.text import requested_result_count
from app.api.deps import provision_user_records
from app.api.requests import _serialize_request
from app.core.database import SessionLocal, engine as db_engine
from app.models.entities import IntroductionRequest, User


def test_everyone_maps_to_the_ceiling_but_an_explicit_number_wins():
    assert requested_result_count("show me everyone", cap=25) == 25
    assert requested_result_count("show me every single person I can possibly send a request to", cap=25) == 25
    assert requested_result_count("find me all people who like jazz", cap=25) == 25
    assert requested_result_count("recommend me 5 people", cap=25) == 5
    assert requested_result_count("show me 10 candidates", cap=25) == 10
    assert requested_result_count("find me someone kind", cap=25) == 5


@pytest.mark.asyncio
async def test_dispatch_stores_the_recipient_summary_for_the_sender_only():
    await db_engine.dispose()
    async with SessionLocal() as db:
        sender = await provision_user_records(
            db,
            f"summary-sender-{uuid.uuid4().hex[:8]}@test.local",
            "Summary Sender",
            password_hash="x",
        )
        recipient = await provision_user_records(
            db,
            f"summary-recipient-{uuid.uuid4().hex[:8]}@test.local",
            "Summary Recipient",
            password_hash="x",
        )
        await db.flush()
        sender_profile = await PersonalAgentEngine(db=db).ensure_profile(sender)
        # Recipient summary snapshot is only stored for complete profiles (audit P0.1).
        recipient_profile = await PersonalAgentEngine(db=db).ensure_profile(recipient)
        recipient_profile.profile_markdown = (
            "# Summary Recipient\n> Bookbinder in Lyon\n\n"
            "## Summary\nHand bookbinder restoring old books in Lyon.\n"
        )
        recipient_profile.headline = "Bookbinder in Lyon"
        await db.flush()

        monkeypatch = pytest.MonkeyPatch()
        monkeypatch.setattr(
            "app.agent.engine.enforce_outreach_daily_cap",
            _async_noop,
            raising=True,
        )
        try:
            sent = await PersonalAgentEngine(db=db).prepare_outreach(
                sender=sender,
                sender_profile=sender_profile,
                search_intent="find me a bookbinder",
                search_criteria={"intent_summary": "find me a bookbinder"},
                candidates=[
                    {
                        "recipient_user_id": str(recipient.id),
                        "recipient_name": recipient.display_name,
                        "recipient_agent_handle": recipient.agent_handle,
                        "match_score": 81,
                        "sender_reason": "You both like quiet craft.",
                    }
                ],
            )
        finally:
            monkeypatch.undo()
        await db.commit()

        assert len(sent) == 1
        request = sent[0]
        assert request.recipient_profile_summary["display_name"] == "Summary Recipient"

        sender_view = _serialize_request(request, sender.id)
        recipient_view = _serialize_request(request, recipient.id)
        assert sender_view["recipient_profile_summary"]["display_name"] == "Summary Recipient"
        assert "recipient_profile_summary" not in recipient_view

        sender_id, recipient_id = sender.id, recipient.id
        await db.delete(await db.get(IntroductionRequest, request.id))
        await db.delete(await db.get(User, recipient_id))
        await db.delete(await db.get(User, sender_id))
        await db.commit()


async def _async_noop(*_args, **_kwargs) -> None:
    return None


def test_serializer_hides_the_snapshot_from_the_recipient():
    sender_id = uuid.uuid4()
    recipient_id = uuid.uuid4()
    request = IntroductionRequest(
        sender_id=sender_id,
        recipient_id=recipient_id,
        sender_name="Sender",
        sender_agent_handle="sender-agent",
        recipient_name="Recipient",
        recipient_agent_handle="recipient-agent",
        search_intent="find a ceramicist",
        search_criteria={},
        sender_profile_md="# Sender\n",
        sender_profile_summary={"display_name": "Sender", "headline": "", "summary": "", "sections": []},
        recipient_profile_summary={
            "display_name": "Recipient",
            "headline": "",
            "summary": "",
            "sections": [],
        },
        sender_reason="reason",
        sender_match_score=80,
        compatibility_score=80,
        compatibility_explanation="x",
        compatibility_breakdown={},
        compatibility_status="evaluated",
        status="pending",
    )
    request.created_at = datetime.now(timezone.utc)
    assert _serialize_request(request, sender_id)["recipient_profile_summary"]
    assert "recipient_profile_summary" not in _serialize_request(request, recipient_id)
