"""Process-wide HTTP client for model provider calls.

A gateway is built per operation, so constructing a client per gateway opened (and leaked) a
TCP+TLS connection for every model call in a turn. One pool per (base URL, key) is enough:
the Authorization header is part of the cache key, and per-request headers (such as the
OpenCode session id) are supplied at call time.
"""

import httpx

from app.core.config import Settings

_clients: dict[tuple[str, str], httpx.AsyncClient] = {}


def shared_client(settings: Settings) -> httpx.AsyncClient:
    key = (settings.ai_base_url.rstrip("/"), settings.ai_api_key)
    client = _clients.get(key)
    if client is None or client.is_closed:
        client = httpx.AsyncClient(
            base_url=settings.ai_base_url.rstrip("/") + "/",
            headers={"Authorization": f"Bearer {settings.ai_api_key}"},
            timeout=httpx.Timeout(60.0, connect=15.0),
        )
        _clients[key] = client
    return client


async def close_shared_clients() -> None:
    for client in list(_clients.values()):
        try:
            await client.aclose()
        except Exception:  # noqa: BLE001 - shutdown must not raise
            pass
    _clients.clear()
