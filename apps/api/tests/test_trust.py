"""Trust gates: age, mailbox verification, reset, block, and message evidence."""

import uuid

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select, update

from app.api.deps import provision_user_records
from app.core.database import SessionLocal, engine as db_engine
from app.core.security import create_token
from app.main import app
from app.models.entities import (
    AgentMessage,
    Conversation,
    ConversationMessage,
    EmailToken,
    IntroductionRequest,
    Report,
    User,
)

SIGNUP = {
    "password": "a-long-enough-password",
    "date_of_birth": "1990-01-01",
    "accept_terms": True,
}


def _auth(user: User) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_token(user.id, email=user.email)}"}


async def _signup(client: AsyncClient, name: str) -> dict:
    email = f"trust-{uuid.uuid4().hex[:8]}@example.com"
    response = await client.post(
        "/api/auth/signup",
        json={"email": email, "display_name": name, **SIGNUP},
    )
    assert response.status_code == 200, response.text
    return {"email": email, **response.json()}


@pytest.mark.asyncio
async def test_signup_requires_adulthood_and_terms():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test", timeout=60.0) as client:
        young = await client.post(
            "/api/auth/signup",
            json={
                "email": f"young-{uuid.uuid4().hex[:6]}@example.com",
                "display_name": "Young Person",
                "password": "a-long-enough-password",
                "date_of_birth": "2015-01-01",
                "accept_terms": True,
            },
        )
        assert young.status_code == 403

        no_terms = await client.post(
            "/api/auth/signup",
            json={
                "email": f"terms-{uuid.uuid4().hex[:6]}@example.com",
                "display_name": "No Terms",
                "password": "a-long-enough-password",
                "date_of_birth": "1990-01-01",
                "accept_terms": False,
            },
        )
        assert no_terms.status_code == 400


@pytest.mark.asyncio
async def test_unverified_account_cannot_accept_until_the_link_is_used():
    await db_engine.dispose()
    async with SessionLocal() as db:
        sender = await provision_user_records(
            db, f"s-{uuid.uuid4().hex[:6]}@test.local", "Sender", password_hash="x"
        )
        recipient = await provision_user_records(
            db, f"r-{uuid.uuid4().hex[:6]}@test.local", "Recipient", password_hash="x"
        )
        await db.flush()
        request = IntroductionRequest(
            sender_id=sender.id,
            recipient_id=recipient.id,
            sender_name=sender.display_name,
            sender_agent_handle=sender.agent_handle,
            recipient_name=recipient.display_name,
            recipient_agent_handle=recipient.agent_handle,
            search_intent="hello",
            search_criteria={},
            sender_profile_md="# S\n",
            sender_reason="overlap",
            sender_match_score=80,
            compatibility_score=80,
            compatibility_explanation="x",
            compatibility_breakdown={},
        )
        db.add(request)
        # Simulate a real (non-demo) account: mailbox still unconfirmed.
        recipient.email_verified_at = None
        await db.commit()
        await db.refresh(request)

        try:
            transport = ASGITransport(app=app)
            async with AsyncClient(
                transport=transport, base_url="http://test", timeout=60.0
            ) as client:
                blocked = await client.post(
                    f"/api/requests/{request.id}/respond",
                    json={"decision": "accepted"},
                    headers=_auth(recipient),
                )
                assert blocked.status_code == 403
                assert blocked.json()["error"]["code"] == "email_not_verified"

                token = await db.scalar(
                    select(EmailToken).where(
                        EmailToken.user_id == recipient.id,
                        EmailToken.purpose == "verify_email",
                    )
                )
                raw = None
                if token is None:
                    from app.services.account_email import issue_token

                    raw = await issue_token(db, recipient.id, "verify_email", 60)
                    await db.commit()
                else:
                    # Tokens are stored hashed; ask for a fresh known value.
                    from app.services.account_email import issue_token

                    raw = await issue_token(db, recipient.id, "verify_email", 60)
                    await db.commit()
                confirmed = await client.post(
                    "/api/auth/verify/email/confirm", json={"token": raw}
                )
                assert confirmed.status_code == 200

                allowed = await client.post(
                    f"/api/requests/{request.id}/respond",
                    json={"decision": "accepted"},
                    headers=_auth(recipient),
                )
                assert allowed.status_code == 200
                assert await db.scalar(
                    select(Conversation).where(Conversation.request_id == request.id)
                )
        finally:
            await db.execute(
                delete(Conversation).where(
                    (Conversation.user_a_id.in_([sender.id, recipient.id]))
                )
            )
            await db.execute(
                delete(IntroductionRequest).where(IntroductionRequest.id == request.id)
            )
            await db.execute(
                delete(EmailToken).where(EmailToken.user_id == recipient.id)
            )
            await db.execute(
                delete(AgentMessage).where(
                    AgentMessage.user_id.in_([sender.id, recipient.id])
                )
            )
            for user in (sender, recipient):
                row = await db.get(User, user.id)
                if row:
                    await db.delete(row)
            await db.commit()


@pytest.mark.asyncio
async def test_password_reset_uses_a_single_use_token():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test", timeout=60.0) as client:
        signed = await _signup(client, "Reset Person")
        try:
            assert (await client.post(
                "/api/auth/password/forgot", json={"email": signed["email"]}
            )).status_code == 200

            async with SessionLocal() as db:
                user = await db.scalar(
                    select(User).where(User.email == signed["email"])
                )
                from app.services.account_email import issue_token

                raw = await issue_token(db, user.id, "reset_password", 30)
                await db.commit()

            changed = await client.post(
                "/api/auth/password/reset",
                json={"token": raw, "password": "another-long-password"},
            )
            assert changed.status_code == 200
            replay = await client.post(
                "/api/auth/password/reset",
                json={"token": raw, "password": "third-long-password"},
            )
            assert replay.status_code == 400

            login = await client.post(
                "/api/auth/login",
                json={"email": signed["email"], "password": "another-long-password"},
            )
            assert login.status_code == 200
        finally:
            async with SessionLocal() as db:
                user = await db.scalar(
                    select(User).where(User.email == signed["email"])
                )
                if user:
                    await db.execute(delete(AgentMessage).where(AgentMessage.user_id == user.id))
                    await db.execute(delete(EmailToken).where(EmailToken.user_id == user.id))
                    await db.delete(user)
                    await db.commit()


