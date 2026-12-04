"""Chat ordering and the short 'looking for' labels."""

import uuid
from datetime import datetime, timezone

import pytest

from app.agent.engine import PersonalAgentEngine
from app.agent.profile_view import looking_for_labels
from app.api.deps import provision_user_records
from app.core.database import SessionLocal, engine as db_engine
from app.models.entities import AgentMessage, User


def test_looking_for_labels_are_short_and_specific():
    summary = {
        "summary": "",
        "sections": [
            {
                "title": "Preferences & Who They Want to Meet",
                "items": [
                    "People who want to co-found a climate startup",
                    "Someone to date who likes quiet evenings",
                    "Friends for weekend hiking",
                ],
            }
        ],
    }
    assert looking_for_labels(summary) == ["dating", "friends", "work"]
    assert looking_for_labels(None) == []
    assert looking_for_labels({"summary": "just a summary", "sections": []}) == [
        "conversation"
    ]


@pytest.mark.asyncio
async def test_a_turn_reads_human_then_reply_even_when_timestamps_tie():
    await db_engine.dispose()
    async with SessionLocal() as db:
        user = await provision_user_records(
            db,
            f"ordering-{uuid.uuid4().hex[:8]}@test.local",
            "Ordering Person",
            password_hash="x",
        )
        await db.flush()
        # Provisioning may greet the account; this test is only about one turn.
        await db.execute(
            AgentMessage.__table__.delete().where(AgentMessage.user_id == user.id)
        )
        shared = datetime.now(timezone.utc)
        # Both rows share one timestamp, exactly as a real turn does.
        db.add_all(
            [
                AgentMessage(
                    user_id=user.id,
                    role="assistant",
                    content="the reply",
                    created_at=shared,
                ),
                AgentMessage(
                    user_id=user.id,
                    role="user",
                    content="the prompt",
                    created_at=shared,
                ),
            ]
        )
        await db.commit()

        rows = await PersonalAgentEngine(db=db).get_conversation_history(user.id, limit=10)
        assert [row.role for row in rows] == ["user", "assistant"]
        assert [row.content for row in rows] == ["the prompt", "the reply"]

        user_id = user.id
        await db.execute(AgentMessage.__table__.delete().where(AgentMessage.user_id == user_id))
        await db.delete(await db.get(User, user_id))
        await db.commit()
