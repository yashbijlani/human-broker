"""POST /api/profile/reset: blank-slate reset of what the agent knows.

The reset erases the learned profile (markdown, structured index, hidden
sections, approval, typed fields) but leaves account-level settings such as
dating_open untouched.
"""

import uuid
from datetime import date, datetime, timezone

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select

from app.agent.engine import PersonalAgentEngine
from app.agent.wiki import build_initial_profile_markdown
from app.api.deps import provision_user_records
from app.core.database import SessionLocal, engine as db_engine
from app.core.security import create_token
from app.main import app
from app.models.entities import IntroductionRequest, Profile, ProfileEmbedding, User


RICH_MD = """# Rich User

> Systems engineer

## Summary
Systems engineer in Berlin building calm software.

## Preferences & Who They Want to Meet

- Wants to meet a life partner.

## Goals

- SECRETGOAL find a technical cofounder.
"""


async def _cleanup(db, user_id: uuid.UUID) -> None:
    await db.execute(
        delete(IntroductionRequest).where(
            (IntroductionRequest.sender_id == user_id)
            | (IntroductionRequest.recipient_id == user_id)
        )
    )
    await db.execute(delete(Profile).where(Profile.user_id == user_id))
    await db.execute(delete(ProfileEmbedding).where(ProfileEmbedding.user_id == user_id))
    await db.execute(delete(User).where(User.id == user_id))
    await db.commit()


@pytest.mark.asyncio
async def test_profile_reset_blanks_learned_profile_keeps_settings():
    await db_engine.dispose()
    async with SessionLocal() as db:
        user = await provision_user_records(
            db, f"reset-{uuid.uuid4().hex[:10]}@test.local", "Rich User", password_hash="x"
        )
        user.email_verified_at = datetime.now(timezone.utc)
        user.date_of_birth = date(1992, 3, 1)
        user.adult_attested_at = datetime.now(timezone.utc)
        user.dating_open = True  # account setting: reset must not touch it
        user.open_to_recruiter_contact = True
        engine = PersonalAgentEngine(db=db)
        profile = await engine.ensure_profile(user)
        profile.profile_markdown = RICH_MD
        profile.headline = "Systems engineer"
        profile.structured_data = {
            "skills": ["Python"],
            "looking_for": ["a life partner"],
            "goals": ["SECRETGOAL"],
            "interests": [],
            "location": "Berlin",
        }
        profile.hidden_sections = ["Goals"]
        profile.profile_approved = True
        profile.profile_approved_at = datetime.now(timezone.utc)
        profile.seniority = "senior"
        profile.remote_preference = "remote"
        profile.availability = "available_now"
        profile.primary_role = "engineer"
        profile.years_experience = 7
        db.add(ProfileEmbedding(user_id=user.id, model="test-model", content_hash="seed", embedding=[0.0] * 1536))
        version_before = profile.version
        await db.commit()
        user_id, email, display_name = user.id, user.email, user.display_name

    try:
        headers = {"Authorization": f"Bearer {create_token(user_id, email=email)}"}
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            res = await client.post("/api/profile/reset", headers=headers)
            assert res.status_code == 200, res.text
            body = res.json()
            assert body["profile_approved"] is False
            assert body["profile_version"] == version_before + 1
            assert body["profile_summary"]["display_name"] == display_name

        async with SessionLocal() as db:
            profile = await db.scalar(
                select(Profile).where(Profile.user_id == user_id)
            )
            assert profile is not None
            assert profile.profile_markdown == build_initial_profile_markdown(display_name)
            assert "SECRETGOAL" not in profile.profile_markdown
            assert "life partner" not in profile.profile_markdown.lower()
            assert profile.structured_data == {}
            assert profile.hidden_sections == []
            assert profile.profile_approved is False
            assert profile.profile_approved_at is None
            assert profile.headline == f"{display_name} on NameOne"
            assert profile.seniority is None
            assert profile.remote_preference is None
            assert profile.availability is None
            assert profile.primary_role is None
            assert profile.years_experience is None
            assert profile.version == version_before + 1
            user = await db.get(User, user_id)
            assert user.dating_open is True
            assert user.open_to_recruiter_contact is True
            embeddings = (
                await db.scalars(
                    select(ProfileEmbedding).where(ProfileEmbedding.user_id == user_id)
                )
            ).all()
            assert embeddings == []
    finally:
        async with SessionLocal() as db:
            await _cleanup(db, user_id)
