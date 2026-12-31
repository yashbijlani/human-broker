"""Queue worker: `python -m app.worker` (Render worker service command).

Pops jobs from the Redis list fed by `app.services.jobs.enqueue_job` and runs them
(compatibility enrichment, notification emails) each in its own database session.
Requires REDIS_URL; without Redis the API falls back to in-process background tasks
and no worker is needed.
"""

import asyncio
import contextlib
import json
import os
import signal
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import structlog

from app.core.observability import configure_logging
from app.agent.embeddings import embeddings_available
from app.core.config import get_settings
from app.services.jobs import (
    PROCESSING_KEY,
    PROCESSING_KEY_ENRICH,
    QUEUE_KEY,
    QUEUE_KEY_ENRICH,
    enqueue_job,
    get_redis,
    run_job_with_retry,
)

logger = structlog.get_logger()


class _HealthHandler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:  # noqa: N802 - stdlib handler API
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"ok")

    def log_message(self, *_args: object) -> None:
        pass


def _start_health_server() -> None:
    """Bind $PORT when deployed as a web service so Render health checks pass.

    The worker's real job is the blpop loop; this only answers liveness probes.
    Background-worker deployments don't set PORT for this process and skip it.
    """
    port = os.environ.get("PORT")
    if not port:
        return
    server = ThreadingHTTPServer(("0.0.0.0", int(port)), _HealthHandler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    logger.info("worker_health_server", port=int(port))


async def main() -> None:
    configure_logging(json_logs=False)
    _start_health_server()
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

    async def _claim(queue: str, processing: str, timeout: float):
        try:
            raw = await redis.blmove(
                queue, processing, timeout=timeout, src="LEFT", dest="RIGHT"
            )
            return raw, processing
        except AttributeError:  # redis-py < 4.2: fall back to destructive pop
            item = await redis.blpop(queue, timeout=timeout)
            return (item[1] if item else None), None

    async def _sweep_loop() -> None:
        settings = get_settings()
        while not stop.is_set():
            if embeddings_available(settings):
                await enqueue_job("embedding_sweep", None)
            try:
                await asyncio.wait_for(
                    stop.wait(), timeout=settings.embedding_sweep_interval_s
                )
            except TimeoutError:
                pass

    async def _retention_loop() -> None:
        settings = get_settings()
        while not stop.is_set():
            await enqueue_job("retention_cleanup", None)
            try:
                await asyncio.wait_for(
                    stop.wait(), timeout=settings.retention_sweep_interval_s
                )
            except TimeoutError:
                pass

    async def _saved_search_loop() -> None:
        settings = get_settings()
        while not stop.is_set():
            await enqueue_job("saved_search_alerts", None)
            try:
                await asyncio.wait_for(
                    stop.wait(), timeout=settings.saved_search_alert_interval_s
                )
            except TimeoutError:
                pass

    # Requeue anything a previous incarnation claimed but never acked (crash,
    # OOM, or a deploy mid-job) before taking new work.
    for proc_key, q_key in (
        (PROCESSING_KEY, QUEUE_KEY),
        (PROCESSING_KEY_ENRICH, QUEUE_KEY_ENRICH),
    ):
        try:
            requeued = 0
            while True:
                leftover = await redis.lpop(proc_key)
                if leftover is None:
                    break
                await redis.rpush(q_key, leftover)
                requeued += 1
            if requeued:
                logger.info("worker_requeued", count=requeued)
        except Exception:  # noqa: BLE001 - recovery must not block startup
            logger.warning("worker_requeue_failed")

    logger.info("worker_started", queue=QUEUE_KEY)
    sweep_task = asyncio.create_task(_sweep_loop())
    retention_task = asyncio.create_task(_retention_loop())
    saved_search_task = asyncio.create_task(_saved_search_loop())
    try:
        while not stop.is_set():
            # Enrich (heavy LLM evals) first, notify/main second. Claim atomically
            # into the processing list; acked (LREM) only after the job finishes,
            # so a crash cannot silently drop it.
            raw, ack_key = await _claim(QUEUE_KEY_ENRICH, PROCESSING_KEY_ENRICH, timeout=2)
            if raw is None:
                raw, ack_key = await _claim(QUEUE_KEY, PROCESSING_KEY, timeout=5)
            if raw is None:
                continue
            try:
                try:
                    job = json.loads(raw)
                except (TypeError, ValueError):
                    logger.warning("worker_bad_job", raw=str(raw)[:200])
                    continue
                # Retry + DLQ live in run_job_with_retry; it never raises.
                await run_job_with_retry(job.get("kind", ""), job.get("payload"))
            finally:
                if ack_key is not None:
                    with contextlib.suppress(Exception):
                        await redis.lrem(ack_key, 1, raw)
    finally:
        sweep_task.cancel()
        retention_task.cancel()
        saved_search_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await sweep_task
        with contextlib.suppress(asyncio.CancelledError):
            await retention_task
        with contextlib.suppress(asyncio.CancelledError):
            await saved_search_task
        await redis.aclose()
        logger.info("worker_stopped")


if __name__ == "__main__":
    asyncio.run(main())
