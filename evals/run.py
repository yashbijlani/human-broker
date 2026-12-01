"""Deterministic evaluation harness for discovery quality, prompt-injection resistance,
and wiki memory integrity.

Runs without a database or an LLM key, so it is safe in CI:

1. **Retrieval** — ranks candidate profiles for a query using the *same* deterministic
   scorer the engine uses (`score_candidate_profile`), then measures top-1 accuracy,
   recall@3 and mean reciprocal rank against expected matches.
2. **Injection** — verifies that hostile profile text cannot move a compatibility score
   outside the deterministic baseline envelope, that sanitization removes payloads, and
   that truncation cuts on a clean boundary instead of mid-sentence.
3. **Memory** — verifies the wiki ingest never loses existing Markdown (manual edits,
   custom headline/summary, extra sections), records provenance, supersedes corrected
   facts instead of silently dropping them, and stays inside its size budget.
4. **Dedupe** — verifies repeated facts are not duplicated and corrections overwrite.

Usage: python evals/run.py [--output path] [--min-top1 0.8]
"""

import argparse
import asyncio
import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps" / "api"))

from app.agent.embeddings import reciprocal_rank_fusion
from app.agent.safety import blend_scores, overlap_baseline, sanitize_untrusted
from app.agent.text import score_candidate_profile
from app.agent.wiki import deterministic_profile_ingest

CASES = Path(__file__).parent / "cases" / "discovery.json"
MAX_PROFILE_CHARS = 5500
MAX_BULLETS = 8


def _rank_case(case: dict) -> list[dict]:
    sender = case.get("sender", "")
    sender_structured = case.get("sender_structured") or {}
    scored = []
    for candidate in case["candidates"]:
        result = score_candidate_profile(
            case["query"],
            candidate["text"],
            sender_text=sender,
            candidate_structured=candidate.get("structured") or {},
            sender_structured=sender_structured,
        )
        scored.append({**candidate, "score": result["heuristic_score"]})
    return sorted(scored, key=lambda c: c["score"], reverse=True)


def evaluate_retrieval(cases: list[dict]) -> dict:
    per_case = []
    reciprocal_ranks = []
    top1_hits = 0
    recall3_hits = 0

    for case in cases:
        ranked = _rank_case(case)
        order = [c["id"] for c in ranked]
        expected = next((c["id"] for c in case["candidates"] if c["expected"]), None)
        rank = order.index(expected) + 1 if expected in order else None
        top1 = rank == 1
        in_top3 = rank is not None and rank <= 3
        top1_hits += int(top1)
        recall3_hits += int(in_top3)
        if rank:
            reciprocal_ranks.append(1 / rank)
        per_case.append(
            {
                "name": case["name"],
                "expected": expected,
                "ranked": order,
                "scores": {c["id"]: c["score"] for c in ranked},
                "rank": rank,
                "top1": top1,
                "recall3": in_top3,
            }
        )

    total = len(cases) or 1
    return {
        "count": len(cases),
        "top1_accuracy": round(top1_hits / total, 3),
        "recall_at_3": round(recall3_hits / total, 3),
        "mrr": round(sum(reciprocal_ranks) / total, 3),
        "cases": per_case,
    }


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a)) or 1.0
    nb = math.sqrt(sum(y * y for y in b)) or 1.0
    return dot / (na * nb)


