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
from app.services.jobs import PROCESSING_KEY, QUEUE_KEY, get_redis, run_job_with_retry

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

    # Requeue anything a previous incarnation claimed but never acked (crash,
    # OOM, or a deploy mid-job) before taking new work.
    try:
        requeued = 0
        while True:
            leftover = await redis.lpop(PROCESSING_KEY)
            if leftover is None:
                break
            await redis.rpush(QUEUE_KEY, leftover)
            requeued += 1
        if requeued:
            logger.info("worker_requeued", count=requeued)
    except Exception:  # noqa: BLE001 - recovery must not block startup
        logger.warning("worker_requeue_failed")

    logger.info("worker_started", queue=QUEUE_KEY)
    try:
        while not stop.is_set():
            # Claim atomically into the processing list; acked (LREM) only after
            # the job finishes, so a crash cannot silently drop it.
            try:
                raw = await redis.blmove(
                    QUEUE_KEY, PROCESSING_KEY, timeout=5, src="LEFT", dest="RIGHT"
                )
            except AttributeError:  # redis-py < 4.2: fall back to destructive pop
                item = await redis.blpop(QUEUE_KEY, timeout=5)
                raw = item[1] if item else None
                if raw is None:
                    continue
                try:
                    job = json.loads(raw)
                except (TypeError, ValueError):
                    logger.warning("worker_bad_job", raw=str(raw)[:200])
                    continue
                await run_job_with_retry(job.get("kind", ""), job.get("payload"))
                continue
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
                with contextlib.suppress(Exception):
                    await redis.lrem(PROCESSING_KEY, 1, raw)
    finally:
        await redis.aclose()
        logger.info("worker_stopped")


if __name__ == "__main__":
    asyncio.run(main())
