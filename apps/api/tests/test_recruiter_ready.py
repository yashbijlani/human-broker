"""Recruiter-ready slice: typed profiles + resume import, QueryPlan filters,
saved searches, evidence snippets, job-goal recruiter opt-in, embeddings provider."""

import uuid
from datetime import date, datetime, timezone
from types import SimpleNamespace

import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select

from app.agent.engine import PersonalAgentEngine
from app.agent.intents import candidate_passes_query_filters
from app.agent.text import build_search_criteria, extract_resume_facts
from app.ai.opencode_go import OpenCodeGoProvider
from app.api.deps import provision_user_records
from app.core.database import SessionLocal, engine as db_engine
from app.core.security import create_token
from app.main import app
from app.models.entities import (
    AgentMessage,
    IntroductionRequest,
    PendingOutreach,
    Profile,
    ProfileImpression,
    SavedSearch,
    SearchEvent,
    User,
)


async def _provision(db, name: str, *, markdown: str | None = None) -> tuple[User, Profile]:
    user = await provision_user_records(
        db, f"recruit-{uuid.uuid4().hex[:10]}@test.local", name, password_hash="x"
    )
    user.email_verified_at = datetime.now(timezone.utc)
    user.date_of_birth = date(1992, 3, 1)
    user.adult_attested_at = datetime.now(timezone.utc)
    engine = PersonalAgentEngine(db=db)
    profile = await engine.ensure_profile(user)
    if markdown is not None:
        profile.profile_markdown = markdown
        profile.headline = markdown.splitlines()[0][:120]
        profile.profile_approved = True
    await db.flush()
    return user, profile


async def _cleanup(db, user_ids: list[uuid.UUID]) -> None:
    await db.execute(delete(SavedSearch).where(SavedSearch.user_id.in_(user_ids)))
    await db.execute(delete(ProfileImpression).where(
        ProfileImpression.profile_user_id.in_(user_ids) | ProfileImpression.viewer_id.in_(user_ids)
    ))
    await db.execute(delete(SearchEvent).where(SearchEvent.user_id.in_(user_ids)))
    await db.execute(delete(AgentMessage).where(AgentMessage.user_id.in_(user_ids)))
    await db.execute(delete(PendingOutreach).where(PendingOutreach.user_id.in_(user_ids)))
    await db.execute(delete(IntroductionRequest).where(
        IntroductionRequest.sender_id.in_(user_ids) | IntroductionRequest.recipient_id.in_(user_ids)
    ))
    await db.execute(delete(Profile).where(Profile.user_id.in_(user_ids)))
    for uid in user_ids:
        user = await db.get(User, uid)
        if user:
            await db.delete(user)
    await db.commit()


def _headers(user: User) -> dict:
    return {"Authorization": f"Bearer {create_token(user.id, email=user.email)}"}


COMPLETE = "# {name}\n\nJazz drummer in Berlin who loves live improvisation and vinyl records.\n"


@pytest.mark.asyncio
async def test_resume_import_sets_typed_fields_and_structured_skills():
    await db_engine.dispose()
    async with SessionLocal() as db:
        user, _ = await _provision(db, "Resume Person", markdown=COMPLETE.format(name="Resume Person"))
        ids = [user.id]
        try:
            await db.commit()
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                r = await client.post(
                    "/api/profile/import-resume-file",
                    files={"file": ("resume.txt", b"Senior Rust engineer, 6+ years experience, remote, based in Berlin, available immediately, no sponsorship needed, $120k", "text/plain")},
                    headers=_headers(user),
                )
                assert r.status_code == 200, r.text
                facts = r.json()["facts"]
                r = await client.post(
                    "/api/profile/import-resume/confirm",
                    json=facts,
                    headers=_headers(user),
                )
                assert r.status_code == 200, r.text
                typed = r.json()["typed"]
                assert typed["seniority"] == "senior"
                assert typed["years_experience"] >= 6
                assert typed["remote_preference"] == "remote"
            uid = user.id
            db.expire_all()
            profile = await db.scalar(select(Profile).where(Profile.user_id == uid))
            assert profile is not None
            assert profile.seniority == "senior"
            skills = [s.lower() for s in (profile.structured_data or {}).get("skills") or []]
            assert any("rust" in s for s in skills), skills
            assert "berlin" in str((profile.structured_data or {}).get("location") or "").lower()
        finally:
            await db.rollback()
        await _cleanup(db, ids)


