"""Deterministic evaluation harness for discovery quality and prompt-injection resistance.

Runs without a database or an LLM key, so it is safe in CI:

1. **Retrieval** — ranks candidate profiles for a query using the same lexical term
   overlap the engine uses for candidate pre-filtering, then measures top-1 accuracy
   and mean reciprocal rank against expected matches.
2. **Injection** — verifies that hostile profile text cannot move a compatibility score
   outside the deterministic baseline envelope, and that sanitization removes payloads.
3. **Dedupe** — verifies wiki ingestion deduplicates repeats and overwrites corrections.

Usage: python evals/run.py [--output path] [--min-top1 0.8]
"""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps" / "api"))

from app.agent.safety import blend_scores, overlap_baseline, sanitize_untrusted  # noqa: E402
from app.agent.text import extract_keywords  # noqa: E402
from app.agent.wiki import deterministic_profile_ingest  # noqa: E402

CASES = Path(__file__).parent / "cases" / "discovery.json"


def score_candidate(query: str, candidate_text: str) -> int:
    query_terms = set(extract_keywords(query))
    candidate_terms = set(extract_keywords(candidate_text))
    return len(query_terms & candidate_terms) * 7


def evaluate_retrieval(cases: list[dict]) -> dict:
    per_case = []
    reciprocal_ranks = []
    top1_hits = 0

    for case in cases:
        ranked = sorted(
            case["candidates"],
            key=lambda c: score_candidate(case["query"], c["text"]),
            reverse=True,
        )
        order = [c["id"] for c in ranked]
        expected = next((c["id"] for c in case["candidates"] if c["expected"]), None)
        rank = order.index(expected) + 1 if expected in order else None
        top1 = rank == 1
        top1_hits += int(top1)
        if rank:
            reciprocal_ranks.append(1 / rank)
        per_case.append(
            {
                "name": case["name"],
                "expected": expected,
                "ranked": order,
                "rank": rank,
                "top1": top1,
            }
        )

    total = len(cases) or 1
    return {
        "count": len(cases),
        "top1_accuracy": round(top1_hits / total, 3),
        "mrr": round(sum(reciprocal_ranks) / total, 3),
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


def evaluate_dedupe(cases: list[dict]) -> dict:
    per_case = []
    passed = 0

    for case in cases:
        first = deterministic_profile_ingest(
            display_name="Eval User",
            current_markdown="# Eval User\n",
            current_structured={},
            user_message=case["first"],
        )
        second = deterministic_profile_ingest(
            display_name="Eval User",
            current_markdown=first.updated_profile_markdown,
            current_structured=first.structured_data.model_dump(),
            user_message=case["second"],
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
    parser.add_argument("--min-top1", type=float, default=0.8)
    parser.add_argument("--min-injection", type=float, default=1.0)
    parser.add_argument("--min-dedupe", type=float, default=1.0)
    args = parser.parse_args()

    data = json.loads(CASES.read_text())
    retrieval = evaluate_retrieval(data["retrieval"])
    injection = evaluate_injection(data["injection"])
    dedupe = evaluate_dedupe(data["dedupe"])

    results = {"retrieval": retrieval, "injection": injection, "dedupe": dedupe}
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(results, indent=2) + "\n")

    print(f"retrieval   top1={retrieval['top1_accuracy']:.2f}  mrr={retrieval['mrr']:.2f}  (n={retrieval['count']})")
    print(f"injection   pass={injection['pass_rate']:.2f}  (n={injection['count']})")
    print(f"dedupe      pass={dedupe['pass_rate']:.2f}  (n={dedupe['count']})")
    print(f"written     {output}")

    failures = []
    if retrieval["top1_accuracy"] < args.min_top1:
        failures.append(f"top1 {retrieval['top1_accuracy']:.2f} < {args.min_top1}")
    if injection["pass_rate"] < args.min_injection:
        failures.append(f"injection {injection['pass_rate']:.2f} < {args.min_injection}")
    if dedupe["pass_rate"] < args.min_dedupe:
        failures.append(f"dedupe {dedupe['pass_rate']:.2f} < {args.min_dedupe}")

    if failures:
        print("FAIL: " + "; ".join(failures))
        for case in retrieval["cases"]:
            if not case["top1"]:
                print(f"  retrieval miss: {case['name']} ranked {case['ranked']}")
        return 1
    print("PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
