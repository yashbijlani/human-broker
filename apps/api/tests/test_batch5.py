import uuid

import pytest
from httpx import ASGITransport, AsyncClient

from app.main import app
from app.services.notifications import (
    build_unsubscribe_token,
    unsubscribe_headers,
    verify_unsubscribe_token,
)


def test_unsubscribe_token_roundtrip_and_tampering():
    user_id = uuid.uuid4()
    token = build_unsubscribe_token(user_id)
    assert verify_unsubscribe_token(token) == user_id

    tampered = token[:-2] + ("aa" if not token.endswith("aa") else "bb")
    with pytest.raises(ValueError):
        verify_unsubscribe_token(tampered)
    with pytest.raises(ValueError):
        verify_unsubscribe_token("not-a-token")


def test_unsubscribe_headers_require_public_base_url(monkeypatch):
    import app.services.notifications as notifications

    base = type("S", (), {"public_base_url": "https://app.example.com", "jwt_secret": "x" * 40})
    monkeypatch.setattr(notifications, "get_settings", lambda: base())
    headers = unsubscribe_headers(uuid.uuid4())
    assert headers["List-Unsubscribe"].startswith("<https://app.example.com/api/notifications/unsubscribe?token=")
    assert headers["List-Unsubscribe-Post"] == "List-Unsubscribe=One-Click"

    blank = type("S", (), {"public_base_url": "", "jwt_secret": "x" * 40})
    monkeypatch.setattr(notifications, "get_settings", lambda: blank())
    assert unsubscribe_headers(uuid.uuid4()) == {}


@pytest.mark.asyncio
async def test_unsubscribe_endpoint_disables_email_notifications():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test", timeout=120.0) as client:
        assert (await client.post("/api/auth/reset-demo")).status_code == 200
        login = await client.post(
            "/api/auth/demo-login", json={"email": "maya@nameone.dev"}
        )
        token = login.json()["token"]
        user_id = login.json()["user"]["id"]
        headers = {"Authorization": f"Bearer {token}"}

        assert (await client.get("/api/auth/me", headers=headers)).json()["user"][
            "notifications_enabled"
        ] is True

        link = await client.get(
            f"/api/notifications/unsubscribe?token={build_unsubscribe_token(user_id)}"
        )
        assert link.status_code == 200
        assert "<form" in link.text.lower()
        # A GET (link prefetch / mail scanner) must not change account state.
        me = (await client.get("/api/auth/me", headers=headers)).json()["user"]
        assert me["notifications_enabled"] is True

        one_click = await client.post(
            f"/api/notifications/unsubscribe?token={build_unsubscribe_token(user_id)}"
        )
        assert one_click.status_code == 200
        assert "unsubscribed" in one_click.text.lower()
        me = (await client.get("/api/auth/me", headers=headers)).json()["user"]
        assert me["notifications_enabled"] is False

        bad = await client.get("/api/notifications/unsubscribe?token=broken")
        assert bad.status_code == 400