def test_build_search_criteria_parses_queryplan_filters():
    c = build_search_criteria("senior remote Rust engineers in Berlin with 5+ years, must know Rust")
    assert c.seniority == "senior"
    assert c.remote == "remote"
    assert c.location, "expected a canonical location"
    assert "berlin" in c.location.lower()
    assert c.min_years == 5
    assert c.must_skills


def test_candidate_passes_query_filters_hard_and_unknown():
    criteria = build_search_criteria("senior remote Rust engineers in Berlin with 5+ years")
    junior = SimpleNamespace(seniority="junior", remote_preference="remote", years_experience=8,
                             availability=None, structured_data={"location": "Berlin", "skills": ["rust"]},
                             headline="Rust dev Berlin", profile_markdown="# J\n\nRust in Berlin")
    assert candidate_passes_query_filters(criteria, junior) is False
    unknown = SimpleNamespace(seniority=None, remote_preference=None, years_experience=None,
                              availability=None, structured_data={}, headline="", profile_markdown="")
    assert candidate_passes_query_filters(criteria, unknown) is True
    senior = SimpleNamespace(seniority="senior", remote_preference="remote", years_experience=8,
                             availability=None, structured_data={"location": "Berlin", "skills": ["rust"]},
                             headline="Senior Rust Berlin", profile_markdown="# S\n\nRust in Berlin")
    assert candidate_passes_query_filters(criteria, senior) is True


@pytest.mark.asyncio
async def test_saved_searches_crud_and_run_new_matches():
    await db_engine.dispose()
    async with SessionLocal() as db:
        searcher, _ = await _provision(db, "Searcher Person", markdown=COMPLETE.format(name="Searcher Person"))
        candidate, _ = await _provision(db, "Drummer Person", markdown=COMPLETE.format(name="Drummer Person"))
        other, _ = await _provision(db, "Other Person", markdown=COMPLETE.format(name="Other Person"))
        ids = [searcher.id, candidate.id, other.id]
        try:
            await db.commit()
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                r = await client.post("/api/saved-searches", json={"query_text": "jazz drummers in Berlin"}, headers=_headers(searcher))
                assert r.status_code == 200, r.text
                saved = r.json()
                saved_id = saved["id"]

                r = await client.get("/api/saved-searches", headers=_headers(searcher))
                assert r.status_code == 200
                assert any(s["id"] == saved_id for s in r.json())

                r = await client.post(f"/api/saved-searches/{saved_id}/run", headers=_headers(searcher))
                assert r.status_code == 200, r.text
                body = r.json()
                assert body["candidates"], body
                assert str(candidate.id) in body["new_matches"]

                r = await client.post(f"/api/saved-searches/{saved_id}/run", headers=_headers(searcher))
                assert r.status_code == 200, r.text
                assert r.json()["new_matches"] == []

                r = await client.delete(f"/api/saved-searches/{saved_id}", headers=_headers(other))
                assert r.status_code == 404, r.text

                r = await client.delete(f"/api/saved-searches/{saved_id}", headers=_headers(searcher))
                assert r.status_code == 200, r.text
                assert r.json()["deleted"] is True
        finally:
            await db.rollback()
        await _cleanup(db, ids)


@pytest.mark.asyncio
async def test_evidence_snippets_redacted_and_hidden_excluded():
    await db_engine.dispose()
    async with SessionLocal() as db:
        searcher, sprof = await _provision(db, "Evidence Searcher", markdown=COMPLETE.format(name="Evidence Searcher"))
        cand_md = (
            "# Evidence Candidate\n\nJazz drummer in Berlin who loves live improvisation and vinyl records.\n\n"
            "## Current Goals\n\n- underwater unicycle racing champion training\n"
        )
        candidate, cprof = await _provision(db, "Evidence Candidate", markdown=cand_md)
        cprof.hidden_sections = ["Current Goals"]
        await db.flush()
        ids = [searcher.id, candidate.id]
        try:
            engine = PersonalAgentEngine(db=db)
            criteria = build_search_criteria("jazz drummers in Berlin")
            selected, _summary = await engine.discover_and_rank_candidates(searcher, sprof, criteria)
            mine = [s for s in selected if s["recipient_user_id"] == str(candidate.id)]
            assert mine, selected
            evidence = mine[0].get("evidence") or []
            assert evidence, "expected evidence lines"
            joined = " ".join(evidence)
            assert "jazz" in joined.lower()
            assert "underwater unicycle" not in joined.lower()
        finally:
            await db.rollback()
        await _cleanup(db, ids)


