"""Web Push subscriptions + delivery (VAPID)."""

import json
import uuid

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select

from app.agent.engine import PersonalAgentEngine
from app.api.deps import provision_user_records
from app.core.config import get_settings
from app.core.database import SessionLocal, engine as db_engine
from app.core.security import create_token
from app.main import app
from app.models.entities import Profile, PushSubscription, User
from app.services import webpush as webpush_service


async def _provision(db, name: str) -> User:
    user = await provision_user_records(
        db, f"push-{uuid.uuid4().hex[:10]}@test.local", name, password_hash="x"
    )
    user.notifications_enabled = True
    await db.flush()
    await PersonalAgentEngine(db=db).ensure_profile(user)
    await db.commit()
    return user


async def _cleanup(db, ids) -> None:
    await db.execute(delete(PushSubscription).where(PushSubscription.user_id.in_(ids)))
    await db.execute(delete(Profile).where(Profile.user_id.in_(ids)))
    await db.execute(delete(User).where(User.id.in_(ids)))
    await db.commit()


@pytest.mark.asyncio
async def test_push_subscription_crud(monkeypatch):
    await db_engine.dispose()
    settings = get_settings()
    monkeypatch.setattr(settings, "vapid_public_key", "BTestPublicKey")
    monkeypatch.setattr(settings, "vapid_private_key", "test-private-key")
    async with SessionLocal() as db:
        user = await _provision(db, "Push User")
        other = await _provision(db, "Other User")
        ids = [user.id, other.id]
    payload = {
        "endpoint": "https://push.example/abc123",
        "keys": {"p256dh": "p256", "auth": "authsecret"},
    }
    try:
        headers = {"Authorization": f"Bearer {create_token(ids[0], email=user.email)}"}
        other_headers = {
            "Authorization": f"Bearer {create_token(ids[1], email=other.email)}"
        }
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            key = await client.get("/api/notifications/push/vapid-public-key", headers=headers)
            assert key.status_code == 200, key.text
            assert key.json()["public_key"] == "BTestPublicKey"

            created = await client.post(
                "/api/notifications/push-subscriptions", headers=headers, json=payload
            )
            assert created.status_code == 200, created.text

            listed = await client.get("/api/notifications/push-subscriptions", headers=headers)
            assert [s["endpoint"] for s in listed.json()["subscriptions"]] == [
                payload["endpoint"]
            ]

            conflict = await client.post(
                "/api/notifications/push-subscriptions",
                headers=other_headers,
                json=payload,
            )
            assert conflict.status_code == 409

            removed = await client.delete(
                "/api/notifications/push-subscriptions",
                headers=headers,
                params={"endpoint": payload["endpoint"]},
            )
            assert removed.status_code == 200, removed.text
            listed = await client.get("/api/notifications/push-subscriptions", headers=headers)
            assert listed.json()["subscriptions"] == []
    finally:
        async with SessionLocal() as db:
            await _cleanup(db, ids)


@pytest.mark.asyncio
async def test_notify_new_message_sends_prunes_and_respects_toggle(monkeypatch):
    await db_engine.dispose()
    settings = get_settings()
    monkeypatch.setattr(settings, "vapid_public_key", "BTestPublicKey")
    monkeypatch.setattr(settings, "vapid_private_key", "test-private-key")

    calls: list[tuple[dict, str]] = []
    status_box = {"status": 0}

    def fake_send(info, payload):
        calls.append((info, payload))
        return status_box["status"]

    monkeypatch.setattr(webpush_service, "_send", fake_send)

    async with SessionLocal() as db:
        recipient = await _provision(db, "Recipient User")
        db.add(
            PushSubscription(
                user_id=recipient.id,
                endpoint="https://push.example/xyz789",
                p256dh="p256",
                auth="authsecret",
            )
        )
        await db.commit()
        recipient_id = recipient.id

    try:
        conv_id = uuid.uuid4()
        mid = uuid.uuid4()
        await webpush_service.notify_new_message(
            recipient_id, "Sender Name", "hello there", conv_id, mid
        )
        assert len(calls) == 1
        info, payload = calls[0]
        assert info["endpoint"] == "https://push.example/xyz789"
        decoded = json.loads(payload)
        assert decoded["title"] == "Sender Name"
        assert decoded["body"] == "hello there"
        assert decoded["tag"] == f"conversation-{conv_id}"
        assert decoded["conversation_id"] == str(conv_id)
        assert decoded["message_id"] == str(mid)

        # 410 Gone prunes the subscription.
        status_box["status"] = 410
        await webpush_service.notify_new_message(recipient_id, "Sender Name", "again", conv_id)
        async with SessionLocal() as db:
            remaining = (
                await db.scalars(
                    select(PushSubscription).where(PushSubscription.user_id == recipient_id)
                )
            ).all()
            assert remaining == []

        # Notifications off -> nothing sent even with a live subscription.
        async with SessionLocal() as db:
            db.add(
                PushSubscription(
                    user_id=recipient_id,
                    endpoint="https://push.example/offline1",
                    p256dh="p256",
                    auth="authsecret",
                )
            )
            user_row = await db.get(User, recipient_id)
            user_row.notifications_enabled = False
            await db.commit()
        status_box["status"] = 0
        before = len(calls)
        await webpush_service.notify_new_message(recipient_id, "Sender Name", "muted", conv_id)
        assert len(calls) == before
    finally:
        async with SessionLocal() as db:
            await _cleanup(db, [recipient_id])