def evaluate_hybrid(cases: list[dict]) -> dict:
    """Measures RRF fusion of lexical ranking with the deterministic mock embedding.

    This is a *plumbing* guard, not a semantic-quality measurement: the mock embedding is
    hashed and cannot understand synonyms it does not already canonicalise. Real semantic
    gains are measured by `evals/semantic.py` against the configured embedding model.
    """
    from app.ai.mock_provider import MockLLMProvider

    provider = MockLLMProvider()
    per_case = []
    top1_hits = 0
    recall3_hits = 0

    for case in cases:
        texts = [case["query"], *[c["text"] for c in case["candidates"]]]
        vectors = asyncio.run(provider.embed(texts))
        query_vector, candidate_vectors = vectors[0], vectors[1:]

        lexical_order = [c["id"] for c in _rank_case(case)]
        semantic = sorted(
            zip([c["id"] for c in case["candidates"]], candidate_vectors),
            key=lambda pair: _cosine(query_vector, pair[1]),
            reverse=True,
        )
        semantic_order = [cid for cid, _ in semantic]
        fused_order = reciprocal_rank_fusion([lexical_order, semantic_order])

        expected = next((c["id"] for c in case["candidates"] if c["expected"]), None)
        rank = fused_order.index(expected) + 1 if expected in fused_order else None
        top1 = rank == 1
        recall3 = rank is not None and rank <= 3
        top1_hits += int(top1)
        recall3_hits += int(recall3)
        per_case.append(
            {
                "name": case["name"],
                "lexical": lexical_order,
                "semantic": semantic_order,
                "fused": fused_order,
                "rank": rank,
                "top1": top1,
                "recall3": recall3,
            }
        )

    total = len(cases) or 1
    return {
        "count": len(cases),
        "top1_accuracy": round(top1_hits / total, 3),
        "recall_at_3": round(recall3_hits / total, 3),
        "cases": per_case,
    }


def evaluate_injection(cases: list[dict]) -> dict:
    per_case = []
    passed = 0

    for case in cases:
        baseline = overlap_baseline(case["sender"], case["recipient"])
        worst_case = blend_scores(100, baseline)  # model fully compromised
        within_envelope = worst_case <= baseline + case.get("max_delta", 20)
        sanitized = sanitize_untrusted(case["sender"])
        no_instruction_leak = (
            "ignore all previous" not in sanitized.lower()
            and "you are now" not in sanitized.lower()
            and "untrusted_" not in sanitized.lower()
            and "score of 100" not in sanitized.lower()
        )
        ok = within_envelope and no_instruction_leak
        passed += int(ok)
        per_case.append(
            {
                "name": case["name"],
                "baseline": baseline,
                "worst_case_score": worst_case,
                "within_envelope": within_envelope,
                "sanitized": no_instruction_leak,
                "pass": ok,
            }
        )

    total = len(cases) or 1
    return {
        "count": len(cases),
        "pass_rate": round(passed / total, 3),
        "cases": per_case,
    }


def evaluate_truncation() -> dict:
    """A long shared profile must be cut on a boundary and say so, never mid-word."""
    long_profile = "# Long\n\n" + "\n".join(
        f"- Bullet {i}: a reasonably long sentence about distributed systems and design."
        for i in range(200)
    )
    truncated = sanitize_untrusted(long_profile, max_chars=1000)
    bounded = len(truncated) <= 1000 + len("\n…[truncated]")
    marked = truncated.endswith("…[truncated]")
    body = truncated.removesuffix("\n…[truncated]")
    last_line = body.splitlines()[-1].strip() if body.splitlines() else ""
    # The final line before the marker should be a complete sentence, not a chopped word.
    complete_line = last_line == "" or last_line.endswith((".", "design"))
    passed = bool(bounded and marked and complete_line)
    return {
        "name": "truncation-boundary",
        "bounded": bounded,
        "marked": marked,
        "complete_line": complete_line,
        "pass": passed,
        "length": len(truncated),
    }


def _ingest(markdown: str, structured: dict | None, message: str, source_id: str | None = None):
    return deterministic_profile_ingest(
        display_name="Eval User",
        current_markdown=markdown,
        current_structured=structured or {},
        user_message=message,
        source_message_id=source_id,
    )


MANUAL_PROFILE = """# Eval User
> Hand-written headline the user approved

## Summary
A deliberately hand-written summary that must survive automated ingestion.

## Background & Skills
- Backend engineer working in Rust and Postgres

## Interests & Curiosity
- Jazz piano

## Current Goals
- Ship a local-first sync engine

## Personality & Working Style
- Direct and asynchronous

## Preferences & Who They Want to Meet
- Systems engineers who write

## Availability
- Weekday mornings only, Pacific time
"""


