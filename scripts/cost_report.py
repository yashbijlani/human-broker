"""LLM cost/usage report from the ai_invocations table.

    cd apps/api && PYTHONPATH=. ../../.venv/bin/python ../../scripts/cost_report.py --days 7
"""

import argparse
import asyncio
from datetime import datetime, timedelta, timezone
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps" / "api"))

from sqlalchemy import case, func, select  # noqa: E402

from app.core.database import SessionLocal  # noqa: E402
from app.models.entities import AIInvocation  # noqa: E402


async def report(days: int) -> None:
    since = datetime.now(timezone.utc) - timedelta(days=days)
    day = func.date_trunc("day", AIInvocation.created_at)
    async with SessionLocal() as session:
        rows = (
            await session.execute(
                select(
                    day.label("day"),
                    AIInvocation.provider,
                    AIInvocation.model,
                    func.count().label("calls"),
                    func.coalesce(func.sum(AIInvocation.input_tokens), 0).label("input_tokens"),
                    func.coalesce(func.sum(AIInvocation.output_tokens), 0).label("output_tokens"),
                    func.coalesce(
                        func.sum(case((AIInvocation.success.is_(False), 1), else_=0)), 0
                    ).label("failures"),
                )
                .where(AIInvocation.created_at >= since)
                .group_by(day, AIInvocation.provider, AIInvocation.model)
                .order_by(day.desc())
            )
        ).all()

    if not rows:
        print(f"No AI invocations in the last {days} day(s).")
        return

    print(f"{'day':<12} {'provider':<16} {'model':<22} {'calls':>6} {'in':>10} {'out':>10} {'fail':>5}")
    print("-" * 88)
    total_calls = total_in = total_out = 0
    for row_day, provider, model, calls, tokens_in, tokens_out, failures in rows:
        total_calls += calls
        total_in += int(tokens_in or 0)
        total_out += int(tokens_out or 0)
        print(
            f"{row_day:%Y-%m-%d}   {provider:<16} {model:<22} {calls:>6} "
            f"{int(tokens_in or 0):>10} {int(tokens_out or 0):>10} {int(failures or 0):>5}"
        )
    print("-" * 88)
    print(f"total calls={total_calls} tokens_in={total_in} tokens_out={total_out}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--days", type=int, default=7)
    args = parser.parse_args()
    asyncio.run(report(args.days))
