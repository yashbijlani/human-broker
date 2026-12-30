"""Regression tests for the security-audit remediation slice."""

import uuid
from datetime import date, datetime, timezone

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, func, select

from app.api import saved_searches
from app.api.deps import limiter, provision_user_records
from app.core.config import get_settings
from app.core.database import SessionLocal, engine as db_engine
from app.core.security import create_token, hash_password
from app.main import app
from app.models.entities import (
    Profile,
    ProfileImpression,
    SavedSearch,
    SearchEvent,
    User,
)


def _headers(user: User) -> dict:
    return {"Authorization": f"Bearer {create_token(user.id, email=user.email)}"}


def _client() -> AsyncClient:
    return AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test", timeout=120.0
    )


async def _provision(db, name: str, *, password_hash: str = "x") -> User:
    user = await provision_user_records(
        db,
        f"secfix-{uuid.uuid4().hex[:10]}@test.local",
        name,
        password_hash=password_hash,
    )
    user.email_verified_at = datetime.now(timezone.utc)
    user.date_of_birth = date(1992, 3, 1)
    user.adult_attested_at = datetime.now(timezone.utc)
    await db.flush()
    return user


async def _cleanup(db, user_ids) -> None:
    db.expire_all()
    await db.execute(
        delete(ProfileImpression).where(
            ProfileImpression.viewer_id.in_(user_ids)
            | ProfileImpression.profile_user_id.in_(user_ids)
        )
    )
    await db.execute(delete(SearchEvent).where(SearchEvent.user_id.in_(user_ids)))
    await db.execute(delete(SavedSearch).where(SavedSearch.user_id.in_(user_ids)))
    await db.execute(delete(Profile).where(Profile.user_id.in_(user_ids)))
    for uid in user_ids:
        user = await db.get(User, uid)
        if user:
            await db.delete(user)
    await db.commit()


@pytest.mark.asyncio
async def test_per_ip_blocked_requests_do_not_exhaust_global_auth_bucket(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "auth_rate_limit_max", 1)
    monkeypatch.setattr(settings, "auth_global_rate_limit_max", 5)
    monkeypatch.setattr(settings, "trust_proxy_headers", True)
    reset = getattr(limiter, "reset", None)
    if reset:
        reset()
    try:
        async with _client() as client:
            # IP A: one allowed request, then per-IP 429s. Those 429s must NOT keep
            # incrementing auth:global.
            first = await client.post(
                "/api/auth/password/forgot",
                json={"email": "nobody@example.com"},
                headers={"x-forwarded-for": "203.0.113.10"},
            )
            assert first.status_code == 200
            for _ in range(6):
                blocked = await client.post(
                    "/api/auth/password/forgot",
                    json={"email": "nobody@example.com"},
                    headers={"x-forwarded-for": "203.0.113.10"},
                )
                assert blocked.status_code == 429
            # A different address still has its own budget and global is not exhausted.
            other = await client.post(
                "/api/auth/password/forgot",
                json={"email": "nobody@example.com"},
                headers={"x-forwarded-for": "203.0.113.11"},
            )
            assert other.status_code == 200, other.text
    finally:
        if reset:
            reset()


@pytest.mark.asyncio
async def test_saved_search_run_records_search_event_and_impression():
    await db_engine.dispose()
    async with SessionLocal() as db:
        searcher = await _provision(db, "Sec Searcher")
        candidate = await _provision(db, "Sec Drummer")
        searcher_profile = await db.scalar(
            select(Profile).where(Profile.user_id == searcher.id)
        )
        searcher_profile.profile_markdown = (
            "# Sec Searcher\n\nJazz fan in Berlin looking for drummers to jam with."
        )
        searcher_profile.headline = "Jazz fan in Berlin"
        profile = await db.scalar(select(Profile).where(Profile.user_id == candidate.id))
        profile.profile_markdown = (
            "# Sec Drummer\n\nJazz drummer in Berlin who loves live improvisation and vinyl records."
        )
        profile.headline = "Jazz drummer in Berlin"
        await db.commit()
        ids = [searcher.id, candidate.id]
        try:
            async with _client() as client:
                r = await client.post(
                    "/api/saved-searches",
                    json={"query_text": "jazz drummers in Berlin"},
                    headers=_headers(searcher),
                )
                assert r.status_code == 200, r.text
                saved_id = r.json()["id"]
                run = await client.post(
                    f"/api/saved-searches/{saved_id}/run", headers=_headers(searcher)
                )
                assert run.status_code == 200, run.text
                assert run.json()["candidates"]
            events = await db.scalar(
                select(func.count())
                .select_from(SearchEvent)
                .where(SearchEvent.user_id == searcher.id)
            )
            impressions = await db.scalar(
                select(func.count())
                .select_from(ProfileImpression)
                .where(
                    ProfileImpression.viewer_id == searcher.id,
                    ProfileImpression.profile_user_id == candidate.id,
                )
            )
            assert events == 1
            assert impressions >= 1
        finally:
            await _cleanup(db, ids)


