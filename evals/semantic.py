"""Opt-in semantic-recall measurement against the *configured* embedding model.

CI runs the deterministic harness (`evals/run.py`) with mock embeddings, which can only test
plumbing. This script measures the real thing: cases where the query and the correct profile
share no lexical tokens, so lexical/deterministic retrieval cannot find it.

    cd apps/api && PYTHONPATH=. ../../.venv/bin/python ../../evals/semantic.py

Requires AI_API_KEY (or LLM_API_KEY) and AI_EMBEDDING_MODEL. Prints lexical vs semantic vs
hybrid top-1 so you can see whether the embedding model actually earns its cost.
"""

import asyncio
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps" / "api"))

from app.agent.embeddings import reciprocal_rank_fusion  # noqa: E402
from app.agent.text import score_candidate_profile  # noqa: E402
from app.core.config import get_settings  # noqa: E402

CASES = [
    {
        "name": "offline-replication",
        "query": "offline replication between devices",
        "expected": "maya",
        "candidates": [
            {
                "id": "maya",
                "text": "Systems engineer. Rust, distributed systems, local-first sync engines and conflict-free replication.",
            },
            {"id": "julian", "text": "Product designer. Editorial typography and calm interfaces."},
            {"id": "marcus", "text": "Seed investor. Developer tools and go-to-market."},
        ],
    },
    {
        "name": "uncluttered-interfaces",
        "query": "making interfaces feel uncluttered",
        "expected": "julian",
        "candidates": [
            {"id": "julian", "text": "Minimalist product design, typography and calm, restrained UI craft."},
            {"id": "maya", "text": "Systems engineer working in Rust on sync engines."},
            {"id": "elena", "text": "ML researcher. Quantization and local inference."},
        ],
    },
    {
        "name": "shrinking-weights",
        "query": "shrinking model weights to run on phones",
        "expected": "elena",
        "candidates": [
            {"id": "elena", "text": "Quantization, on-device inference and structured reasoning benchmarks."},
            {"id": "maya", "text": "Systems engineer. Distributed systems and Rust."},
            {"id": "julian", "text": "Product designer. Typography and design systems."},
        ],
    },
    {
        "name": "computational-disease",
        "query": "curing disease with computational models",
        "expected": "priya",
        "candidates": [
            {"id": "priya", "text": "Computational biology, protein folding, genomics and therapeutics."},
            {"id": "marcus", "text": "Seed investor backing developer tools."},
            {"id": "julian", "text": "Product designer focused on calm interfaces."},
        ],
    },
    {
        "name": "first-customers",
        "query": "getting a startup its first customers",
        "expected": "marcus",
        "candidates": [
            {"id": "marcus", "text": "Seed-stage investor. Go-to-market for open-source and developer-first products."},
            {"id": "elena", "text": "ML researcher. Local inference and quantization."},
            {"id": "julian", "text": "Product designer. Editorial typography."},
        ],
    },
]


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a)) or 1.0
    nb = math.sqrt(sum(y * y for y in b)) or 1.0
    return dot / (na * nb)


def _rank(scored: list[tuple[str, float]]) -> list[str]:
    return [cid for cid, _ in sorted(scored, key=lambda pair: pair[1], reverse=True)]


def _build_provider(settings):
    if settings.ai_provider == "mock":
        return None
    if not settings.ai_embedding_model:
        return None
    if settings.ai_provider == "opencode_go":
        from app.ai.opencode_go import OpenCodeGoProvider

        return OpenCodeGoProvider(settings, session_id="semantic-eval")
    if settings.ai_provider == "openai_compatible":
        from app.ai.openai_compatible import OpenAICompatibleProvider

        return OpenAICompatibleProvider(settings)
    return None


async def main() -> int:
    settings = get_settings()
    provider = _build_provider(settings)
    if provider is None:
        print(
            "SKIP: configure a real provider and AI_EMBEDDING_MODEL to measure semantic recall "
            f"(provider={settings.ai_provider!r}, model={settings.ai_embedding_model!r})."
        )
        return 0

    lexical_hits = 0
    semantic_hits = 0
    hybrid_hits = 0
    rows = []

    for case in CASES:
        texts = [case["query"], *[c["text"] for c in case["candidates"]]]
        vectors = await provider.embed(texts)
        query_vector, candidate_vectors = vectors[0], vectors[1:]

        lexical = _rank(
            [
                (c["id"], score_candidate_profile(case["query"], c["text"])["heuristic_score"])
                for c in case["candidates"]
            ]
        )
        semantic = _rank(
            [
                (c["id"], _cosine(query_vector, vector))
                for c, vector in zip(case["candidates"], candidate_vectors)
            ]
        )
        hybrid = reciprocal_rank_fusion([lexical, semantic])

        expected = case["expected"]
        lexical_hits += int(lexical[0] == expected)
        semantic_hits += int(semantic[0] == expected)
        hybrid_hits += int(hybrid[0] == expected)
        rows.append((case["name"], lexical, semantic, hybrid, expected))

    total = len(CASES)
    for name, lexical, semantic, hybrid, expected in rows:
        print(f"{name:24s} expected={expected:8s} lexical={lexical[0]:8s} semantic={semantic[0]:8s} hybrid={hybrid[0]}")
    print(
        f"\ntop-1  lexical={lexical_hits}/{total}  semantic={semantic_hits}/{total}  "
        f"hybrid={hybrid_hits}/{total}  (model={settings.ai_embedding_model})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
