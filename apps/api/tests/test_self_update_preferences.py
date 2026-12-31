"""Self-update utterances ("change my preferences, I want to meet X instead")
must rewrite the profile — never run a people search over the literal words.

Regression for the reported gap: the agent answered a life-partner preference
change with friendship matches and left "Wants to meet new friends" in place.
"""

import uuid
from datetime import date, datetime, timezone

import pytest
from sqlalchemy import delete

from app.agent.engine import PersonalAgentEngine
from app.agent.text import build_search_criteria, classify_user_message
from app.agent.turn_support import detect_self_update, rewrite_preferences_section
from app.api.deps import provision_user_records
from app.core.database import SessionLocal, engine as db_engine
from app.models.entities import AgentMessage, IntroductionRequest, Profile, User

UTTERANCE = (
    "I want you to change my preferences, i wanna meet a life partner "
    "instead of new friends"
)

INITIAL_MD = """# {name}

> Systems engineer

## Summary
Systems engineer in Berlin building calm software.

## Preferences & Who They Want to Meet

- Wants to meet new friends.

## Goals

- Meet local people in Berlin.
"""


def _preferences_section(markdown: str) -> str:
    lines = markdown.splitlines()
    start = next(
        i for i, ln in enumerate(lines) if ln.strip().startswith("##") and "preferences" in ln.lower()
    )
    end = next(
        (j for j in range(start + 1, len(lines)) if lines[j].strip().startswith("## ")),
        len(lines),
    )
    return "\n".join(lines[start:end])


# ------------------------------------------------------------------ detector

def test_detector_screenshot_utterance():
    det = detect_self_update(UTTERANCE)
    assert det is not None
    assert det["desired"] == "a life partner"
    assert det["bullet"] == "Wants to meet a life partner."
    assert det["is_dating"] is True
    assert det["mixed_search"] is False


def test_detector_plain_searches_untouched():
    assert detect_self_update("find me jazz drummers in Berlin") is None
    assert detect_self_update("find me a cofounder in Berlin") is None
    assert detect_self_update("looking for a backend engineer in Berlin") is None


def test_detector_mixed_search_and_learn():
    det = detect_self_update("update my preferences and also find me a life partner")
    assert det is not None
    assert det["mixed_search"] is True
    assert det["desired"] == "a life partner"


def test_detector_non_dating_partner_wording():
    det = detect_self_update("change my preferences, I want to meet a business partner instead")
    assert det is not None
    assert det["is_dating"] is False


def test_classify_guard_is_learn_not_discover():
    c = classify_user_message(UTTERANCE, has_pending_outreach=False)
    assert c.intent == "chat_and_learn"
    assert c.shared_new_personal_info is True
    assert c.deterministic is True


def test_criteria_negation_stripped():
    criteria = build_search_criteria("life partner instead of new friends")
    blob = str(criteria.model_dump()).lower()
    assert "life partner" in blob
    assert "instead" not in blob
    assert "new friends" not in blob


def test_rewrite_preferences_section():
    md = INITIAL_MD.format(name="Test User")
    new_md, changed = rewrite_preferences_section(md, "Wants to meet a life partner.")
    assert changed is True
    section = _preferences_section(new_md)
    assert "life partner" in section
    assert "new friends" not in section
    assert "## Goals" in new_md and "Meet local people" in new_md


# ------------------------------------------------------------------ integration

async def _provision(db, *, attested: bool) -> tuple[User, Profile]:
    user = await provision_user_records(
        db, f"selfupdate-{uuid.uuid4().hex[:10]}@test.local", "Self Update", password_hash="x"
    )
    user.email_verified_at = datetime.now(timezone.utc)
    user.date_of_birth = date(1992, 3, 1)
    if attested:
        user.adult_attested_at = datetime.now(timezone.utc)
    else:
        # provision_user_records attests by default; clear for the unattested case.
        user.adult_attested_at = None
    await db.flush()
    engine = PersonalAgentEngine(db=db)
    profile = await engine.ensure_profile(user)
    profile.profile_markdown = INITIAL_MD.format(name="Self Update")
    profile.headline = "Systems engineer"
    profile.profile_approved = False
    await db.flush()
    return user, profile


async def _cleanup(db, user_id: uuid.UUID) -> None:
    await db.execute(delete(AgentMessage).where(AgentMessage.user_id == user_id))
    await db.execute(
        delete(IntroductionRequest).where(
            (IntroductionRequest.sender_id == user_id)
            | (IntroductionRequest.recipient_id == user_id)
        )
    )
    await db.execute(delete(Profile).where(Profile.user_id == user_id))
    await db.execute(delete(User).where(User.id == user_id))
    await db.commit()


@pytest.mark.asyncio
async def test_self_update_rewrites_preference_and_confirms():
    await db_engine.dispose()
    async with SessionLocal() as db:
        user, profile = await _provision(db, attested=True)
        user_id, before_version = user.id, profile.version
        engine = PersonalAgentEngine(db=db)
        result = await engine.process_chat_message(
            user, UTTERANCE, auto_approve_profile=True
        )
        await db.commit()
        try:
            section = _preferences_section(profile.profile_markdown)
            assert "life partner" in section.lower()
            assert "new friends" not in section.lower()
            assert user.dating_open is True
            assert profile.version > before_version
            structured = profile.structured_data or {}
            assert structured.get("looking_for") == ["a life partner"]
            content = result["assistant_message"]["content"]
            assert "life partner" in content.lower()
            assert "updated" in content.lower()
            assert "I found" not in content
            meta = result["assistant_message"]["metadata"] or {}
            assert meta.get("intent") == "chat_and_learn"
            assert not meta.get("proposed_intro_ids")
            assert "life partner" in str(result["profile_summary"]).lower()
        finally:
            async with SessionLocal() as db:
                await _cleanup(db, user_id)


@pytest.mark.asyncio
async def test_self_update_without_approval_stays_unshared():
    await db_engine.dispose()
    async with SessionLocal() as db:
        user, profile = await _provision(db, attested=True)
        user_id = user.id
        engine = PersonalAgentEngine(db=db)
        result = await engine.process_chat_message(
            user, UTTERANCE, auto_approve_profile=False
        )
        await db.commit()
        try:
            section = _preferences_section(profile.profile_markdown)
            assert "life partner" in section.lower()
            assert result["profile_approved"] is False
            assert "approve" in result["assistant_message"]["content"].lower()
        finally:
            async with SessionLocal() as db:
                await _cleanup(db, user_id)


@pytest.mark.asyncio
async def test_self_update_dating_open_requires_attestation():
    await db_engine.dispose()
    async with SessionLocal() as db:
        user, profile = await _provision(db, attested=False)
        user_id = user.id
        engine = PersonalAgentEngine(db=db)
        await engine.process_chat_message(user, UTTERANCE, auto_approve_profile=True)
        await db.commit()
        try:
            section = _preferences_section(profile.profile_markdown)
            assert "life partner" in section.lower()
            assert user.dating_open is False
        finally:
            async with SessionLocal() as db:
                await _cleanup(db, user_id)
