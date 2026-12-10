"""Fan-out for the human-to-human message stream.

One SSE connection per signed-in user is enough: every thread that user can see arrives on
the same queue. With REDIS_URL set, `publish` goes to Redis pub/sub and every API process
runs a listener that delivers into its local queues — so a message posted to replica A
reaches a stream held on replica B. Without REDIS_URL the fan-out is purely in-process
(single replica, local dev, tests).
"""

import asyncio
import json
from collections import defaultdict
from typing import Any
from uuid import UUID

import structlog

from app.core.config import get_settings

logger = structlog.get_logger()

_queues: dict[UUID, set[asyncio.Queue]] = defaultdict(set)


MAX_STREAMS_PER_USER = 3

_redis = None
_listener_task: asyncio.Task | None = None
_listener_stop = asyncio.Event()


def _get_redis():
    global _redis
    if _redis is None:
        import redis.asyncio as aioredis

        url = get_settings().redis_url
        if not url:
            return None
        _redis = aioredis.from_url(url, decode_responses=True)
    return _redis


def subscribe(user_id: UUID) -> asyncio.Queue:
    queues = _queues[user_id]
    if len(queues) >= MAX_STREAMS_PER_USER:
        raise RuntimeError("too many streams")
    queue: asyncio.Queue = asyncio.Queue(maxsize=100)
    queues.add(queue)
    return queue


def unsubscribe(user_id: UUID, queue: asyncio.Queue) -> None:
    _queues[user_id].discard(queue)
    if not _queues[user_id]:
        _queues.pop(user_id, None)


def _deliver(user_ids: list[UUID], payload: dict[str, Any]) -> None:
    """Best-effort local delivery: a full queue means the reader is gone, not that the write failed."""
    for user_id in set(user_ids):
        for queue in list(_queues.get(user_id, ())):
            try:
                queue.put_nowait(payload)
            except asyncio.QueueFull:
                pass


async def publish(user_ids: list[UUID], payload: dict[str, Any]) -> None:
    redis = _get_redis()
    if redis is not None:
        try:
            encoded = json.dumps(payload, default=str)
            for user_id in set(user_ids):
                await redis.publish(f"realtime:{user_id}", encoded)
            return
        except Exception as exc:  # noqa: BLE001 - fall back to local delivery below
            logger.warning("realtime_publish_failed", error=type(exc).__name__)
    _deliver(user_ids, payload)


async def _listen(stop: asyncio.Event) -> None:
    redis = _get_redis()
    if redis is None:
        return
    while not stop.is_set():
        pubsub = None
        try:
            pubsub = redis.pubsub()
            await pubsub.psubscribe("realtime:*")
            async for message in pubsub.listen():
                if stop.is_set():
                    break
                if message.get("type") != "pmessage":
                    continue
                channel = str(message.get("channel") or "")
                raw_id = channel.removeprefix("realtime:")
                try:
                    user_id = UUID(raw_id)
                    payload = json.loads(message.get("data") or "{}")
                except (TypeError, ValueError):
                    continue
                _deliver([user_id], payload)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - reconnect until stopped
            if stop.is_set():
                break
            logger.warning("realtime_listener_failed", error=type(exc).__name__)
            await asyncio.sleep(1)
        finally:
            if pubsub is not None:
                try:
                    await pubsub.aclose()
                except Exception:  # noqa: BLE001
                    pass


async def start_redis_listener() -> None:
    """Start the cross-replica listener (no-op without REDIS_URL, idempotent)."""
    global _listener_task, _listener_stop
    if _get_redis() is None or _listener_task is not None:
        return
    _listener_stop = asyncio.Event()
    _listener_task = asyncio.create_task(_listen(_listener_stop))


async def stop_redis_listener() -> None:
    global _listener_task
    if _listener_task is None:
        return
    _listener_stop.set()
    _listener_task.cancel()
    try:
        await _listener_task
    except asyncio.CancelledError:
        pass
    _listener_task = None
