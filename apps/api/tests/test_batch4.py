import uuid

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.exc import IntegrityError

from app.core.database import SessionLocal, engine
from app.main import app
from app.models.entities import IntroductionRequest, User


async def _login(client, email):
    response = await client.post("/api/auth/demo-login", json={"email": email})
    assert response.status_code == 200, response.text
    return response.json(), {"Authorization": f"Bearer {response.json()['token']}"}


async def _dispatch(maya_id, julian_id):
    """Server-side dispatch (external packet endpoint removed, audit P0.2)."""
    from uuid import UUID

    from app.agent.engine import PersonalAgentEngine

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
                {"recipient_user_id": julian_id, "match_score": 88, "sender_reason": "Aligned goals."}
            ],
        )
        await db.commit()
        assert len(reqs) == 1


@pytest.mark.asyncio
async def test_pending_pair_unique_index_and_read_state():
    await engine.dispose()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test", timeout=180.0) as client:
        assert (await client.post("/api/auth/reset-demo")).status_code == 200
        maya, maya_headers = await _login(client, "maya@nameone.dev")
        julian, julian_headers = await _login(client, "julian@nameone.dev")

        assert (await client.post("/api/profile/approve", headers=maya_headers, json={})).status_code == 200
        await _dispatch(maya["user"]["id"], julian["user"]["id"])

        inbox = (await client.get("/api/requests/incoming", headers=julian_headers)).json()
        assert inbox["new_count"] >= 1, "a fresh request should be unread"
        assert inbox["total_count"] >= 1

        # SQL pagination: one row per page, with a cursor.
        page = (await client.get("/api/requests/incoming?limit=1", headers=julian_headers)).json()
        assert len(page["incoming_requests"]) == 1
        assert page["next_offset"] == 1
        if inbox["total_count"] > 1:
            second = (await client.get(
                "/api/requests/incoming?limit=1&offset=1", headers=julian_headers
            )).json()
            assert second["incoming_requests"][0]["id"] != page["incoming_requests"][0]["id"]

        assert (await client.post("/api/requests/incoming/seen", headers=julian_headers)).status_code == 200
        after = (await client.get("/api/requests/incoming", headers=julian_headers)).json()
        assert after["new_count"] == 0, "opening the inbox clears the unread counter"

        # Outgoing seen-state is independent.
        outgoing = (await client.get("/api/requests/outgoing", headers=maya_headers)).json()
        assert "new_count" in outgoing
        assert (await client.post("/api/requests/outgoing/seen", headers=maya_headers)).status_code == 200
        assert (await client.get("/api/requests/outgoing", headers=maya_headers)).json()["new_count"] == 0


@pytest.mark.asyncio
async def test_database_rejects_duplicate_pending_pair():
    await engine.dispose()
    suffix = uuid.uuid4().hex[:8]
    async with SessionLocal() as session:
        first = User(
            email=f"pair.a.{suffix}@example.com",
            display_name="Pair A",
            agent_name="A",
            agent_handle=f"pair-a-{suffix}",
        )
        second = User(
            email=f"pair.b.{suffix}@example.com",
            display_name="Pair B",
            agent_name="B",
            agent_handle=f"pair-b-{suffix}",
        )
        session.add_all([first, second])
        await session.flush()

        def request(reason: str) -> IntroductionRequest:
            return IntroductionRequest(
                sender_id=first.id,
                recipient_id=second.id,
                sender_name=first.display_name,
                sender_agent_handle=first.agent_handle,
                recipient_name=second.display_name,
                recipient_agent_handle=second.agent_handle,
                search_intent="test",
                search_criteria={},
                sender_profile_md="# A",
                sender_reason=reason,
                compatibility_score=70,
                compatibility_explanation="test",
                status="pending",
            )

        session.add(request("first"))
        await session.flush()
        session.add(request("second"))
        with pytest.raises(IntegrityError):
            await session.flush()
        await session.rollback()


@pytest.mark.asyncio
async def test_candidate_deselection_sends_only_selected():
    await engine.dispose()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test", timeout=240.0) as client:
        assert (await client.post("/api/auth/reset-demo")).status_code == 200
        maya, maya_headers = await _login(client, "maya@nameone.dev")

        found = await client.post(
            "/api/agent/chat",
            headers=maya_headers,
            json={"content": "Find me a product designer interested in calm AI interfaces."},
        )
        assert found.status_code == 200, found.text
        meta = found.json()["assistant_message"]["metadata"]
        pending_id = meta["pending_outreach_id"]
        candidates = meta["matched_candidates"]
        assert len(candidates) >= 1

        chosen = candidates[0]["recipient_user_id"]
        approved = await client.post(
            "/api/profile/approve",
            headers=maya_headers,
            json={"pending_outreach_id": pending_id, "selected_recipient_ids": [chosen]},
        )
        assert approved.status_code == 200, approved.text
        body = approved.json()
        assert body["dispatched_count"] == 1
        assert body["dispatched_requests"][0]["recipient_name"] == candidates[0]["recipient_name"]

        outgoing = (await client.get("/api/requests/outgoing", headers=maya_headers)).json()
        assert outgoing["total_count"] == 1

        # Re-approving does not send to the deselected candidate later.
        again = await client.post(
            "/api/profile/approve", headers=maya_headers, json={"pending_outreach_id": pending_id}
        )
        assert again.status_code == 200
        assert again.json()["dispatched_count"] == 0