@pytest.mark.asyncio
async def test_onboarding_job_goal_flips_recruiter_opt_in():
    await db_engine.dispose()
    async with SessionLocal() as db:
        user, _ = await _provision(db, "Job Seeker", markdown=COMPLETE.format(name="Job Seeker"))
        ids = [user.id]
        try:
            await db.commit()
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                r = await client.patch("/api/account/onboarding-goals", json={"goals": ["job"]}, headers=_headers(user))
                assert r.status_code == 200, r.text
                assert r.json()["open_to_recruiter_contact"] is True
                r = await client.patch("/api/account/onboarding-goals", json={"goals": ["people"]}, headers=_headers(user))
                assert r.status_code == 200, r.text
                assert r.json()["open_to_recruiter_contact"] is False
        finally:
            await db.rollback()
        await _cleanup(db, ids)


@pytest.mark.asyncio
async def test_opencode_go_embed_uses_custom_base_and_key():
    seen = {}

    def handler(request: httpx.Request):
        seen["url"] = str(request.url)
        seen["auth"] = request.headers.get("authorization")
        return httpx.Response(200, json={"data": [{"embedding": [0.1, 0.2]}]})

    settings = SimpleNamespace(
        ai_base_url="https://opencode.ai/zen/go/v1",
        ai_api_key="chat-key",
        ai_fast_model="glm-5.2",
        ai_reasoning_model="glm-5.2",
        ai_embedding_model="text-embedding-3-small",
        ai_embedding_base_url="https://embed.example/v1",
        ai_embedding_api_key="embed-key",
    )
    provider = OpenCodeGoProvider(settings, httpx.MockTransport(handler))
    vectors = await provider.embed(["hello"])
    assert vectors == [[0.1, 0.2]]
    assert seen["url"].endswith("/v1/embeddings"), seen
    assert seen["auth"] == "Bearer embed-key"


def test_resume_senior_high_school_is_not_seniority():
    facts = extract_resume_facts(
        "Jane Doe\n\nEducation\nSenior High School, Jakarta (2015-2018)\n"
        "Worked in retail sales for two years after graduating.\n"
    )
    assert facts.get("seniority") != "senior"


def test_resume_uppercase_title_line_is_primary_role():
    facts = extract_resume_facts(
        "Budi Santoso\nMECHANICAL ENGINEER\nJakarta, Indonesia\n\n"
        "Maintains production machinery and drawings.\n"
    )
    assert "MECHANICAL ENGINEER" in (facts.get("primary_role") or "")
    assert facts.get("location") == "Jakarta"


def test_resume_taxonomy_skills_and_no_header_junk():
    facts = extract_resume_facts(
        "Curriculum Vitae\n+6285726077208 someone@example.com\n\n"
        "DevOps engineer with Kubernetes, Terraform and Python experience "
        "building CI/CD pipelines on AWS.\n"
    )
    skills = facts.get("skills") or []
    assert "kubernetes" in skills
    assert "terraform" in skills
    assert "python" in skills
    assert "+6285726077208" not in skills
    assert "curriculum" not in skills


def test_resume_years_patterns():
    assert extract_resume_facts("Engineer with over 7 years of experience in QA.")[
        "years_experience"
    ] == 7
    since = extract_resume_facts("Working in sales since 2019.")
    assert since["years_experience"] == datetime.now(timezone.utc).year - 2019


def test_resume_location_and_availability():
    assert extract_resume_facts("Based in Surabaya, available for immediate joining.")[
        "location"
    ] == "Surabaya"
    facts = extract_resume_facts("Designer based in Bandung, available for immediate joining.")
    assert facts["location"] == "Bandung"
    assert facts["availability"] == "available_now"
