"""Weekly acceptance-rate report (Phase 6 feedback loop, read-only).

Aggregates introduction_requests outcomes by intent kind. Run against prod DB
(ro) or local. No writes, no LLM.

Usage (from repo root):
  /home/penguin/work/NameOne/.venv/bin/python evals/acceptance_report.py [--days 7]
"""

import argparse
import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps" / "api"))

from sqlalchemy import text

from app.core.database import SessionLocal


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=7)
    args = ap.parse_args()
    async with SessionLocal() as db:
        rows = (await db.execute(text("""
            SELECT
              COALESCE(NULLIF(breakdown->>'intent_kind',''), NULLIF(criteria->>'intent_kind',''), 'peer') AS kind,
              count(*) AS sent,
              count(*) FILTER (WHERE status = 'accepted') AS accepted,
              count(*) FILTER (WHERE status = 'declined') AS declined,
              count(*) FILTER (WHERE status = 'pending') AS pending,
              round(avg(compatibility_score)) AS avg_score,
              round(percentile_cont(0.5) WITHIN GROUP (ORDER BY extract(epoch FROM (responded_at - created_at))/3600.0)::numeric, 1) AS median_respond_h
            FROM introduction_requests r
            LEFT JOIN LATERAL (SELECT compatibility_breakdown AS breakdown, search_criteria AS criteria) x ON true
            WHERE r.created_at >= now() - (:days || ' days')::interval
            GROUP BY 1 ORDER BY sent DESC
        """), {"days": str(args.days)})).all()
        total_sent = sum(r.sent for r in rows)
        print(f"last {args.days} days: sent={total_sent}")
        print(f"{'kind':<14} {'sent':>6} {'acc':>5} {'dec':>5} {'pend':>6} {'acc%':>6} {'score':>6} {'med_h':>7}")
        for r in rows:
            decided = r.accepted + r.declined
            rate = round(100.0 * r.accepted / decided, 1) if decided else None
            print(f"{r.kind:<14} {r.sent:>6} {r.accepted:>5} {r.declined:>5} {r.pending:>6} "
                  f"{rate if rate is not None else '-':>6} {r.avg_score or '-':>6} {r.median_respond_h or '-':>7}")
        decline_reasons = (await db.execute(text("""
            SELECT COALESCE(decline_reason, 'unspecified') AS reason, count(*) AS n
            FROM introduction_requests
            WHERE status = 'declined'
              AND created_at >= now() - (:days || ' days')::interval
            GROUP BY 1 ORDER BY n DESC
        """), {"days": str(args.days)})).all()
        if decline_reasons:
            print("\ndecline reasons")
            for d in decline_reasons:
                print(f"  {d.reason:<18} {d.n}")

        outcome = (await db.execute(text("""
            WITH conv AS (
              SELECT r.id,
                     count(cm.id) FILTER (WHERE cm.sender_id = r.sender_id) AS sender_msgs,
                     count(cm.id) FILTER (WHERE cm.sender_id = r.recipient_id) AS recipient_msgs
              FROM introduction_requests r
              LEFT JOIN conversations c ON c.request_id = r.id
              LEFT JOIN conversation_messages cm ON cm.conversation_id = c.id
              WHERE r.status = 'accepted'
                AND r.created_at >= now() - (:days || ' days')::interval
              GROUP BY r.id
            )
            SELECT count(*) AS accepted,
                   count(*) FILTER (WHERE sender_msgs > 0 OR recipient_msgs > 0) AS with_message,
                   count(*) FILTER (WHERE sender_msgs > 0 AND recipient_msgs > 0) AS two_way,
                   round(avg(sender_msgs + recipient_msgs), 1) AS avg_messages,
                   count(*) FILTER (WHERE r.outcome_feedback = 'met') AS outcome_met,
                   count(*) FILTER (WHERE r.outcome_feedback = 'talking') AS outcome_talking,
                   count(*) FILTER (WHERE r.outcome_feedback = 'no_connection') AS outcome_no,
                   count(*) FILTER (WHERE r.outcome_feedback IS NULL) AS outcome_none
            FROM conv JOIN introduction_requests r ON r.id = conv.id
        """), {"days": str(args.days)})).one()
        print(
            "\nconversation outcomes: accepted={} with_message={} two_way={} "
            "avg_messages={} met={} talking={} no_connection={} unrated={}".format(
                outcome.accepted, outcome.with_message, outcome.two_way,
                outcome.avg_messages or 0, outcome.outcome_met,
                outcome.outcome_talking, outcome.outcome_no, outcome.outcome_none,
            )
        )

        funnels = (await db.execute(text("""
            SELECT intent_kind,
                   count(*) AS searches,
                   round(avg(result_count)) AS avg_results,
                   round(avg((funnel->>'lexical')::int)) AS avg_lexical,
                   round(avg((funnel->>'selected')::int)) AS avg_selected,
                   count(*) FILTER (WHERE COALESCE((funnel->>'multi_intent')::boolean, false)) AS multi
            FROM search_events
            WHERE created_at >= now() - (:days || ' days')::interval
            GROUP BY 1 ORDER BY searches DESC
        """), {"days": str(args.days)})).all()
        if funnels:
            print(f"\n{'kind':<14} {'searches':>9} {'avg_results':>12} {'avg_lexical':>12} {'avg_selected':>13} {'multi':>6}")
            for f in funnels:
                print(f"{f.intent_kind:<14} {f.searches:>9} {f.avg_results or 0:>12} {f.avg_lexical or 0:>12} {f.avg_selected or 0:>13} {f.multi:>6}")
        rerank = (await db.execute(text("""
            SELECT COALESCE(funnel->>'rerank', 'unknown') AS rerank,
                   count(*) AS searches,
                   round(avg(result_count)) AS avg_results,
                   round(avg((funnel->>'selected')::int)) AS avg_selected
            FROM search_events
            WHERE created_at >= now() - (:days || ' days')::interval
            GROUP BY 1 ORDER BY searches DESC
        """), {"days": str(args.days)})).all()
        if rerank:
            print(f"\n{'rerank':<10} {'searches':>9} {'avg_results':>12} {'avg_selected':>13}")
            for r in rerank:
                print(f"{str(r.rerank):<10} {r.searches:>9} {r.avg_results or 0:>12} {r.avg_selected or 0:>13}")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
