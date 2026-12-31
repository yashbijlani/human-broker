"""HttpOnly cookie session authentication regressions."""

import pytest
from httpx import ASGITransport, AsyncClient

from app.main import app


@pytest.mark.asyncio
async def test_access_cookie_authenticates_without_bearer_header():
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test", timeout=60.0
    ) as client:
        login = await client.post(
            "/api/auth/demo-login", json={"email": "maya@nameone.dev"}
        )
        assert login.status_code == 200, login.text
        set_cookie = login.headers.get("set-cookie", "")
        assert "nb_access=" in set_cookie
        assert "HttpOnly" in set_cookie
        assert "Path=/api" in set_cookie
        # The browser keeps the cookie; no JS-readable token is required for calls.
        assert client.cookies.get("nb_access")

        me = await client.get("/api/auth/me")
        assert me.status_code == 200, me.text
        assert me.json()["user"]["email"] == "maya@nameone.dev"


@pytest.mark.asyncio
async def test_cookie_auth_mutations_reject_cross_site_origin():
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test", timeout=60.0
    ) as client:
        login = await client.post(
            "/api/auth/demo-login", json={"email": "maya@nameone.dev"}
        )
        assert login.status_code == 200, login.text

        refused = await client.post(
            "/api/auth/age-attestation",
            headers={"Origin": "https://evil.example"},
            json={"age": 25},
        )
        assert refused.status_code == 403, refused.text
        assert refused.json()["error"]["code"] == "invalid_origin"

        allowed = await client.post(
            "/api/auth/age-attestation",
            headers={"Origin": "http://test"},
            json={"age": 25},
        )
        assert allowed.status_code == 200, allowed.text


@pytest.mark.asyncio
async def test_clear_session_expires_access_cookie():
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test", timeout=60.0
    ) as client:
        login = await client.post(
            "/api/auth/demo-login", json={"email": "maya@nameone.dev"}
        )
        assert login.status_code == 200, login.text
        assert (await client.get("/api/auth/me")).status_code == 200

        cleared = await client.post(
            "/api/auth/session/clear", headers={"Origin": "http://test"}
        )
        assert cleared.status_code == 200, cleared.text
        set_cookie = cleared.headers.get("set-cookie", "")
        assert "nb_access" in set_cookie
        assert "Max-Age=0" in set_cookie or "max-age=0" in set_cookie

        after = await client.get("/api/auth/me")
        assert after.status_code == 401
