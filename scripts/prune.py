"""Prune operational tables. Safe to run from cron.

    python scripts/prune.py --invocations-days 90 --messages-days 365

Conversation history is only pruned when --messages-days is passed; by default all
agent messages are retained because they are the raw source behind the wiki.
"""

import argparse
import asyncio
from datetime import datetime, timedelta, timezone
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps" / "api"))

from sqlalchemy import delete  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.core.database import SessionLocal  # noqa: E402
from app.models.entities import AgentMessage, AIInvocation, IdempotencyKey  # noqa: E402


async def run(invocations_days: int, messages_days: int | None) -> None:
    now = datetime.now(timezone.utc)
    async with SessionLocal() as session:
        cutoff = now - timedelta(days=invocations_days)
        result = await session.execute(
            delete(AIInvocation).where(AIInvocation.created_at < cutoff)
        )
        print(f"ai_invocations removed: {result.rowcount}")

        idem_cutoff = now - timedelta(hours=get_settings().idempotency_ttl_hours * 2)
        result = await session.execute(
            delete(IdempotencyKey).where(IdempotencyKey.created_at < idem_cutoff)
        )
        print(f"idempotency_keys removed: {result.rowcount}")

        if messages_days:
            msg_cutoff = now - timedelta(days=messages_days)
            result = await session.execute(
                delete(AgentMessage).where(AgentMessage.created_at < msg_cutoff)
            )
            print(f"agent_messages removed: {result.rowcount}")

        await session.commit()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--invocations-days", type=int, default=90)
    parser.add_argument("--messages-days", type=int, default=None)
    args = parser.parse_args()
    asyncio.run(run(args.invocations_days, args.messages_days))
