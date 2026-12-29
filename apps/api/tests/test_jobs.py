"""Phase 1-3: Redis job queue fallback/queueing and realtime pub/sub routing."""

import asyncio
import json
import uuid

import pytest

from app.services import jobs, realtime


class _StubRedis:
    def __init__(self):
        self.pushed: list[tuple[str, str]] = []
        self.published: list[tuple[str, str]] = []
        self.items: list[str] = []

    async def rpush(self, key, value):
        self.pushed.append((key, value))
        self.items.append(value)
        return len(self.items)

    async def blpop(self, key, timeout=0):
        if not self.items:
            return None
        return key, self.items.pop(0)

    async def publish(self, channel, message):
        self.published.append((channel, message))
        return 1


@pytest.mark.asyncio
async def test_enqueue_pushes_fifo_json_when_redis_present(monkeypatch):
    stub = _StubRedis()
    monkeypatch.setattr(jobs, "get_redis", lambda: stub)
    await jobs.enqueue_job("notify", [{"to": "a@b.c"}])
    await jobs.enqueue_job("enrich", ["req-1"])
    assert [k for k, _ in stub.pushed] == ["hb:jobs", "hb:jobs:enrich"]
    first = json.loads(stub.pushed[0][1])
    assert first == {"kind": "notify", "payload": [{"to": "a@b.c"}]}
    # Worker side: BLPOP drains oldest first, run_job drops unknown kinds quietly.
    key, raw = await stub.blpop("hb:jobs", timeout=1)
    assert json.loads(raw)["kind"] == "notify"
    await jobs.run_job("nope", None)


@pytest.mark.asyncio
async def test_enqueue_falls_back_in_process_without_redis(monkeypatch):
    seen: list[tuple[str, object]] = []

    async def fake_run_job(kind, payload):
        seen.append((kind, payload))

    monkeypatch.setattr(jobs, "get_redis", lambda: None)
    monkeypatch.setattr(jobs, "run_job", fake_run_job)
    await jobs.enqueue_job("notify", [{"to": "x@y.z"}])
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    assert seen == [("notify", [{"to": "x@y.z"}])]


@pytest.mark.asyncio
async def test_realtime_publish_goes_to_redis_and_local_cap_still_holds(monkeypatch):
    stub = _StubRedis()
    monkeypatch.setattr(realtime, "_get_redis", lambda: stub)
    uid = uuid.uuid4()
    await realtime.publish([uid], {"type": "message.created"})
    assert stub.published[0][0] == f"realtime:{uid}"
    assert json.loads(stub.published[0][1]) == {"type": "message.created"}

    queues = [realtime.subscribe(uid) for _ in range(realtime.MAX_STREAMS_PER_USER)]
    with pytest.raises(RuntimeError):
        realtime.subscribe(uid)
    for queue in queues:
        realtime.unsubscribe(uid, queue)
    queue = realtime.subscribe(uid)
    realtime.unsubscribe(uid, queue)
