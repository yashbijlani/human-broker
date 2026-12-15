import json
import socketserver
import threading
from types import SimpleNamespace
import uuid

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from httpx import ASGITransport, AsyncClient

from app.agent.safety import redact_profile
from app.core.database import engine
from app.core.errors import AppError
from app.core.rate_limit import MemoryLimiter, RedisLimiter
from app.core.security import verify_token
from app.main import app


@pytest.fixture(autouse=True)
async def reset_limiter():
    from app.api.deps import limiter

    if isinstance(limiter, MemoryLimiter):
        limiter.reset()
    yield


def test_redact_profile_drops_hidden_sections_only():
    markdown = (
        "# Maya\n\n## Summary\nSystems engineer.\n\n"
        "## Current Goals\nSecretly raising a round.\n\n"
        "## Interests & Curiosity\nRust and synthesizers.\n"
    )
    redacted = redact_profile(markdown, ["Current Goals"])
    assert "Secretly raising" not in redacted
    assert "## Current Goals" not in redacted
    assert "Systems engineer" in redacted
    assert "Rust and synthesizers" in redacted
    # Nothing hidden means nothing removed.
    assert redact_profile(markdown, []) == markdown


async def _login(client: AsyncClient, email: str) -> tuple[dict, dict]:
    response = await client.post("/api/auth/demo-login", json={"email": email})
    assert response.status_code == 200, response.text
    body = response.json()
    return body, {"Authorization": f"Bearer {body['token']}"}


async def _dispatch(maya_id: str, julian_id: str) -> None:
    """Server-side dispatch (external packet endpoint removed, audit P0.2)."""
    from uuid import UUID

    from app.agent.engine import PersonalAgentEngine
    from app.core.database import SessionLocal
    from app.models.entities import User

    async with SessionLocal() as db:
        maya_user = await db.get(User, UUID(maya_id))
        engine = PersonalAgentEngine(db=db)
        maya_profile = await engine.ensure_profile(maya_user)
        reqs = await engine.prepare_outreach(
            sender=maya_user,
            sender_profile=maya_profile,
            search_intent="Find a product designer",
            search_criteria={"intent_summary": "product designer"},
            candidates=[
                {"recipient_user_id": julian_id, "match_score": 90, "sender_reason": "We should meet."}
            ],
        )
        await db.commit()
        assert len(reqs) == 1


@pytest.mark.asyncio
async def test_block_hides_inbox_and_survives_unblock():
    await engine.dispose()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test", timeout=180.0) as client:
        assert (await client.post("/api/auth/reset-demo")).status_code == 200
        maya, maya_headers = await _login(client, "maya@nameone.dev")
        julian, julian_headers = await _login(client, "julian@nameone.dev")

        assert (await client.post("/api/profile/approve", headers=maya_headers, json={})).status_code == 200
        await _dispatch(maya["user"]["id"], julian["user"]["id"])

        before = (await client.get("/api/requests/incoming", headers=julian_headers)).json()
        assert any(r["sender_name"] == "Maya Lin" for r in before["incoming_requests"])

        blocked = await client.post(f"/api/blocks/{maya['user']['id']}", headers=julian_headers)
        assert blocked.status_code == 200
        assert (await client.get("/api/blocks", headers=julian_headers)).json()["blocks"][0]["display_name"] == "Maya Lin"

        hidden = (await client.get("/api/requests/incoming", headers=julian_headers)).json()
        assert not any(r["sender_name"] == "Maya Lin" for r in hidden["incoming_requests"])

        assert (await client.delete(f"/api/blocks/{maya['user']['id']}", headers=julian_headers)).status_code == 200
        restored = (await client.get("/api/requests/incoming", headers=julian_headers)).json()
        assert any(r["sender_name"] == "Maya Lin" for r in restored["incoming_requests"])


@pytest.mark.asyncio
async def test_reporting_validation_and_admin_gate():
    await engine.dispose()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test", timeout=120.0) as client:
        assert (await client.post("/api/auth/reset-demo")).status_code == 200
        maya, maya_headers = await _login(client, "maya@nameone.dev")
        julian, _ = await _login(client, "julian@nameone.dev")

        ok = await client.post(
            "/api/reports",
            headers=maya_headers,
            json={"subject_user_id": julian["user"]["id"], "reason": "spam", "details": "mass outreach"},
        )
        assert ok.status_code == 200 and ok.json()["status"] == "open"

        bad = await client.post(
            "/api/reports",
            headers=maya_headers,
            json={"subject_user_id": julian["user"]["id"], "reason": "because", "details": ""},
        )
        assert bad.status_code == 400

        admin = await client.get("/api/admin/reports")
        assert admin.status_code == 404


