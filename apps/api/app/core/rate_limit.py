"""Sliding-window rate limiting behind a swappable interface.

`MemoryLimiter` is correct for a single API process. With more than one worker or
replica, configure `REDIS_URL` and `RedisLimiter` keeps a shared window across processes.
Both fall back safely: if Redis errors, the request is limited in-process instead of failing.
"""

from collections import defaultdict, deque
import logging
import time
from typing import Protocol

from app.core.errors import AppError

logger = logging.getLogger(__name__)


class Limiter(Protocol):
    async def check(self, key: str, *, max_requests: int, window_seconds: int) -> None: ...


class MemoryLimiter:
    """Per-process sliding window."""

    def __init__(self, max_keys: int = 20_000):
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._max_keys = max_keys

    async def check(self, key: str, *, max_requests: int, window_seconds: int) -> None:
        now = time.monotonic()
        hits = self._hits[key]
        cutoff = now - window_seconds
        while hits and hits[0] <= cutoff:
            hits.popleft()

        if len(hits) >= max_requests:
            retry_after = max(1, int(window_seconds - (now - hits[0])) + 1)
            raise AppError(
                429,
                "rate_limited",
                f"Too many requests. Please retry in {retry_after}s.",
            )

        hits.append(now)
        if len(self._hits) > self._max_keys:
            self._prune(cutoff)

    def _prune(self, cutoff: float) -> None:
        for key in [k for k, v in self._hits.items() if not v or v[-1] <= cutoff]:
            del self._hits[key]

    def reset(self) -> None:
        self._hits.clear()


class RedisLimiter:
    """Fixed-window counter shared across API processes."""

    def __init__(self, url: str):
        import redis.asyncio as redis

        self._redis = redis.from_url(url, decode_responses=True)
        self._fallback = MemoryLimiter()
        self.degraded = False

    async def check(self, key: str, *, max_requests: int, window_seconds: int) -> None:
        try:
            pipe = self._redis.pipeline()
            pipe.incr(key)
            pipe.expire(key, window_seconds, nx=True)
            count, _ = await pipe.execute()
        except Exception as exc:  # Redis down must not take the API down
            if not self.degraded:
                # Alert once per outage (error level so log-based alerting sees it);
                # limits fall back per-process until Redis returns.
                logger.error(
                    "redis_limiter_degraded", extra={"error": type(exc).__name__}
                )
                self.degraded = True
            await self._fallback.check(
                key, max_requests=max_requests, window_seconds=window_seconds
            )
            return
        if self.degraded:
            logger.info("redis_limiter_recovered")
            self.degraded = False

        if int(count) > max_requests:
            raise AppError(
                429,
                "rate_limited",
                f"Too many requests. Please retry in {window_seconds}s.",
            )


def build_limiter(redis_url: str) -> Limiter:
    if redis_url:
        return RedisLimiter(redis_url)
    return MemoryLimiter()
