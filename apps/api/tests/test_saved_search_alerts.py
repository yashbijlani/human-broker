"""Saved-search alerts + cursor pagination regression tests."""

import uuid
from datetime import date, datetime, timedelta, timezone

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select

from app.agent.engine import PersonalAgentEngine
from app.api.deps import provision_user_records
from app.core.database import SessionLocal, engine as db_engine
from app.core.security import create_token
from app.main import app
from app.models.entities import IntroductionRequest, Profile, SavedSearch, User
from app.services import saved_search_alerts as alerts_service


async def _provision(db, name: str) -> User:
    user = await provision_user_records(
        db, f"alerts-{uuid.uuid4().hex[:10]}@test.local", name, password_hash="x"
    )
    user.email_verified_at = datetime.now(timezone.utc)
    user.date_of_birth = date(1992, 3, 1)
    user.adult_attested_at = datetime.now(timezone.utc)
    user.notifications_enabled = True
    await db.flush()
    engine = PersonalAgentEngine(db=db)
    profile = await engine.ensure_profile(user)
    profile.profile_markdown = f"# {name}\n\nSystems engineer in Berlin building calm software."
    profile.headline = "Systems engineer"
    await db.flush()
    return user


async def _cleanup(db, ids: list[uuid.UUID]) -> None:
    await db.execute(delete(SavedSearch).where(SavedSearch.user_id.in_(ids)))
    await db.execute(
        delete(IntroductionRequest).where(
            IntroductionRequest.sender_id.in_(ids)
            | IntroductionRequest.recipient_id.in_(ids)
        )
    )
    await db.execute(delete(Profile).where(Profile.user_id.in_(ids)))
    await db.execute(delete(User).where(User.id.in_(ids)))
    await db.commit()


@pytest.mark.asyncio
async def test_saved_search_alert_sends_once_for_new_matches(monkeypatch):
    await db_engine.dispose()
    sent: list[dict] = []
    state = {
        "candidates": [
            {
                "recipient_user_id": str(uuid.uuid4()),
                "recipient_name": "Maya",
                "sender_reason": "Shared focus on local-first tools",
                "match_score": 91,
            }
        ]
    }

    async def fake_discover(self, sender, sender_profile, criteria, **kwargs):
        return list(state["candidates"]), "summary"

    async def fake_audit(self, *args, **kwargs):
        return None

    async def fake_send(notes):
        sent.extend(notes)

    monkeypatch.setattr(PersonalAgentEngine, "discover_and_rank_candidates", fake_discover)
    monkeypatch.setattr(PersonalAgentEngine, "_record_search_audit", fake_audit)
    monkeypatch.setattr(alerts_service, "send_incoming_notifications", fake_send)

    async with SessionLocal() as db:
        user = await _provision(db, "Alert User")
        saved = SavedSearch(
            user_id=user.id,
            name="Cofounders",
            query_text="technical cofounder in Berlin",
            criteria={"intent_summary": "technical cofounder in Berlin"},
            intent_kind="cofounder",
            last_result_ids=[],
            alerts_enabled=True,
        )
        db.add(saved)
        await db.commit()
        saved_id, user_id = saved.id, user.id
        try:
            out = await alerts_service.run_saved_search_alerts()
            assert out["checked"] >= 1 and out["alerted"] >= 1
            assert any("Maya" in n["body"] and n["to"] == user.email for n in sent)
            async with SessionLocal() as check:
                row = await check.get(SavedSearch, saved_id)
                assert row.last_result_ids == [state["candidates"][0]["recipient_user_id"]]
                assert row.last_run_at is not None
                assert row.last_alerted_at is not None
            count_after_first = len(sent)
            # Immediate rerun sits inside the min-gap window -> no duplicate email.
            await alerts_service.run_saved_search_alerts()
            assert len(sent) == count_after_first

            # After the gap, same results produce no new alert; a new match does.
            async with SessionLocal() as db:
                row = await db.get(SavedSearch, saved_id)
                row.last_run_at = datetime.now(timezone.utc) - timedelta(days=2)
                await db.commit()
            await alerts_service.run_saved_search_alerts()
            assert len(sent) == count_after_first
            state["candidates"].append(
                {
                    "recipient_user_id": str(uuid.uuid4()),
                    "recipient_name": "Jonas",
                    "sender_reason": "Designs calm interfaces",
                    "match_score": 88,
                }
            )
            async with SessionLocal() as db:
                row = await db.get(SavedSearch, saved_id)
                row.last_run_at = datetime.now(timezone.utc) - timedelta(days=2)
                await db.commit()
            await alerts_service.run_saved_search_alerts()
            assert len(sent) == count_after_first + 1
            assert "Jonas" in sent[-1]["body"]

            # Alerts off -> nothing sent/checked.
            async with SessionLocal() as db:
                row = await db.get(SavedSearch, saved_id)
                row.alerts_enabled = False
                row.last_run_at = None
                await db.commit()
            before = len(sent)
            await alerts_service.run_saved_search_alerts()
            assert len(sent) == before
        finally:
            async with SessionLocal() as db:
                await _cleanup(db, [user_id])


