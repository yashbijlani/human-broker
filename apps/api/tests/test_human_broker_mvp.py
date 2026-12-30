import uuid
import pytest
from httpx import ASGITransport, AsyncClient

from app.agent.wiki import deterministic_profile_ingest
from app.core.database import engine
from app.main import app


@pytest.mark.asyncio
async def test_llm_wiki_deduplication_and_contradiction_update():
    res1 = deterministic_profile_ingest(
        display_name="Alex Rivera",
        current_markdown="# Alex Rivera\n",
        current_structured={},
        user_message="I am a backend engineer based in Austin. I love distributed systems and jazz.",
    )
    assert res1.should_update is True
    assert "Austin" in res1.updated_profile_markdown
    assert "distributed systems" in res1.updated_profile_markdown

    # Duplicate message should not duplicate bullets
    res2 = deterministic_profile_ingest(
        display_name="Alex Rivera",
        current_markdown=res1.updated_profile_markdown,
        current_structured=res1.structured_data.model_dump(),
        user_message="I love distributed systems and jazz.",
    )
    assert res2.should_update is False

    # Contradiction / correction should overwrite location cleanly
    res3 = deterministic_profile_ingest(
        display_name="Alex Rivera",
        current_markdown=res1.updated_profile_markdown,
        current_structured=res1.structured_data.model_dump(),
        user_message="Actually I moved to Seattle and now work on Rust compilers.",
    )
    assert res3.should_update is True
    assert "Seattle" in res3.updated_profile_markdown
    assert "Austin" not in res3.updated_profile_markdown


@pytest.mark.asyncio
async def test_two_demo_users_full_agent_to_agent_lifecycle():
    await engine.dispose()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. Reset demo state
        r_reset = await client.post("/api/auth/reset-demo")
        assert r_reset.status_code == 200

        # 2. List demo users
        r_demos = await client.get("/api/auth/demo-users")
        assert r_demos.status_code == 200
        demos = r_demos.json()["demo_users"]
        assert len(demos) >= 2

        # 3. Log in as Maya Lin (profile_approved starts False so we test first-request review gate)
        r_maya = await client.post("/api/auth/demo-login", json={"email": "maya@nameone.dev"})
        assert r_maya.status_code == 200
        maya_token = r_maya.json()["token"]
        maya_headers = {"Authorization": f"Bearer {maya_token}"}

        # 4. Maya asks her agent what it knows about her
        r_know = await client.post(
            "/api/agent/chat",
            headers=maya_headers,
            json={"content": "What do you know about me?"},
        )
        assert r_know.status_code == 200
        assert "what i know about you" in r_know.json()["assistant_message"]["content"].lower()

        # 5. Maya asks her agent to find a product designer interested in calm AI interfaces
        r_find = await client.post(
            "/api/agent/chat",
            headers=maya_headers,
            json={
                "content": "Find me a product designer or frontend architect interested in calm AI interfaces and typography."
            },
        )
        assert r_find.status_code == 200
        find_meta = r_find.json()["assistant_message"]["metadata"]
        assert find_meta.get("requires_profile_approval") is False
        pending_id = find_meta.get("pending_outreach_id")
        assert pending_id is not None

        # 6. Maya reviews and approves her profile.md, dispatching the outgoing request(s)
        r_approve = await client.post(
            "/api/profile/approve",
            headers=maya_headers,
            json={"pending_outreach_id": pending_id},
        )
        assert r_approve.status_code == 200
        assert r_approve.json()["profile_approved"] is True
        assert r_approve.json()["dispatched_count"] >= 1

        # 7. Check Maya's Outgoing Requests
        r_outgoing = await client.get("/api/requests/outgoing", headers=maya_headers)
        assert r_outgoing.status_code == 200
        outgoing_list = r_outgoing.json()["outgoing_requests"]
        assert len(outgoing_list) >= 1
        julian_req = next(
            (req for req in outgoing_list if "Julian" in req["recipient_name"]),
            outgoing_list[0],
        )
        assert julian_req["status"] == "pending"
        assert len(julian_req["sender_reason"]) > 10

        # 8. Log in as Julian Vance and check Incoming Requests
        r_julian = await client.post(
            "/api/auth/demo-login", json={"email": "julian@nameone.dev"}
        )
        assert r_julian.status_code == 200
        julian_token = r_julian.json()["token"]
        julian_headers = {"Authorization": f"Bearer {julian_token}"}

        r_incoming = await client.get("/api/requests/incoming", headers=julian_headers)
        assert r_incoming.status_code == 200
        incoming_list = r_incoming.json()["incoming_requests"]
        assert len(incoming_list) >= 2  # Seeded Elena request + new Maya request

        # Verify ALL requests are returned and sorted by agent_rank
        ranks = [r["agent_rank"] for r in incoming_list]
        assert ranks == sorted(ranks)
        for req in incoming_list:
            assert 0 <= req["compatibility_score"] <= 100
            assert len(req["compatibility_explanation"]) > 15

        # 9. Julian instructs his agent via chat to prioritize systems engineers working on LLM Wikis
        r_rerank = await client.post(
            "/api/agent/chat",
            headers=julian_headers,
            json={
                "content": "Rank my incoming requests prioritizing systems engineers building Karpathy LLM Wikis in SF."
            },
        )
        assert r_rerank.status_code == 200
        assert r_rerank.json()["assistant_message"]["metadata"].get("incoming_reordered") is True

        # Verify all incoming requests are STILL displayed (none hidden!)
        r_incoming_after = await client.get("/api/requests/incoming", headers=julian_headers)
        assert r_incoming_after.status_code == 200
        assert r_incoming_after.json()["total_count"] == len(incoming_list)

        # 10. Julian manually accepts Maya's request
        maya_incoming = next(
            (r for r in r_incoming_after.json()["incoming_requests"] if "Maya" in r["sender_name"]),
            r_incoming_after.json()["incoming_requests"][0],
        )
        r_accept = await client.post(
            f"/api/requests/{maya_incoming['id']}/respond",
            headers=julian_headers,
            json={"decision": "accepted"},
        )
        assert r_accept.status_code == 200
        assert r_accept.json()["request"]["status"] == "accepted"

        # A match leaves the inbox; the conversation replaces it.
        r_incoming_after_accept = await client.get(
            "/api/requests/incoming", headers=julian_headers
        )
        remaining_ids = [r["id"] for r in r_incoming_after_accept.json()["incoming_requests"]]
        assert maya_incoming["id"] not in remaining_ids

        # 11. Maya sees her outgoing request to Julian is now Accepted
        # Accepted introductions leave the Outgoing list: the thread in Messages replaces it.
        r_maya_out_after = await client.get("/api/requests/outgoing", headers=maya_headers)
        assert all(
            r["id"] != maya_incoming["id"]
            for r in r_maya_out_after.json()["outgoing_requests"]
        )
    await engine.dispose()


