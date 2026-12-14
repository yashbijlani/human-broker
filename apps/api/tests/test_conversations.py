"""Accepted introductions open a conversation; nothing else does."""

import uuid

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select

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
        email=f"talk-{uuid.uuid4().hex[:8]}@test.local",
        display_name=name,
        password_hash="x",
    )
    await db.flush()
    return user


def _auth(user: User) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_token(user.id, email=user.email)}"}


async def _request(db, sender: User, recipient: User) -> IntroductionRequest:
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
        sender_reason="They overlap on woodworking.",
        sender_match_score=80,
        compatibility_score=80,
        compatibility_explanation="Shared craft interest.",
        compatibility_breakdown={},
        status="pending",
    )
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return row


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
async def test_accepting_opens_a_thread_and_only_the_pair_can_use_it():
    await db_engine.dispose()
    async with SessionLocal() as db:
        sender, recipient, stranger = (
            await _user(db, "Talk Sender"),
            await _user(db, "Talk Recipient"),
            await _user(db, "Talk Stranger"),
        )
        request = await _request(db, sender, recipient)
        try:
            transport = ASGITransport(app=app)
            async with AsyncClient(
                transport=transport, base_url="http://test", timeout=60.0
            ) as client:
                # Nothing exists before the yes.
                empty = await client.get("/api/conversations", headers=_auth(recipient))
                assert empty.json()["conversations"] == []

                accepted = await client.post(
                    f"/api/requests/{request.id}/respond",
                    json={"decision": "accepted"},
                    headers=_auth(recipient),
                )
                assert accepted.status_code == 200

                listed = (
                    await client.get("/api/conversations", headers=_auth(sender))
                ).json()
                assert len(listed["conversations"]) == 1
                thread = listed["conversations"][0]
                assert thread["person"]["display_name"] == "Talk Recipient"
                assert thread["matched_reason"] == "They overlap on woodworking."
                assert thread["matched_at"]

                sent = await client.post(
                    f"/api/conversations/{thread['id']}/messages",
                    json={"body": "Hello from the sender."},
                    headers=_auth(sender),
                )
                assert sent.status_code == 200

                inbox = (
                    await client.get("/api/conversations", headers=_auth(recipient))
                ).json()
                assert inbox["unread_total"] == 1
                assert inbox["conversations"][0]["last_message"] == "Hello from the sender."

                read = await client.get(
                    f"/api/conversations/{thread['id']}/messages",
                    headers=_auth(recipient),
                )
                assert read.json()["messages"][0]["body"] == "Hello from the sender."
                after_read = (
                    await client.get("/api/conversations", headers=_auth(recipient))
                ).json()
                assert after_read["unread_total"] == 0

                # A third account is told the thread does not exist.
                denied = await client.get(
                    f"/api/conversations/{thread['id']}/messages",
                    headers=_auth(stranger),
                )
                assert denied.status_code == 404
                denied_send = await client.post(
                    f"/api/conversations/{thread['id']}/messages",
                    json={"body": "let me in"},
                    headers=_auth(stranger),
                )
                assert denied_send.status_code == 404

                # Typing heartbeats reach only the other participant, and store nothing.
                from app.services import realtime

                queue = realtime.subscribe(recipient.id)
                try:
                    typing = await client.post(
                        f"/api/conversations/{thread['id']}/typing",
                        json={"typing": True},
                        headers=_auth(sender),
                    )
                    assert typing.status_code == 200
                    frame = queue.get_nowait()
                    assert frame["type"] == "typing"
                    assert frame["typing"] is True
                    assert frame["conversation_id"] == thread["id"]
                    assert frame["sender"]["id"] == str(sender.id)
                finally:
                    realtime.unsubscribe(recipient.id, queue)

                denied_typing = await client.post(
                    f"/api/conversations/{thread['id']}/typing",
                    json={"typing": True},
                    headers=_auth(stranger),
                )
                assert denied_typing.status_code == 404
        finally:
            await _cleanup(db, [sender, recipient, stranger], [request.id])


@pytest.mark.asyncio
async def test_a_declined_request_creates_no_conversation():
    await db_engine.dispose()
    async with SessionLocal() as db:
        sender, recipient = await _user(db, "Decline Sender"), await _user(db, "Decline Recipient")
        request = await _request(db, sender, recipient)
        try:
            transport = ASGITransport(app=app)
            async with AsyncClient(
                transport=transport, base_url="http://test", timeout=60.0
            ) as client:
                response = await client.post(
                    f"/api/requests/{request.id}/respond",
                    json={"decision": "declined"},
                    headers=_auth(recipient),
                )
                assert response.status_code == 200
                assert (
                    await db.scalar(
                        select(Conversation).where(Conversation.request_id == request.id)
                    )
                ) is None
        finally:
            await _cleanup(db, [sender, recipient], [request.id])


@pytest.mark.asyncio
async def test_blocked_participants_cannot_read_thread_history():
    await db_engine.dispose()
    async with SessionLocal() as db:
        sender, recipient = await _user(db, "Block Sender"), await _user(db, "Block Recipient")
        request = await _request(db, sender, recipient)
        try:
            transport = ASGITransport(app=app)
            async with AsyncClient(
                transport=transport, base_url="http://test", timeout=60.0
            ) as client:
                r = await client.post(
                    f"/api/requests/{request.id}/respond",
                    json={"decision": "accepted"},
                    headers=_auth(recipient),
                )
                assert r.status_code == 200
                conv = await db.scalar(
                    select(Conversation).where(Conversation.request_id == request.id)
                )
                assert conv is not None
                r = await client.post(
                    f"/api/conversations/{conv.id}/messages",
                    json={"body": "hello before the block"},
                    headers=_auth(sender),
                )
                assert r.status_code == 200
                r = await client.get(
                    f"/api/conversations/{conv.id}/messages", headers=_auth(recipient)
                )
                assert r.status_code == 200

                r = await client.post(f"/api/blocks/{recipient.id}", headers=_auth(sender))
                assert r.status_code == 200

                # The list hides the thread and sends are refused; reads must stop too,
                # from both sides, or the history leaks through a direct request.
                for headers in (_auth(sender), _auth(recipient)):
                    r = await client.get(
                        f"/api/conversations/{conv.id}/messages", headers=headers
                    )
                    assert r.status_code == 404
        finally:
            await _cleanup(db, [sender, recipient], [request.id])
