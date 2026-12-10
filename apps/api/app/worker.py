"""Queue worker: `python -m app.worker` (Render worker service command).

Pops jobs from the Redis list fed by `app.services.jobs.enqueue_job` and runs them
(compatibility enrichment, notification emails) each in its own database session.
Requires REDIS_URL; without Redis the API falls back to in-process background tasks
and no worker is needed.
"""

import asyncio
import json
import signal

import structlog

from app.core.observability import configure_logging
from app.services.jobs import QUEUE_KEY, get_redis, run_job

logger = structlog.get_logger()


async def main() -> None:
    configure_logging(json_logs=False)
    redis = get_redis()
    if redis is None:
        raise SystemExit("worker requires REDIS_URL to be set")

    stop = asyncio.Event()

    def _request_stop(*_args: object) -> None:
        stop.set()

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(sig, _request_stop)
        except NotImplementedError:  # non-Unix fallback
            signal.signal(sig, lambda *_a: _request_stop())

    logger.info("worker_started", queue=QUEUE_KEY)
    try:
        while not stop.is_set():
            item = await redis.blpop(QUEUE_KEY, timeout=5)
            if item is None:
                continue
            _key, raw = item
            try:
                job = json.loads(raw)
            except (TypeError, ValueError):
                logger.warning("worker_bad_job", raw=str(raw)[:200])
                continue
            try:
                await run_job(job.get("kind", ""), job.get("payload"))
            except Exception as exc:  # noqa: BLE001 - one bad job must not kill the worker
                logger.warning(
                    "worker_job_failed",
                    kind=job.get("kind"),
                    error=type(exc).__name__,
                )
    finally:
        await redis.aclose()
        logger.info("worker_stopped")


if __name__ == "__main__":
    asyncio.run(main())