@pytest.mark.asyncio
async def test_saved_searches_are_capped_per_user(monkeypatch):
    await db_engine.dispose()
    monkeypatch.setattr(saved_searches, "SAVED_SEARCHES_MAX_PER_USER", 1)
    async with SessionLocal() as db:
        user = await _provision(db, "Sec Saver")
        await db.commit()
        try:
            async with _client() as client:
                first = await client.post(
                    "/api/saved-searches",
                    json={"query_text": "jazz drummers in Berlin"},
                    headers=_headers(user),
                )
                assert first.status_code == 200, first.text
                second = await client.post(
                    "/api/saved-searches",
                    json={"query_text": "rust developers in Berlin"},
                    headers=_headers(user),
                )
                assert second.status_code == 400
                assert second.json()["error"]["code"] == "saved_search_limit"
        finally:
            await _cleanup(db, [user.id])


@pytest.mark.asyncio
async def test_delete_account_requires_password_for_password_accounts():
    await db_engine.dispose()
    async with SessionLocal() as db:
        user = await _provision(
            db, "Sec Deleter", password_hash=hash_password("correct-horse-battery")
        )
        await db.commit()
        try:
            async with _client() as client:
                no_pw = await client.request(
                    "DELETE", "/api/account?confirm=DELETE", headers=_headers(user)
                )
                assert no_pw.status_code == 403
                assert no_pw.json()["error"]["code"] == "password_required"
                wrong = await client.request(
                    "DELETE",
                    "/api/account?confirm=DELETE",
                    headers=_headers(user),
                    json={"password": "not-the-password"},
                )
                assert wrong.status_code == 403
                ok = await client.request(
                    "DELETE",
                    "/api/account?confirm=DELETE",
                    headers=_headers(user),
                    json={"password": "correct-horse-battery"},
                )
                assert ok.status_code == 200
        finally:
            await _cleanup(db, [user.id])


@pytest.mark.asyncio
async def test_resume_upload_accepts_body_larger_than_json_cap():
    await db_engine.dispose()
    async with SessionLocal() as db:
        user = await _provision(db, "Sec Uploader")
        await db.commit()
        try:
            text = ("Senior Rust engineer Berlin 6+ years of experience. " * 6000).encode()
            assert len(text) > 300 * 1024  # above the 256 KiB JSON body cap
            async with _client() as client:
                res = await client.post(
                    "/api/profile/import-resume-file",
                    headers=_headers(user),
                    files={"file": ("resume.txt", text, "text/plain")},
                )
                assert res.status_code == 200, res.text
                assert "facts" in res.json()
        finally:
            await _cleanup(db, [user.id])


@pytest.mark.asyncio
async def test_health_does_not_expose_model_details():
    async with _client() as client:
        res = await client.get("/health")
    assert res.status_code == 200
    assert res.json() == {"status": "ok", "database": "ok"}


@pytest.mark.asyncio
async def test_signup_response_is_uniform_for_new_and_existing_emails():
    suffix = uuid.uuid4().hex[:10]
    email = f"uniform-{suffix}@example.com"
    async with _client() as client:
        first = await client.post(
            "/api/auth/signup",
            json={
                "email": email,
                "password": "first-long-password",
                "display_name": "Uniform One",
                "age": 30,
                "accept_terms": True,
            },
        )
        assert first.status_code == 200
        assert first.json() == {"status": "verification_sent"}

        second = await client.post(
            "/api/auth/signup",
            json={
                "email": email,
                "password": "second-long-password",
                "display_name": "Uniform Two",
                "age": 30,
                "accept_terms": True,
            },
        )
        assert second.status_code == 200
        assert second.json() == first.json()
        assert "token" not in second.json()

        # The original password still works; the second signup did not overwrite it.
        ok = await client.post(
            "/api/auth/login", json={"email": email, "password": "first-long-password"}
        )
        assert ok.status_code == 200
        wrong = await client.post(
            "/api/auth/login", json={"email": email, "password": "second-long-password"}
        )
        assert wrong.status_code == 401

    async with SessionLocal() as db:
        user = await db.scalar(select(User).where(User.email == email))
        if user:
            from app.models.entities import AgentMessage, EmailToken

            await db.execute(delete(AgentMessage).where(AgentMessage.user_id == user.id))
            await db.execute(delete(EmailToken).where(EmailToken.user_id == user.id))
            await db.execute(delete(Profile).where(Profile.user_id == user.id))
            await db.delete(user)
            await db.commit()