def test_redis_limiter_shares_window_between_instances():
    import redis

    try:
        client = redis.Redis(host="127.0.0.1", port=6379, socket_connect_timeout=1)
        client.ping()
    except Exception:
        pytest.skip("Redis is not running on localhost:6379")

    import asyncio

    key = f"test:{uuid.uuid4()}"

    async def scenario():
        first, second = RedisLimiter("redis://127.0.0.1:6379/0"), RedisLimiter("redis://127.0.0.1:6379/0")
        await first.check(key, max_requests=2, window_seconds=30)
        await second.check(key, max_requests=2, window_seconds=30)
        with pytest.raises(AppError) as exc:
            await first.check(key, max_requests=2, window_seconds=30)
        assert exc.value.status == 429
        client.delete(key)

    asyncio.run(scenario())


def test_jwks_verifies_asymmetric_supabase_tokens(monkeypatch):
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    numbers = private_key.public_key().public_numbers()

    def b64(value: int) -> str:
        import base64

        raw = value.to_bytes((value.bit_length() + 7) // 8, "big")
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()

    jwks = {
        "keys": [
            {
                "kty": "RSA",
                "kid": "test-key",
                "use": "sig",
                "alg": "RS256",
                "n": b64(numbers.n),
                "e": b64(numbers.e),
            }
        ]
    }

    class Handler(socketserver.StreamRequestHandler):
        def handle(self):
            self.rfile.readline()
            self.wfile.write(b"HTTP/1.1 200 OK\r\ncontent-type: application/json\r\n")
            body = json.dumps(jwks).encode()
            self.wfile.write(f"content-length: {len(body)}\r\n\r\n".encode() + body)

    server = socketserver.TCPServer(("127.0.0.1", 0), Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    import app.core.security as security

    base = f"http://127.0.0.1:{port}"
    monkeypatch.setattr(
        security,
        "get_settings",
        lambda: SimpleNamespace(
            jwt_secret="x" * 40,
            supabase_jwt_secret="",
            supabase_url=base,
        ),
    )

    token = jwt.encode(
        {
            "sub": str(uuid.uuid4()),
            "email": "asymmetric@example.com",
            "iss": f"{base}/auth/v1",
            "exp": 2_000_000_000,
        },
        private_key,
        algorithm="RS256",
        headers={"kid": "test-key"},
    )
    payload = verify_token(token)
    assert payload["email"] == "asymmetric@example.com"

    with pytest.raises(Exception):
        verify_token(token[:-4] + "aaaa")

    server.shutdown()
    server.server_close()


class _SMTPHandler(socketserver.StreamRequestHandler):
    def handle(self):
        self.wfile.write(b"220 test\r\n")
        data_mode = False
        while True:
            line = self.rfile.readline()
            if not line:
                return
            if data_mode:
                if line.strip() == b".":
                    data_mode = False
                    self.server.messages.append(b"".join(self.server.buffer))
                    self.server.buffer = []
                    self.wfile.write(b"250 ok\r\n")
                else:
                    self.server.buffer.append(line)
                continue
            command = line.strip().upper()
            if command.startswith(b"EHLO") or command.startswith(b"HELO"):
                self.wfile.write(b"250-test\r\n250 OK\r\n")
            elif command.startswith(b"DATA"):
                data_mode = True
                self.wfile.write(b"354 send it\r\n")
            elif command.startswith(b"QUIT"):
                self.wfile.write(b"221 bye\r\n")
                return
            else:
                self.wfile.write(b"250 ok\r\n")


@pytest.mark.asyncio
async def test_smtp_delivery_path(monkeypatch):
    server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), _SMTPHandler)
    server.messages = []
    server.buffer = []
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()

    import app.services.notifications as notifications

    monkeypatch.setattr(
        notifications,
        "get_settings",
        lambda: SimpleNamespace(
            notifications_enabled=True,
            resend_api_key="",
            smtp_host="127.0.0.1",
            smtp_port=port,
            smtp_user="",
            smtp_password="",
            smtp_starttls=False,
            notification_from="NameOne <hello@test.local>",
        ),
    )

    try:
        sent = await notifications.send_email("dest@example.com", "Subject line", "Body text")
        assert sent is True
        joined = b"\n".join(server.messages).decode()
        assert "Subject line" in joined and "Body text" in joined
    finally:
        server.shutdown()
        server.server_close()


@pytest.mark.asyncio
async def test_diagnostics_is_debug_gated(monkeypatch):
    await engine.dispose()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test", timeout=120.0) as client:
        assert (await client.post("/api/auth/reset-demo")).status_code == 200
        _, headers = await _login(client, "maya@nameone.dev")

        import app.api.ai_diagnostics as diag

        monkeypatch.setattr(diag, "get_settings", lambda: SimpleNamespace(debug=False))
        response = await client.get("/api/ai/diagnostics", headers=headers)
        assert response.status_code == 404
