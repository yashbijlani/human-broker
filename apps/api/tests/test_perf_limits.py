"""Perf slice: background/interactive concurrency pools, enrich queue routing,
embedding sweep dispatch."""

import asyncio
import uuid
from unittest.mock import AsyncMock

import pytest

from app.ai.gateway import model_slot
from app.core.config import get_settings
from app.core.errors import AppError
from app.services import jobs


@pytest.mark.asyncio
async def test_background_pool_does_not_block_interactive(monkeypatch):
    # Contend at the per-user semaphore (fresh uids -> created now under the
    # patched limit-1, regardless of any global pool semaphore an earlier
    # test in this loop already created at the default limit).
    settings = get_settings()
    monkeypatch.setattr(settings, "llm_max_concurrency_per_user", 1)
    monkeypatch.setattr(settings, "llm_queue_timeout_s", 0.3)
    a, b, c, d = uuid.uuid4(), uuid.uuid4(), uuid.uuid4(), uuid.uuid4()

    # interactive slot held -> background slot still acquirable (other user)
    async with model_slot(a):
        async with asyncio.timeout(2):
            async with model_slot(b, background=True):
                pass
        # second interactive slot for the SAME user times out (per-user 1)
        with pytest.raises(AppError) as exc:
            async with model_slot(a):
                pass
        assert exc.value.code == "ai_busy"

    # background slot held -> interactive slot still acquirable (other user)
    async with model_slot(c, background=True):
        async with asyncio.timeout(2):
            async with model_slot(d):
                pass
        # second background slot for the same user times out (shared per-user)
        with pytest.raises(AppError) as exc:
            async with model_slot(c, background=True):
                pass
        assert exc.value.code == "ai_busy"


def test_queue_for_kind_routes_enrich_to_its_own_queue():
    assert jobs.queue_for_kind("enrich") == ("hb:jobs:enrich", "hb:jobs:enrich:processing")
    assert jobs.queue_for_kind("notify") == ("hb:jobs", "hb:jobs:processing")
    assert jobs.queue_for_kind("embedding_sweep") == ("hb:jobs", "hb:jobs:processing")


@pytest.mark.asyncio
async def test_embedding_sweep_dispatches_backfill(monkeypatch):
    calls: list[int] = []

    async def fake_backfill(db, gw, limit):
        calls.append(limit)
        return 3

    class FakeSession:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        commit = AsyncMock()

    class FakeGW:
        def __init__(self, db=None, context=None, **kw):
            pass

    monkeypatch.setattr("app.agent.embeddings.backfill_missing_embeddings", fake_backfill)
    monkeypatch.setattr("app.core.database.SessionLocal", lambda: FakeSession())
    monkeypatch.setattr("app.ai.gateway.AIGateway", FakeGW)

    await jobs.run_job("embedding_sweep", None)
    assert calls == [get_settings().embedding_sweep_batch]