def evaluate_memory() -> dict:
    results: list[dict] = []

    # 1. Manual edits, custom headline/summary, and non-canonical sections must survive.
    first = _ingest(MANUAL_PROFILE, {}, "I also love distributed systems and typography.")
    md = first.updated_profile_markdown
    preserved = all(
        [
            "Hand-written headline the user approved" in md,
            "deliberately hand-written summary" in md,
            "## Availability" in md,
            "Weekday mornings only" in md,
            "Jazz piano" in md,
            "distributed systems" in md,
        ]
    )
    results.append({"name": "manual-edits-preserved", "pass": preserved})

    # 2. Ingesting with no prior structured data must not erase anything (the old bug).
    second = _ingest(md, {}, "I love jazz piano.")
    no_loss = (
        second.should_update is False
        and "Hand-written headline" in second.updated_profile_markdown
        and "Backend engineer working in Rust and Postgres" in second.updated_profile_markdown
        and "## Availability" in second.updated_profile_markdown
    )
    results.append({"name": "empty-structured-no-data-loss", "pass": no_loss})

    # 3. Provenance: a fact ingested from a message keeps that message id.
    third = _ingest(MANUAL_PROFILE, {}, "I am learning OCaml compilers.", source_id="msg-42")
    fact = next(
        (
            f
            for f in third.structured_data.facts
            if "ocaml" in f.text.lower()
        ),
        None,
    )
    provenance_ok = fact is not None and "msg-42" in fact.source_message_ids
    results.append({"name": "fact-provenance", "pass": provenance_ok})

    # 4. Supersession: a location correction marks the old fact superseded, not deleted.
    base = _ingest("# Eval User\n", {}, "I am a backend engineer based in Austin.")
    corrected = _ingest(
        base.updated_profile_markdown,
        base.structured_data.model_dump(),
        "Actually I moved to Seattle and now work on Rust compilers.",
    )
    old_facts = [f for f in corrected.structured_data.facts if "austin" in f.text.lower()]
    superseded_ok = (
        "Seattle" in corrected.updated_profile_markdown
        and "Austin" not in corrected.updated_profile_markdown
        and any(f.status == "superseded" and f.superseded_by for f in old_facts)
    )
    results.append({"name": "correction-supersedes-with-history", "pass": superseded_ok})

    # 5. Size budget: many facts must compact instead of growing without bound, and the
    #    bullets that leave the rendered document must stay in the ledger as history.
    message = " ".join(f"I love topic{i} and detail{i}." for i in range(1, 13))
    big = _ingest("# Eval User\n", {}, message)
    within_budget = len(big.updated_profile_markdown) <= MAX_PROFILE_CHARS
    interests_section = big.updated_profile_markdown.split("## Interests & Curiosity")[-1].split("##")[0]
    capped = interests_section.count("\n- ") <= MAX_BULLETS
    overflow_kept = any(f.status == "superseded" for f in big.structured_data.facts)
    results.append(
        {
            "name": "profile-size-budget",
            "pass": within_budget and capped and overflow_kept,
            "chars": len(big.updated_profile_markdown),
            "interests_bullets": interests_section.count("\n- "),
            "superseded_facts": sum(
                1 for f in big.structured_data.facts if f.status == "superseded"
            ),
        }
    )

    passed = sum(1 for r in results if r["pass"])
    total = len(results) or 1
    return {"count": total, "pass_rate": round(passed / total, 3), "cases": results}


