"""Tier 3 security regressions: identity linking, tombstones, response scoping.

The Supabase path is exercised with tokens signed by `JWT_SECRET` (the same HS256 path
`verify_token` accepts) and an `iss` that is not the local marker.
"""

import uuid
from datetime import datetime, timedelta, timezone

import jwt
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select

from app.core.config import get_settings
from app.core.database import SessionLocal, engine as db_engine
from app.core.security import LOCAL_ISSUER
from app.main import app
from app.api.deps import email_fingerprint as _email_fingerprint
from app.models.entities import AgentMessage, DeletedIdentity, IntroductionRequest, User


def _supabase_token(subject: uuid.UUID, email: str, **claims) -> str:
    payload = {
        "sub": str(subject),
        "email": email,
        "iss": "https://example.supabase.co/auth/v1",
        "aud": "authenticated",
        "exp": datetime.now(timezone.utc) + timedelta(hours=1),
        "user_metadata": {"full_name": "Supabase Person"},
        **claims,
    }
    return jwt.encode(
        payload, get_settings().jwt_secret.encode(), algorithm="HS256"
    )


async def _provision(db, email: str, display_name: str, password_hash: str = "") -> User:
    from app.api.deps import provision_user_records

    user = await provision_user_records(
        db,
        email=email,
        display_name=display_name,
        password_hash=password_hash,
    )
    await db.flush()
    return user


async def _cleanup(*user_ids: uuid.UUID) -> None:
    await db_engine.dispose()
    async with SessionLocal() as db:
        for user_id in user_ids:
            user = await db.get(User, user_id)
            if user:
                await db.execute(delete(AgentMessage).where(AgentMessage.user_id == user_id))
                await db.delete(user)
        await db.commit()


@pytest.mark.asyncio
async def test_external_identity_never_claims_a_password_account_by_email():
    """The takeover: a second identity presenting a victim's email must not inherit it."""
    await db_engine.dispose()
    email = f"victim-{uuid.uuid4().hex[:8]}@test.local"
    async with SessionLocal() as db:
        victim = await _provision(db, email, "Victim Person", password_hash="hashed")
        await db.commit()
        victim_id = victim.id

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test", timeout=60.0) as client:
        response = await client.get(
            "/api/auth/me",
            headers={"Authorization": f"Bearer {_supabase_token(uuid.uuid4(), email, email_verified=True)}"},
        )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "email_already_registered"

    async with SessionLocal() as db:
        stored = await db.get(User, victim_id)
        assert stored.auth_subject is None
    await _cleanup(victim_id)


@pytest.mark.asyncio
async def test_external_identity_is_provisioned_on_its_own_subject():
    subject = uuid.uuid4()
    email = f"google-{uuid.uuid4().hex[:8]}@test.local"

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test", timeout=60.0) as client:
        response = await client.get(
            "/api/auth/me",
            headers={"Authorization": f"Bearer {_supabase_token(subject, email)}"},
        )
        assert response.status_code == 200, response.text
        body = response.json()["user"]
        assert body["id"] == str(subject)
        assert body["email"] == email

        # Same identity, second request: no duplicate account, no re-provisioning.
        again = await client.get(
            "/api/auth/me",
            headers={"Authorization": f"Bearer {_supabase_token(subject, email)}"},
        )
        assert again.status_code == 200
        assert again.json()["user"]["id"] == str(subject)

    async with SessionLocal() as db:
        count = len(
            (await db.scalars(select(User).where(User.email == email))).all()
        )
        assert count == 1
    await _cleanup(subject)


