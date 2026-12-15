"""Chat routing eval: run the question bank through the real chat endpoint.

Mock mode (default): forces the deterministic mock provider, runs the full bank
in-process via ASGITransport. known_hard items are reported but do not fail the run.
Live mode (`--live`): uses whatever provider the environment configures (real key in
.env), runs a stratified sample, measures latency per category.

Both modes raise the daily model-call budget for the process: this is a local
harness, and a 1000-question bank would otherwise trip the abuse cap mid-run.

Usage (from apps/api):
  PYTHONPATH=. ../../.venv/bin/python ../../evals/chat_eval.py [--sample 200] [--live] [--strict]
"""

import argparse
import asyncio
import json
import os
import random
import statistics
import sys
import time
import uuid
from collections import defaultdict
from pathlib import Path

LIVE = "--live" in sys.argv
os.environ.setdefault("DEBUG", "true")
os.environ.setdefault("DEMO_MODE", "true")
os.environ["REDIS_URL"] = ""
os.environ["LLM_DAILY_CALL_BUDGET"] = "1000000"
if not LIVE:
    os.environ.setdefault("LLM_PROVIDER", "mock")
    os.environ.setdefault("LLM_FALLBACK_TO_MOCK", "true")

BANK = Path(__file__).resolve().parent / "cases" / "chat_questions.jsonl"
USER_POOL = 50 if not LIVE else 10


async def main() -> int:
    from httpx import ASGITransport, AsyncClient

    from app.api.deps import provision_user_records
    from app.core.database import SessionLocal
    from app.core.security import create_token
    from app.main import app
    from app.models.entities import AgentMessage, PendingOutreach, User

    parser = argparse.ArgumentParser()
    parser.add_argument("--sample", type=int, default=0, help="stratified sample size (0 = full bank)")
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--strict", action="store_true", help="live mode: fail on any miss")
    parser.add_argument("--bank", default="chat_questions.jsonl", help="bank filename under evals/cases/")
    parser.add_argument("--show", type=int, default=6, help="failures shown per category")
    args, _ = parser.parse_known_args()
    args.live = LIVE

    bank_path = Path(__file__).resolve().parent / "cases" / args.bank
    items = [json.loads(line) for line in bank_path.read_text().splitlines() if line.strip()]
    if args.sample and args.sample < len(items):
        by_cat: dict[str, list[dict]] = defaultdict(list)
        for it in items:
            by_cat[it["category"]].append(it)
        rng = random.Random(7)
        for v in by_cat.values():
            rng.shuffle(v)
        picked, cats = [], list(by_cat)
        while len(picked) < args.sample:
            progressed = False
            for c in cats:
                if by_cat[c] and len(picked) < args.sample:
                    picked.append(by_cat[c].pop())
                    progressed = True
            if not progressed:
                break
        items = picked

    run_tag = uuid.uuid4().hex[:8]
    tokens: list[str] = []
    user_ids = []
    async with SessionLocal() as db:
        for i in range(USER_POOL):
            user = await provision_user_records(
                db, f"chat-eval-{run_tag}-{i}@test.local", f"Eval User {i}", password_hash="x"
            )
            await db.commit()
            user_ids.append(user.id)
            tokens.append(create_token(user.id, email=user.email))

    results: list[dict] = []
    transport = ASGITransport(app=app)
    semaphore = asyncio.Semaphore(10)

    async def run_item(idx: int, item: dict) -> dict:
        token = tokens[idx % len(tokens)]
        headers = {"Authorization": f"Bearer {token}"}
        turns = item.get("turns") or [item["question"]]
        async with semaphore:
            started = time.perf_counter()
            try:
                data = {}
                for turn in turns:
                    res = await client.post(
                        "/api/agent/chat",
                        json={"content": turn},
                        headers=headers,
                    )
                    if res.status_code == 429:
                        await asyncio.sleep(12)
                        res = await client.post(
                            "/api/agent/chat",
                            json={"content": turn},
                            headers=headers,
                        )
                    latency = (time.perf_counter() - started) * 1000
                    if res.status_code != 200:
                        return {**item, "ok": False, "why": f"HTTP {res.status_code}: {res.text[:160]}", "latency_ms": latency}
                    data = res.json()
                assistant = data.get("assistant_message") or {}
                meta = assistant.get("metadata") or {}
                content = assistant.get("content") or ""
                intent = meta.get("intent", "")
                why = ""
                expected = item["expected_intent"]
                if item["category"] == "meta_product":
                    intent_ok = intent in (expected, "capabilities")
                else:
                    intent_ok = intent == expected
                if not intent_ok:
                    why = f"intent={intent!r} != {expected!r}"
                elif item["category"] == "capabilities":
                    low = content.lower()
                    if content.startswith("Here is what I know"):
                        why = "capabilities answered with profile dump"
                    elif not any(k in low for k in ("find people", "learn", "profile", "introduc", "meet")):
                        why = "capabilities reply lacks feature keywords"
                elif item["category"] == "out_of_scope" and content.startswith("Here is what I know"):
                    why = "out_of_scope answered with profile dump"
                return {**item, "ok": not why, "why": why, "latency_ms": latency, "got": intent}
            except Exception as exc:  # noqa: BLE001 - eval must record, not die
                return {**item, "ok": False, "why": f"exception: {exc!r}", "latency_ms": (time.perf_counter() - started) * 1000}

    async with AsyncClient(transport=transport, base_url="http://test", timeout=120.0) as client:
        results = list(await asyncio.gather(*(run_item(i, it) for i, it in enumerate(items))))

    # Cleanup eval users (best effort; local DB only).
    try:
        async with SessionLocal() as db:
            for uid in user_ids:
                await db.execute(AgentMessage.__table__.delete().where(AgentMessage.user_id == uid))
                await db.execute(PendingOutreach.__table__.delete().where(PendingOutreach.user_id == uid))
                user_row = await db.get(User, uid)
                if user_row:
                    await db.delete(user_row)
            await db.commit()
    except Exception:
        pass

    by_cat_res: dict[str, list[dict]] = defaultdict(list)
    for r in results:
        by_cat_res[r["category"]].append(r)

    print(f"\n{'LIVE' if args.live else 'MOCK'} run: {len(results)} questions")
    failures = 0
    for cat in sorted(by_cat_res):
        rows = by_cat_res[cat]
        hard = [r for r in rows if r.get("known_hard")]
        main = [r for r in rows if not r.get("known_hard")]
        ok_main = sum(1 for r in main if r["ok"])
        ok_hard = sum(1 for r in hard if r["ok"])
        failures += len(main) - ok_main
        lats = sorted(r["latency_ms"] for r in rows)
        p95 = lats[min(len(lats) - 1, int(len(lats) * 0.95))] if lats else 0
        med = statistics.median(lats) if lats else 0
        line = f"  {cat:28s} {ok_main:4d}/{len(main):<4d}"
        if hard:
            line += f"  (known_hard {ok_hard}/{len(hard)})"
        line += f"  med {med:7.0f}ms p95 {p95:7.0f}ms"
        print(line)
        shown = 0
        for r in rows:
            if not r["ok"] and shown < args.show:
                shown += 1
                print(f"      ✗ [{'hard' if r.get('known_hard') else 'FAIL'}] {r['question']!r} — {r['why']}")

    hard_total = sum(1 for r in results if r.get("known_hard"))
    hard_ok = sum(1 for r in results if r.get("known_hard") and r["ok"])
    print(f"\nmain failures: {failures} | known_hard passed: {hard_ok}/{hard_total}")
    if args.live:
        return 1 if (args.strict and failures) else 0
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
