"""Redis-backed job queue for post-response work (enrichment, notifications).

Hand-rolled on redis-py lists: RPUSH on enqueue, BLMOVE in the worker gives FIFO
with blocking wakeups and no extra dependency. In-flight items sit in a processing
list until acked, so a crash mid-job does not lose them. Without `REDIS_URL` every job runs
in-process via `asyncio.create_task` — identical to the old BackgroundTasks
behaviour, so local dev and tests need no Redis. With Redis, jobs survive API
deploys/restarts and run on a separate worker process (`python -m app.worker`)
with its own DB sessions.

Handler imports are lazy to avoid a cycle: `app.agent.engine` enqueues via this
module, and the `enrich` handler needs `enrich_compatibility` from the engine.
"""

import asyncio
import json
import logging

import redis.asyncio as aioredis

from app.core.config import get_settings

logger = logging.getLogger(__name__)

QUEUE_KEY = "hb:jobs"
PROCESSING_KEY = "hb:jobs:processing"
DLQ_KEY = "hb:jobs:dlq"
QUEUE_KEY_ENRICH = "hb:jobs:enrich"
PROCESSING_KEY_ENRICH = "hb:jobs:enrich:processing"


def queue_for_kind(kind: str) -> tuple[str, str]:
    """Heavy enrichment work gets its own queue so notify traffic never waits behind it."""
    if kind == "enrich":
        return QUEUE_KEY_ENRICH, PROCESSING_KEY_ENRICH
    return QUEUE_KEY, PROCESSING_KEY

JOB_MAX_ATTEMPTS = 3
JOB_BASE_BACKOFF_S = 1.0

# Indirection so tests can record delays instead of sleeping.
_retry_sleep = asyncio.sleep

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
            await client.rpush(queue_for_kind(kind)[0], json.dumps({"kind": kind, "payload": payload}, default=str))
            return
        except Exception:  # noqa: BLE001 - Redis down must not lose the job outright
            pass
    task = asyncio.create_task(run_job_with_retry(kind, payload))
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)


async def run_job_with_retry(kind: str, payload) -> bool:
    """Run a job with up to JOB_MAX_ATTEMPTS tries and exponential backoff.

    After the final failure the job is pushed to the DLQ list and logged;
    returns False instead of raising so one bad job never kills the worker
    loop or an in-process background task.
    """
    last_error: Exception | None = None
    for attempt in range(1, JOB_MAX_ATTEMPTS + 1):
        try:
            await run_job(kind, payload)
            return True
        except Exception as exc:  # noqa: BLE001 - retry policy is the handler
            last_error = exc
            if attempt < JOB_MAX_ATTEMPTS:
                await _retry_sleep(JOB_BASE_BACKOFF_S * (2 ** (attempt - 1)))
    logger.error(
        "job_dlq kind=%s attempts=%s error=%s",
        kind,
        JOB_MAX_ATTEMPTS,
        type(last_error).__name__ if last_error else "unknown",
    )
    client = get_redis()
    if client is not None:
        try:
            await client.rpush(
                DLQ_KEY,
                json.dumps(
                    {
                        "kind": kind,
                        "payload": payload,
                        "attempts": JOB_MAX_ATTEMPTS,
                        "error": f"{type(last_error).__name__}: {last_error}"
                        if last_error
                        else "unknown",
                    }
                ),
            )
        except Exception:  # noqa: BLE001 - DLQ itself is best-effort
            pass
    return False


async def run_job(kind: str, payload) -> None:
    """Execute one job. Unknown kinds are dropped, never raised."""
    if kind == "enrich":
        from app.agent.engine import enrich_compatibility

        await enrich_compatibility([str(item) for item in payload or []])
    elif kind == "notify":
        from app.services.notifications import send_incoming_notifications

        await send_incoming_notifications(payload or [])
    elif kind == "saved_search_alerts":
        from app.services.saved_search_alerts import run_saved_search_alerts

        await run_saved_search_alerts()
    elif kind == "retention_cleanup":
        from app.services.retention import run_retention_cleanup

        await run_retention_cleanup()
    elif kind == "embedding_sweep":
        from app.agent.embeddings import backfill_missing_embeddings
        from app.ai.gateway import AIGateway, AIOperationContext
        from app.core.config import get_settings as _gs
        from app.core.database import SessionLocal

        async with SessionLocal() as db:
            gw = AIGateway(
                db=db,
                context=AIOperationContext(
                    user_id=None, request_id=None, operation="embedding_backfill"
                ),
            )
            await backfill_missing_embeddings(db, gw, _gs().embedding_sweep_batch)
            await db.commit()