@pytest.mark.asyncio
async def test_verified_mailbox_links_a_passwordless_account_once():
    """A user who first signed in through an identity provider keeps one account."""
    email = f"oauth-{uuid.uuid4().hex[:8]}@test.local"
    first_subject = uuid.uuid4()
    async with SessionLocal() as db:
        # What the first Google sign-in produces: no local password.
        user = await _provision(db, email, "OAuth Person", password_hash="")
        await db.commit()
        local_id = user.id

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test", timeout=60.0) as client:
        # Unverified mailbox: refuse rather than trust the address.
        refused = await client.get(
            "/api/auth/me",
            headers={"Authorization": f"Bearer {_supabase_token(first_subject, email)}"},
        )
        assert refused.status_code == 409

        linked = await client.get(
            "/api/auth/me",
            headers={"Authorization": f"Bearer {_supabase_token(first_subject, email, email_verified=True)}"},
        )
        assert linked.status_code == 200
        assert linked.json()["user"]["id"] == str(local_id)

    async with SessionLocal() as db:
        stored = await db.get(User, local_id)
        assert stored.auth_subject == str(first_subject)
        # The next token for that identity resolves by subject, not by email.
        stored.email = f"changed-{email}"
        await db.commit()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test", timeout=60.0) as client:
        after_change = await client.get(
            "/api/auth/me",
            headers={"Authorization": f"Bearer {_supabase_token(first_subject, email)}"},
        )
        assert after_change.status_code == 200
        assert after_change.json()["user"]["id"] == str(local_id)

    await _cleanup(local_id)


@pytest.mark.asyncio
async def test_deleted_account_is_not_reprovisioned_by_supabase():
    email = f"gone-{uuid.uuid4().hex[:8]}@example.com"
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test", timeout=60.0) as client:
        assert (await client.post("/api/auth/reset-demo")).status_code == 200
        signup = await client.post(
            "/api/auth/signup",
            json={
                "email": email,
                "password": "correct-horse",
                "display_name": "Gone Person",
                "date_of_birth": "1990-01-01",
                "accept_terms": True,
            },
        )
        assert signup.status_code == 200, signup.text
        login = await client.post(
            "/api/auth/login", json={"email": email, "password": "correct-horse"}
        )
        assert login.status_code == 200, login.text
        token = login.json()["token"]
        user_id = uuid.UUID(login.json()["user"]["id"])

        deleted = await client.request(
            "DELETE",
            "/api/account",
            params={"confirm": "DELETE"},
            headers={"Authorization": f"Bearer {token}"},
            json={"password": "correct-horse"},
        )
        assert deleted.status_code == 200

        resurrected = await client.get(
            "/api/auth/me",
            headers={"Authorization": f"Bearer {_supabase_token(uuid.uuid4(), email, email_verified=True)}"},
        )
        assert resurrected.status_code == 401
        assert resurrected.json()["error"]["code"] == "account_deleted"

    async with SessionLocal() as db:
        assert await db.scalar(select(User).where(User.email == email)) is None
        tombstone = await db.scalar(
            select(DeletedIdentity).where(DeletedIdentity.subject == f"local:{user_id}")
        )
        assert tombstone is not None
        await db.delete(tombstone)
        await db.commit()


