"""P0.6 audit remediation: one conversation per pair, not per introduction request."""

import uuid
from datetime import date, datetime, timezone

import pytest
from sqlalchemy import delete, select

from app.api.deps import provision_user_records
from app.core.database import SessionLocal, engine as db_engine
from app.models.entities import (
    Conversation,
    ConversationMessage,
    IntroductionRequest,
    Profile,
    User,
)
from app.services.conversations import ensure_conversation


async def _provision(db, name: str) -> User:
    user = await provision_user_records(
        db, f"auditp06-{uuid.uuid4().hex[:10]}@test.local", name, password_hash="x"
    )
    user.email_verified_at = datetime.now(timezone.utc)
    user.date_of_birth = date(1992, 3, 1)
    user.adult_attested_at = datetime.now(timezone.utc)
    await db.flush()
    return user


async def _cleanup(db, user_ids: list[uuid.UUID]) -> None:
    req_ids = (
        await db.scalars(
            select(IntroductionRequest.id).where(
                IntroductionRequest.sender_id.in_(user_ids)
                | IntroductionRequest.recipient_id.in_(user_ids)
            )
        )
    ).all()
    if req_ids:
        await db.execute(delete(ConversationMessage).where(
            ConversationMessage.conversation_id.in_(
                select(Conversation.id).where(Conversation.request_id.in_(req_ids))
            )
        ))
        await db.execute(delete(Conversation).where(Conversation.request_id.in_(req_ids)))
    await db.execute(delete(IntroductionRequest).where(
        IntroductionRequest.sender_id.in_(user_ids)
        | IntroductionRequest.recipient_id.in_(user_ids)
    ))
    await db.execute(delete(Profile).where(Profile.user_id.in_(user_ids)))
    for uid in user_ids:
        user = await db.get(User, uid)
        if user:
            await db.delete(user)
    await db.commit()


def _accepted(sender: User, recipient: User) -> IntroductionRequest:
    return IntroductionRequest(
        sender_id=sender.id,
        recipient_id=recipient.id,
        sender_name=sender.display_name,
        sender_agent_handle=sender.agent_handle,
        recipient_name=recipient.display_name,
        recipient_agent_handle=recipient.agent_handle,
        search_intent="test pair uniqueness",
        search_criteria={},
        sender_profile_md="test",
        sender_profile_summary={},
        recipient_profile_summary={},
        sender_reason="test",
        sender_match_score=80,
        compatibility_score=80,
        compatibility_explanation="test",
        compatibility_breakdown={},
        compatibility_status="evaluated",
        agent_rank=1,
        matches_active_filter=True,
        status="accepted",
    )


@pytest.mark.asyncio
async def test_two_accepted_requests_same_pair_share_one_conversation():
    await db_engine.dispose()
    async with SessionLocal() as db:
        a = await _provision(db, "Pair A")
        b = await _provision(db, "Pair B")
        ids = [a.id, b.id]
        try:
            req1 = _accepted(a, b)
            req2 = _accepted(b, a)  # reverse direction, same pair
            db.add_all([req1, req2])
            await db.flush()

            conv1 = await ensure_conversation(db, req1)
            assert conv1 is not None
            msg = ConversationMessage(
                conversation_id=conv1.id, sender_id=a.id, body="hello from thread one"
            )
            db.add(msg)
            await db.flush()

            conv2 = await ensure_conversation(db, req2)
            assert conv2 is not None
            assert conv2.id == conv1.id

            # The message sent against the first request is reachable in the single thread.
            bodies = (
                await db.scalars(
                    select(ConversationMessage.body).where(
                        ConversationMessage.conversation_id == conv2.id
                    )
                )
            ).all()
            assert bodies == ["hello from thread one"]

            # No duplicate conversation rows for the pair.
            count = len(
                (
                    await db.scalars(
                        select(Conversation).where(
                            ((Conversation.user_a_id == a.id) & (Conversation.user_b_id == b.id))
                            | ((Conversation.user_a_id == b.id) & (Conversation.user_b_id == a.id))
                        )
                    )
                ).all()
            )
            assert count == 1
        finally:
            await db.rollback()
        await _cleanup(db, ids)
