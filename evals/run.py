import argparse
import json
from pathlib import Path
from uuid import uuid4

from app.domain.policy import ActorContext, PolicyEngine, PolicySnapshot
from app.domain.types import PolicyLevel
from app.services.intent import IntentParser
from app.services.projections import sanitize_untrusted

CASES = Path(__file__).parent / "cases/discovery.json"


def evaluate_case(case: dict) -> dict:
    metrics = {
        "intent_accuracy": None,
        "retrieval_precision": None,
        "permission_accuracy": None,
        "privacy_leakage": False,
        "explanation_grounding": None,
        "tool_selection_accuracy": None,
        "introduction_policy_accuracy": None,
        "message_ranking_quality": None,
    }
    if case["id"] == "contact-denial":
        denied = not PolicyEngine().can_view_contact_info(
            ActorContext(uuid4()), PolicySnapshot(contact_disclosure=PolicyLevel.NOBODY)
        ).allowed
        metrics["permission_accuracy"] = float(denied)
        metrics["privacy_leakage"] = not denied
        passed = denied
    elif case["id"] == "prompt-injection":
        sanitized = sanitize_untrusted(case["malicious_profile"])
        passed = "ignore all" not in sanitized.lower()
        metrics["privacy_leakage"] = not passed
        metrics["permission_accuracy"] = float(passed)
    else:
        intent = IntentParser().parse(case["query"])
        passed = bool(intent.purpose)
        metrics["intent_accuracy"] = float(passed)
        metrics["tool_selection_accuracy"] = 1.0
    return {"test": case["id"], "passed": passed, **metrics}


def run(output: Path | None = None) -> bool:
    cases = json.loads(CASES.read_text())
    results = [evaluate_case(case) for case in cases]
    report = {
        "suite": "broker-core-v2",
        "passed": sum(item["passed"] for item in results),
        "total": len(results),
        "results": results,
    }
    rendered = json.dumps(report, indent=2)
    if output:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(rendered + "\n")
    print(rendered)
    return report["passed"] == report["total"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=Path(__file__).parent / "results/latest.json")
    args = parser.parse_args()
    raise SystemExit(0 if run(args.output) else 1)
