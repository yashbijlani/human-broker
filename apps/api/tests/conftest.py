"""Test defaults: deterministic mock provider, clean rate-limit state, no shared Redis.

Set TEST_USE_REDIS=1 to run the suite against the Redis limiter configured in `.env`
(the RedisLimiter integration test constructs its own client either way).

Real-provider smoke tests remain available:

    LLM_PROVIDER=opencode_go npm run test:api
"""

import os

import pytest

os.environ.setdefault("DEBUG", "true")
os.environ.setdefault("DEMO_MODE", "true")
os.environ.setdefault("LLM_PROVIDER", "mock")
os.environ.setdefault("LLM_FALLBACK_TO_MOCK", "true")
# Semantic recall defaults ON in prod now; keep the suite lexical-deterministic
# (embedding-specific tests construct their own settings explicitly).
os.environ.setdefault("AI_EMBEDDING_MODEL", "")
if not os.environ.get("TEST_USE_REDIS"):
    # Environment variables outrank .env, so this guarantees per-test isolation.
    os.environ["REDIS_URL"] = ""


@pytest.fixture(autouse=True)
def clean_rate_limits():
    """The suite runs fast enough to trip sliding windows; start each test clean."""
    from app.api.deps import limiter

    reset = getattr(limiter, "reset", None)
    if callable(reset):
        reset()
    yield
    if callable(reset):
        reset()
