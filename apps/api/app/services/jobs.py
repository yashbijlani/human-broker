"""Redis-backed job queue for post-response work (enrichment, notifications).

Hand-rolled on redis-py lists: RPUSH on enqueue, BLPOP in the worker gives FIFO
with blocking wakeups and no extra dependency. Without `REDIS_URL` every job runs
in-process via `asyncio.create_task` — identical to the old BackgroundTasks
behaviour, so local dev and tests need no Redis. With Redis, jobs survive API
deploys/restarts and run on a separate worker process (`python -m app.worker`)
with its own DB sessions.

Handler imports are lazy to avoid a cycle: `app.agent.engine` enqueues via this
module, and the `enrich` handler needs `enrich_compatibility` from the engine.
"""

import asyncio
import json

import redis.asyncio as aioredis

from app.core.config import get_settings

QUEUE_KEY = "hb:jobs"

_redis_client: aioredis.Redis | None = None
_background_tasks: set[asyncio.Task] = set()


def get_redis() -> aioredis.Redis | None:
    """Shared async Redis client, or None when Redis is not configured."""
    global _redis_client
    if not get_settings().redis_url:
        return None
    if _redis_client is None:
        _redis_client = aioredis.from_url(get_settings().redis_url, decode_responses=True)
    return _redis_client


async def enqueue_job(kind: str, payload) -> None:
    """Queue a job when Redis is configured; otherwise run it in-process."""
    client = get_redis()
    if client is not None:
        try:
            await client.rpush(QUEUE_KEY, json.dumps({"kind": kind, "payload": payload}))
            return
        except Exception:  # noqa: BLE001 - Redis down must not lose the job outright
            pass
    task = asyncio.create_task(run_job(kind, payload))
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)


async def run_job(kind: str, payload) -> None:
    """Execute one job. Unknown kinds are dropped, never raised."""
    if kind == "enrich":
        from app.agent.engine import enrich_compatibility

        await enrich_compatibility([str(item) for item in payload or []])
    elif kind == "notify":
        from app.services.notifications import send_incoming_notifications

        await send_incoming_notifications(payload or [])