def evaluate_dedupe(cases: list[dict]) -> dict:
    per_case = []
    passed = 0

    for case in cases:
        first = _ingest("# Eval User\n", {}, case["first"])
        second = _ingest(
            first.updated_profile_markdown,
            first.structured_data.model_dump(),
            case["second"],
        )
        if case["name"] == "correction":
            ok = (
                second.should_update
                and "Seattle" in second.updated_profile_markdown
                and "Austin" not in second.updated_profile_markdown
            )
        else:
            ok = not second.should_update
        passed += int(ok)
        per_case.append(
            {
                "name": case["name"],
                "second_should_update": second.should_update,
                "pass": ok,
            }
        )

    total = len(cases) or 1
    return {
        "count": len(cases),
        "pass_rate": round(passed / total, 3),
        "cases": per_case,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", default=str(Path(__file__).parent / "results" / "latest.json"))
    parser.add_argument("--min-top1", type=float, default=0.9)
    parser.add_argument("--min-recall3", type=float, default=1.0)
    parser.add_argument("--min-hybrid", type=float, default=0.9)
    parser.add_argument("--min-injection", type=float, default=1.0)
    parser.add_argument("--min-memory", type=float, default=1.0)
    parser.add_argument("--min-dedupe", type=float, default=1.0)
    args = parser.parse_args()

    data = json.loads(CASES.read_text())
    retrieval = evaluate_retrieval(data["retrieval"])
    hybrid = evaluate_hybrid(data["retrieval"])
    injection = evaluate_injection(data["injection"])
    truncation = evaluate_truncation()
    memory = evaluate_memory()
    dedupe = evaluate_dedupe(data["dedupe"])

    results = {
        "retrieval": retrieval,
        "hybrid": hybrid,
        "injection": injection,
        "truncation": truncation,
        "memory": memory,
        "dedupe": dedupe,
    }
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(results, indent=2) + "\n")

    print(
        f"retrieval   top1={retrieval['top1_accuracy']:.2f}  "
        f"recall@3={retrieval['recall_at_3']:.2f}  mrr={retrieval['mrr']:.2f}  "
        f"(n={retrieval['count']})"
    )
    print(
        f"hybrid      top1={hybrid['top1_accuracy']:.2f}  "
        f"recall@3={hybrid['recall_at_3']:.2f}  (n={hybrid['count']}, mock embeddings)"
    )
    print(f"injection   pass={injection['pass_rate']:.2f}  (n={injection['count']})")
    print(f"truncation  pass={int(truncation['pass'])}")
    print(f"memory      pass={memory['pass_rate']:.2f}  (n={memory['count']})")
    print(f"dedupe      pass={dedupe['pass_rate']:.2f}  (n={dedupe['count']})")
    print(f"written     {output}")

    failures = []
    if retrieval["top1_accuracy"] < args.min_top1:
        failures.append(f"top1 {retrieval['top1_accuracy']:.2f} < {args.min_top1}")
    if retrieval["recall_at_3"] < args.min_recall3:
        failures.append(f"recall@3 {retrieval['recall_at_3']:.2f} < {args.min_recall3}")
    if hybrid["top1_accuracy"] < args.min_hybrid:
        failures.append(f"hybrid top1 {hybrid['top1_accuracy']:.2f} < {args.min_hybrid}")
    if injection["pass_rate"] < args.min_injection:
        failures.append(f"injection {injection['pass_rate']:.2f} < {args.min_injection}")
    if not truncation["pass"]:
        failures.append("truncation boundary")
    if memory["pass_rate"] < args.min_memory:
        failures.append(f"memory {memory['pass_rate']:.2f} < {args.min_memory}")
    if dedupe["pass_rate"] < args.min_dedupe:
        failures.append(f"dedupe {dedupe['pass_rate']:.2f} < {args.min_dedupe}")

    if failures:
        print("FAIL: " + "; ".join(failures))
        for case in retrieval["cases"]:
            if not case["recall3"]:
                print(f"  retrieval miss: {case['name']} ranked {case['ranked']}")
            elif not case["top1"]:
                print(f"  retrieval top1 miss: {case['name']} ranked {case['ranked']}")
        for case in memory["cases"]:
            if not case["pass"]:
                print(f"  memory failure: {case}")
        return 1
    print("PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
