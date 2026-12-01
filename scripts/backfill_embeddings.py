"""Backfill semantic-recall embeddings for profiles that have none.

    cd apps/api && PYTHONPATH=. ../../.venv/bin/python ../../scripts/backfill_embeddings.py

Safe to re-run: profiles whose embedding content hash is unchanged are skipped.
"""

import argparse
import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps" / "api"))

from sqlalchemy import text  # noqa: E402

from app.agent.embeddings import backfill_missing_embeddings  # noqa: E402
from app.agent.engine import PersonalAgentEngine  # noqa: E402
from app.core.database import SessionLocal, engine  # noqa: E402


async def run(batch: int, max_total: int) -> int:
    written_total = 0
    async with SessionLocal() as db:
        agent = PersonalAgentEngine(db=db)
        gateway = agent._gateway(None, "embedding_backfill")
        while written_total < max_total:
            written = await backfill_missing_embeddings(
                db, gateway, min(batch, max_total - written_total)
            )
            await db.commit()
            if written == 0:
                break
            written_total += written
            print(f"embedded {written} profile(s) (total {written_total})")
        remaining = (
            await db.execute(
                text(
                    "SELECT count(*) FROM profiles p "
                    "LEFT JOIN profile_embeddings e ON e.user_id = p.user_id "
                    "WHERE e.user_id IS NULL"
                )
            )
        ).scalar()
    await engine.dispose()
    print(f"done: {written_total} written, {remaining} profile(s) still unembedded")
    return written_total


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--batch", type=int, default=32)
    parser.add_argument("--max-total", type=int, default=10_000)
    args = parser.parse_args()
    asyncio.run(run(args.batch, args.max_total))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
