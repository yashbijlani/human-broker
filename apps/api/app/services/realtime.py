"""In-process fan-out for the human-to-human message stream.

One SSE connection per signed-in user is enough: every thread that user can see arrives on
the same queue. This is correct for a single API process; running more than one replica needs
Redis pub/sub (the same `REDIS_URL` switch the rate limiter uses), otherwise a message posted
to replica A is invisible to a stream held on replica B.
"""

import asyncio
from collections import defaultdict
from typing import Any
from uuid import UUID

_queues: dict[UUID, set[asyncio.Queue]] = defaultdict(set)


MAX_STREAMS_PER_USER = 3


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


def publish(user_ids: list[UUID], payload: dict[str, Any]) -> None:
    """Best-effort: a full queue means the reader is gone, not that the write failed."""
    for user_id in set(user_ids):
        for queue in list(_queues.get(user_id, ())):
            try:
                queue.put_nowait(payload)
            except asyncio.QueueFull:
                pass
