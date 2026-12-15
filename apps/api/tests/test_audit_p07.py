"""P0.7 audit remediation: job retry with backoff + DLQ on final failure."""

import json

import pytest

from app.services import jobs


class _StubRedis:
    def __init__(self):
        self.pushed: list[tuple[str, str]] = []

    async def rpush(self, key, value):
        self.pushed.append((key, value))
        return len(self.pushed)


@pytest.mark.asyncio
async def test_job_retries_then_succeeds(monkeypatch):
    attempts = {"n": 0}

    async def flaky(kind, payload):
        attempts["n"] += 1
        if attempts["n"] < 3:
            raise RuntimeError("transient")

    delays: list[float] = []

    async def no_sleep(seconds):
        delays.append(seconds)

    monkeypatch.setattr(jobs, "run_job", flaky)
    monkeypatch.setattr(jobs, "_retry_sleep", no_sleep)
    ok = await jobs.run_job_with_retry("enrich", ["req-1"])
    assert ok is True
    assert attempts["n"] == 3
    assert delays == [1.0, 2.0]


@pytest.mark.asyncio
async def test_job_lands_in_dlq_after_final_failure(monkeypatch):
    async def always_fail(kind, payload):
        raise RuntimeError("boom")

    async def no_sleep(seconds):
        pass

    stub = _StubRedis()
    monkeypatch.setattr(jobs, "run_job", always_fail)
    monkeypatch.setattr(jobs, "_retry_sleep", no_sleep)
    monkeypatch.setattr(jobs, "get_redis", lambda: stub)

    ok = await jobs.run_job_with_retry("notify", [{"to": "x@y.z"}])
    assert ok is False
    assert len(stub.pushed) == 1
    key, raw = stub.pushed[0]
    assert key == "hb:jobs:dlq"
    entry = json.loads(raw)
    assert entry["kind"] == "notify"
    assert entry["payload"] == [{"to": "x@y.z"}]
    assert entry["attempts"] == 3
    assert "boom" in entry["error"]


@pytest.mark.asyncio
async def test_unknown_kind_is_success_not_failure(monkeypatch):
    async def no_sleep(seconds):  # pragma: no cover - must never be called
        raise AssertionError("no retry expected for unknown kinds")

    monkeypatch.setattr(jobs, "_retry_sleep", no_sleep)
    assert await jobs.run_job_with_retry("nope", None) is True