@pytest.mark.asyncio
async def test_sender_never_receives_the_recipients_assessment():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test", timeout=60.0) as client:
        assert (await client.post("/api/auth/reset-demo")).status_code == 200
        sender_login = await client.post(
            "/api/auth/demo-login", json={"email": "maya@nameone.dev"}
        )
        recipient_login = await client.post(
            "/api/auth/demo-login", json={"email": "julian@nameone.dev"}
        )
        sender_headers = {"Authorization": f"Bearer {sender_login.json()['token']}"}
        recipient_headers = {"Authorization": f"Bearer {recipient_login.json()['token']}"}

        async with SessionLocal() as db:
            sender = await db.scalar(select(User).where(User.email == "maya@nameone.dev"))
            recipient = await db.scalar(
                select(User).where(User.email == "julian@nameone.dev")
            )
            request = IntroductionRequest(
                sender_id=sender.id,
                recipient_id=recipient.id,
                sender_name=sender.display_name,
                sender_agent_handle=sender.agent_handle,
                recipient_name=recipient.display_name,
                recipient_agent_handle=recipient.agent_handle,
                search_intent="find collaborators",
                search_criteria={"intent_summary": "find collaborators"},
                sender_profile_md="# Maya\n> designer\n",
                sender_profile_summary={},
                sender_reason="Shares design interests",
                sender_match_score=80,
                compatibility_score=80,
                compatibility_explanation="Private note about Maya.",
                compatibility_breakdown={"shared_interests": ["design"]},
                compatibility_status="evaluated",
                agent_custom_note="Recipient-only filter note.",
            )
            db.add(request)
            await db.commit()
            request_id = str(request.id)

        outgoing = await client.get("/api/requests/outgoing", headers=sender_headers)
        assert outgoing.status_code == 200
        sent = next(
            item
            for item in outgoing.json()["outgoing_requests"]
            if item["id"] == request_id
        )
        for leaked in (
            "compatibility_explanation",
            "compatibility_breakdown",
            "agent_custom_note",
            "agent_rank",
            "matches_active_filter",
        ):
            assert leaked not in sent, leaked
        assert sent["sender_reason"] == "Shares design interests"
        # The sender's own query is theirs to see.
        assert sent["search_intent"] == "find collaborators"
        assert sent["search_criteria"] == {"intent_summary": "find collaborators"}

        incoming = await client.get("/api/requests/incoming", headers=recipient_headers)
        received = next(
            item for item in incoming.json()["incoming_requests"] if item["id"] == request_id
        )
        # ...but the recipient gets the agent-written reason, not the raw search query.
        assert "search_intent" not in received
        assert "search_criteria" not in received
        assert received["compatibility_explanation"] == "Private note about Maya."
        assert received["agent_custom_note"] == "Recipient-only filter note."
        assert received["compatibility_breakdown"] == {"shared_interests": ["design"]}


def test_local_tokens_are_still_accepted():
    from app.core.security import create_token

    token = create_token(uuid.uuid4(), email="local@test.local")
    decoded = jwt.decode(
        token,
        get_settings().jwt_secret.encode(),
        algorithms=["HS256"],
        options={"verify_aud": False},
    )
    assert decoded["iss"] == LOCAL_ISSUER


@pytest.mark.asyncio
async def test_tombstone_does_not_lock_out_a_re_registered_account():
    """Delete, then sign up again: the new password account is the one that answers."""
    email = f"again-{uuid.uuid4().hex[:8]}@example.com"
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test", timeout=60.0) as client:
        first = await client.post(
            "/api/auth/signup",
            json={
                "email": email,
                "password": "correct-horse",
                "display_name": "First Person",
                "date_of_birth": "1990-01-01",
                "accept_terms": True,
            },
        )
        assert first.status_code == 200, first.text
        first_login = await client.post(
            "/api/auth/login", json={"email": email, "password": "correct-horse"}
        )
        assert first_login.status_code == 200, first_login.text
        deleted = await client.request(
            "DELETE",
            "/api/account",
            params={"confirm": "DELETE"},
            headers={"Authorization": f"Bearer {first_login.json()['token']}"},
            json={"password": "correct-horse"},
        )
        assert deleted.status_code == 200

        second = await client.post(
            "/api/auth/signup",
            json={
                "email": email,
                "password": "battery-staple",
                "display_name": "Second Person",
                "date_of_birth": "1990-01-01",
                "accept_terms": True,
            },
        )
        assert second.status_code == 200, second.text
        second_login = await client.post(
            "/api/auth/login", json={"email": email, "password": "battery-staple"}
        )
        assert second_login.status_code == 200, second_login.text
        new_id = uuid.UUID(second_login.json()["user"]["id"])

        # The tombstone belongs to the deleted identity, not to the address forever.
        response = await client.get(
            "/api/auth/me",
            headers={"Authorization": f"Bearer {_supabase_token(uuid.uuid4(), email, email_verified=True)}"},
        )
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "email_already_registered"

    async with SessionLocal() as db:
        stored = await db.get(User, new_id)
        assert stored is not None and stored.password_hash
        tombstones = (
            await db.scalars(
                select(DeletedIdentity).where(
                    DeletedIdentity.email_hash == _email_fingerprint(email)
                )
            )
        ).all()
        for tombstone in tombstones:
            await db.delete(tombstone)
        await db.delete(stored)
        await db.commit()