@pytest.mark.asyncio
async def test_requests_cursor_pagination():
    await db_engine.dispose()
    async with SessionLocal() as db:
        user = await _provision(db, "Cursor User")
        other = await _provision(db, "Cursor Other")
        rows = []
        for i in range(3):
            row = IntroductionRequest(
                sender_id=user.id,
                recipient_id=other.id,
                sender_name=user.display_name,
                sender_agent_handle=user.agent_handle,
                recipient_name=other.display_name,
                recipient_agent_handle=other.agent_handle,
                search_intent=f"search-{i}",
                search_criteria={},
                sender_profile_md="x",
                sender_profile_summary={},
                recipient_profile_summary={},
                sender_reason="reason",
                sender_match_score=80,
                compatibility_score=80,
                compatibility_explanation="x",
                compatibility_breakdown={},
                agent_rank=1,
                matches_active_filter=True,
                status="declined",
                responded_at=datetime.now(timezone.utc),
            )
            db.add(row)
            rows.append(row)
        await db.commit()
        ids = [user.id, other.id]
        try:
            headers = {"Authorization": f"Bearer {create_token(user.id, email=user.email)}"}
            async with AsyncClient(
                transport=ASGITransport(app=app), base_url="http://test"
            ) as client:
                first = await client.get("/api/requests/outgoing?limit=1", headers=headers)
                assert first.status_code == 200, first.text
                body = first.json()
                assert len(body["outgoing_requests"]) == 1
                cursor = body.get("next_cursor")
                assert cursor
                second = await client.get(
                    f"/api/requests/outgoing?limit=1&cursor={cursor}", headers=headers
                )
                assert second.status_code == 200, second.text
                assert second.json()["outgoing_requests"][0]["id"] != body["outgoing_requests"][0]["id"]
                bad = await client.get(
                    "/api/requests/outgoing?cursor=not-a-cursor", headers=headers
                )
                assert bad.status_code == 400
        finally:
            async with SessionLocal() as db:
                await _cleanup(db, ids)


@pytest.mark.asyncio
async def test_saved_search_crud_and_alerts_toggle_api():
    await db_engine.dispose()
    async with SessionLocal() as db:
        user = await _provision(db, "CRUD User")
        user_id, email = user.id, user.email
        await db.commit()
    try:
        headers = {"Authorization": f"Bearer {create_token(user_id, email=email)}"}
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            created = await client.post(
                "/api/saved-searches",
                headers=headers,
                json={"query_text": "jazz drummers in Berlin"},
            )
            assert created.status_code == 200, created.text
            body = created.json()
            assert body["alerts_enabled"] is True
            sid = body["id"]
            patched = await client.patch(
                f"/api/saved-searches/{sid}",
                headers=headers,
                json={"alerts_enabled": False},
            )
            assert patched.status_code == 200, patched.text
            assert patched.json()["alerts_enabled"] is False
            listed = await client.get("/api/saved-searches", headers=headers)
            assert listed.status_code == 200
            assert any(s["id"] == sid and s["alerts_enabled"] is False for s in listed.json())
            removed = await client.delete(f"/api/saved-searches/{sid}", headers=headers)
            assert removed.status_code == 200
    finally:
        async with SessionLocal() as db:
            await _cleanup(db, [user_id])