@pytest.mark.asyncio
async def test_blocking_hides_the_thread_and_freezes_sending():
    await db_engine.dispose()
    async with SessionLocal() as db:
        sender = await provision_user_records(
            db, f"b1-{uuid.uuid4().hex[:6]}@test.local", "Block Sender", password_hash="x"
        )
        recipient = await provision_user_records(
            db, f"b2-{uuid.uuid4().hex[:6]}@test.local", "Block Recipient", password_hash="x"
        )
        await db.flush()
        request = IntroductionRequest(
            sender_id=sender.id,
            recipient_id=recipient.id,
            sender_name=sender.display_name,
            sender_agent_handle=sender.agent_handle,
            recipient_name=recipient.display_name,
            recipient_agent_handle=recipient.agent_handle,
            search_intent="hello",
            search_criteria={},
            sender_profile_md="# S\n",
            sender_reason="overlap",
            sender_match_score=80,
            compatibility_score=80,
            compatibility_explanation="x",
            compatibility_breakdown={},
            status="accepted",
        )
        db.add(request)
        await db.commit()
        from app.services.conversations import ensure_conversation

        conversation = await ensure_conversation(db, request)
        await db.commit()

        try:
            transport = ASGITransport(app=app)
            async with AsyncClient(
                transport=transport, base_url="http://test", timeout=60.0
            ) as client:
                assert (
                    await client.post(
                        f"/api/blocks/{recipient.id}", headers=_auth(sender)
                    )
                ).status_code == 200
                listed = (
                    await client.get("/api/conversations", headers=_auth(sender))
                ).json()
                assert listed["conversations"] == []
                frozen = await client.post(
                    f"/api/conversations/{conversation.id}/messages",
                    json={"body": "hello?"},
                    headers=_auth(sender),
                )
                assert frozen.status_code == 409
        finally:
            await db.execute(
                delete(ConversationMessage).where(
                    ConversationMessage.conversation_id == conversation.id
                )
            )
            await db.execute(
                delete(Conversation).where(Conversation.id == conversation.id)
            )
            await db.execute(
                delete(IntroductionRequest).where(IntroductionRequest.id == request.id)
            )
            await db.execute(
                delete(AgentMessage).where(
                    AgentMessage.user_id.in_([sender.id, recipient.id])
                )
            )
            for user in (sender, recipient):
                row = await db.get(User, user.id)
                if row:
                    await db.delete(row)
            await db.commit()


@pytest.mark.asyncio
async def test_reporting_a_message_keeps_the_text():
    await db_engine.dispose()
    async with SessionLocal() as db:
        sender = await provision_user_records(
            db, f"m1-{uuid.uuid4().hex[:6]}@test.local", "Msg Sender", password_hash="x"
        )
        recipient = await provision_user_records(
            db, f"m2-{uuid.uuid4().hex[:6]}@test.local", "Msg Recipient", password_hash="x"
        )
        await db.flush()
        request = IntroductionRequest(
            sender_id=sender.id,
            recipient_id=recipient.id,
            sender_name=sender.display_name,
            sender_agent_handle=sender.agent_handle,
            recipient_name=recipient.display_name,
            recipient_agent_handle=recipient.agent_handle,
            search_intent="hello",
            search_criteria={},
            sender_profile_md="# S\n",
            sender_reason="overlap",
            sender_match_score=80,
            compatibility_score=80,
            compatibility_explanation="x",
            compatibility_breakdown={},
            status="accepted",
        )
        db.add(request)
        await db.commit()
        from app.services.conversations import ensure_conversation

        conversation = await ensure_conversation(db, request)
        message = ConversationMessage(
            conversation_id=conversation.id,
            sender_id=sender.id,
            body="something threatening",
        )
        db.add(message)
        await db.commit()
        await db.refresh(message)

        try:
            transport = ASGITransport(app=app)
            async with AsyncClient(
                transport=transport, base_url="http://test", timeout=60.0
            ) as client:
                response = await client.post(
                    "/api/reports",
                    json={
                        "subject_user_id": str(sender.id),
                        "reason": "harassment",
                        "details": "see message",
                        "message_id": str(message.id),
                    },
                    headers=_auth(recipient),
                )
                assert response.status_code == 200
            report = await db.scalar(
                select(Report).where(Report.reporter_id == recipient.id)
            )
            assert report is not None
            assert report.message_id == message.id
            assert report.body_snapshot == "something threatening"
        finally:
            await db.execute(delete(Report).where(Report.reporter_id == recipient.id))
            await db.execute(
                delete(ConversationMessage).where(
                    ConversationMessage.conversation_id == conversation.id
                )
            )
            await db.execute(
                delete(Conversation).where(Conversation.id == conversation.id)
            )
            await db.execute(
                delete(IntroductionRequest).where(IntroductionRequest.id == request.id)
            )
            await db.execute(
                delete(AgentMessage).where(AgentMessage.user_id.in_([sender.id, recipient.id]))
            )
            for user in (sender, recipient):
                row = await db.get(User, user.id)
                if row:
                    await db.delete(row)
            await db.commit()
