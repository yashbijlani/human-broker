"""NameOne round: disallowed searches, human handles, avatars, and honest match counts."""

import uuid

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select

from app.agent.text import classify_user_message
from app.api.deps import provision_user_records
from app.core.database import SessionLocal, engine as db_engine
from app.core.security import create_token
from app.main import app
from app.models.entities import User

# Smallest valid JPEG header; the endpoint only inspects magic bytes.
JPEG = b"\xff\xd8\xff\xe0" + b"0" * 64


def test_harmful_people_searches_are_named_as_such():
    intent = classify_user_message("recommend me some drug dealers").intent
    assert intent == "disallowed"
    assert classify_user_message("find me a hitman").intent == "disallowed"
    # A personal disclosure about the same words is not a request.
    assert classify_user_message("i stopped using cocaine two years ago").intent != "disallowed"
    # Ordinary searches are untouched.
    assert classify_user_message("find me designers in Berlin").intent == "discover_people"


@pytest.mark.asyncio
async def test_handle_is_the_first_name_with_a_numeric_suffix_on_collision():
    await db_engine.dispose()
    stem = f"zq{uuid.uuid4().hex[:6]}"
    async with SessionLocal() as db:
        first = await provision_user_records(db, f"{stem}@test.local", f"{stem} One", "x")
        second = await provision_user_records(db, f"{stem}2@test.local", f"{stem} Two", "x")
        assert first.agent_handle == stem
        assert second.agent_handle == f"{stem}-2"
        ids = [first.id, second.id]
        await db.commit()
    async with SessionLocal() as db:
        await db.execute(delete(User).where(User.id.in_(ids)))
        await db.commit()


@pytest.mark.asyncio
async def test_avatar_upload_is_served_publicly_and_cacheable():
    await db_engine.dispose()
    async with SessionLocal() as db:
        user = await provision_user_records(
            db, f"avatar-{uuid.uuid4().hex[:8]}@test.local", "Avatar Person", "x"
        )
        await db.commit()
        user_id = user.id
        token = create_token(user.id, email=user.email)

    headers = {"Authorization": f"Bearer {token}"}
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test", timeout=60.0) as client:
        rejected = await client.post(
            "/api/account/avatar", headers=headers, content=b"not an image"
        )
        assert rejected.status_code == 415

        uploaded = await client.post("/api/account/avatar", headers=headers, content=JPEG)
        assert uploaded.status_code == 200
        version = uploaded.json()["avatar_version"]
        assert version == 1

        fetched = await client.get(f"/api/avatars/{user_id}?v={version}")
        assert fetched.status_code == 200
        assert fetched.content == JPEG
        assert "immutable" in fetched.headers["cache-control"]

        removed = await client.delete("/api/account/avatar", headers=headers)
        assert removed.status_code == 200
        assert removed.json()["avatar_version"] == 2
        assert (await client.get(f"/api/avatars/{user_id}?v={version}")).status_code == 404

    async with SessionLocal() as db:
        assert await db.scalar(select(User).where(User.id == user_id)) is not None
        await db.execute(delete(User).where(User.id == user_id))
        await db.commit()