@pytest.mark.asyncio
async def test_two_new_users_signup_and_connect():
    await engine.dispose()
    transport = ASGITransport(app=app)
    suffix = uuid.uuid4().hex[:6]
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # User 1 signs up
        r1 = await client.post(
            "/api/auth/signup",
            json={
                "email": f"claire.{suffix}@example.com",
                "password": "secure-password-1",
                "display_name": "Claire Zhang",
                "date_of_birth": "1990-01-01",
                "accept_terms": True,
            },
        )
        assert r1.status_code == 200
        l1 = await client.post(
            "/api/auth/login",
            json={"email": f"claire.{suffix}@example.com", "password": "secure-password-1"},
        )
        assert l1.status_code == 200, l1.text
        h1 = {"Authorization": f"Bearer {l1.json()['token']}"}

        # User 2 signs up
        r2 = await client.post(
            "/api/auth/signup",
            json={
                "email": f"devon.{suffix}@example.com",
                "password": "secure-password-2",
                "display_name": "Devon Brooks",
                "date_of_birth": "1990-01-01",
                "accept_terms": True,
            },
        )
        assert r2.status_code == 200
        l2 = await client.post(
            "/api/auth/login",
            json={"email": f"devon.{suffix}@example.com", "password": "secure-password-2"},
        )
        assert l2.status_code == 200, l2.text
        h2 = {"Authorization": f"Bearer {l2.json()['token']}"}

        # Both talk to their agents to build their profile.md
        c1 = await client.post(
            "/api/agent/chat",
            headers=h1,
            json={
                "content": "I am a biotech computational researcher in Boston working on protein design and Python."
            },
        )
        assert c1.status_code == 200
        assert c1.json()["profile_version"] >= 2

        c2 = await client.post(
            "/api/agent/chat",
            headers=h2,
            json={
                "content": "I'm a machine learning engineer in Boston interested in protein folding, biotech, and Rust."
            },
        )
        assert c2.status_code == 200
        assert c2.json()["profile_version"] >= 2

        # Claire approves her profile and asks her agent to find someone in biotech / protein folding
        await client.post("/api/profile/approve", headers=h1, json={})
        find_res = await client.post(
            "/api/agent/chat",
            headers=h1,
            json={
                "content": "Find me someone interested in protein folding and biotech machine learning in Boston."
            },
        )
        assert find_res.status_code == 200
        meta = find_res.json()["assistant_message"]["metadata"]
        # Nothing leaves the account until the human sends the draft.
        assert not meta.get("dispatched_requests")
        assert meta.get("pending_outreach_id")
        sent = await client.post(
            "/api/profile/approve",
            headers=h1,
            json={"pending_outreach_id": meta["pending_outreach_id"]},
        )
        assert sent.status_code == 200
        assert sent.json()["dispatched_count"] >= 1
    await engine.dispose()
