"""Keyset cursor pagination for the conversation list."""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete

from app.api.deps import provision_user_records
from app.core.database import SessionLocal, engine as db_engine
from app.core.security import create_token
from app.main import app
from app.models.entities import (
    AgentMessage,
    Conversation,
    ConversationMessage,
    IntroductionRequest,
    User,
)


async def _user(db, name: str) -> User:
    user = await provision_user_records(
        db,
        email=f"cursor-{uuid.uuid4().hex[:8]}@test.local",
        display_name=name,
        password_hash="x",
    )
    await db.flush()
    return user


def _auth(user: User) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_token(user.id, email=user.email)}"}


def _request(sender: User, recipient: User) -> IntroductionRequest:
    return IntroductionRequest(
        sender_id=sender.id,
        recipient_id=recipient.id,
        sender_name=sender.display_name,
        sender_agent_handle=sender.agent_handle,
        recipient_name=recipient.display_name,
        recipient_agent_handle=recipient.agent_handle,
        search_intent="find someone",
        search_criteria={},
        sender_profile_md="# Sender\n",
        sender_reason="They overlap on woodworking.",
        sender_match_score=80,
        compatibility_score=80,
        compatibility_explanation="Shared craft interest.",
        compatibility_breakdown={},
        status="accepted",
    )


async def _cleanup(db, users: list[User], request_ids: list[uuid.UUID]) -> None:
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
        delete(IntroductionRequest).where(IntroductionRequest.id.in_(request_ids))
    )
    await db.execute(delete(AgentMessage).where(AgentMessage.user_id.in_(ids)))
    for user in users:
        existing = await db.get(User, user.id)
        if existing:
            await db.delete(existing)
    await db.commit()


@pytest.mark.asyncio
async def test_conversation_cursor_pagination_is_stable():
    await db_engine.dispose()
    async with SessionLocal() as db:
        viewer = await _user(db, "Cursor Viewer")
        peers = [await _user(db, f"Cursor Peer {i}") for i in range(3)]
        request_ids: list[uuid.UUID] = []
        try:
            base = datetime.now(timezone.utc).replace(microsecond=0)
            specs = [
                # (peer, created_at, last_message_at, latest_message_at)
                (0, base - timedelta(hours=3), None, None),
                (
                    1,
                    base - timedelta(hours=4),
                    base - timedelta(hours=2),
                    base - timedelta(hours=2),
                ),
                (
                    2,
                    base - timedelta(hours=5),
                    base - timedelta(hours=3),
                    base - timedelta(hours=1),
                ),
            ]
            conversations: list[Conversation] = []
            for index, created_at, last_message_at, message_at in specs:
                request = _request(viewer, peers[index])
                db.add(request)
                await db.flush()
                request_ids.append(request.id)
                conversation = Conversation(
                    request_id=request.id,
                    user_a_id=viewer.id,
                    user_b_id=peers[index].id,
                    created_at=created_at,
                    last_message_at=last_message_at,
                )
                db.add(conversation)
                await db.flush()
                if message_at is not None:
                    db.add(
                        ConversationMessage(
                            conversation_id=conversation.id,
                            sender_id=peers[index].id,
                            body=f"message {index}",
                            created_at=message_at,
                        )
                    )
                conversations.append(conversation)
            await db.commit()

            expected = [
                str(conversations[2].id),
                str(conversations[1].id),
                str(conversations[0].id),
            ]
            transport = ASGITransport(app=app)
            async with AsyncClient(
                transport=transport, base_url="http://test", timeout=60.0
            ) as client:
                first = await client.get(
                    "/api/conversations",
                    params={"limit": 2},
                    headers=_auth(viewer),
                )
                assert first.status_code == 200
                page1 = first.json()
                assert "unread_total" in page1
                assert [c["id"] for c in page1["conversations"]] == expected[:2]
                assert page1["next_cursor"]

                second = await client.get(
                    "/api/conversations",
                    params={"limit": 2, "cursor": page1["next_cursor"]},
                    headers=_auth(viewer),
                )
                assert second.status_code == 200
                page2 = second.json()
                assert "unread_total" in page2
                assert [c["id"] for c in page2["conversations"]] == expected[2:]
                assert page2["next_cursor"] is None

                all_ids = [
                    c["id"]
                    for c in page1["conversations"] + page2["conversations"]
                ]
                assert all_ids == expected
                assert len(all_ids) == len(set(all_ids))

                invalid = await client.get(
                    "/api/conversations",
                    params={"cursor": "not-a-valid-cursor"},
                    headers=_auth(viewer),
                )
                assert invalid.status_code == 400
                assert invalid.json()["error"]["code"] == "invalid_cursor"
        finally:
            await _cleanup(db, [viewer, *peers], request_ids)
