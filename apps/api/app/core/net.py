"""Client address resolution and small network helpers.

Rate limits are keyed by client address, so this has to be the *real* address. Render (and
every other edge proxy) appends the peer to `X-Forwarded-For`; uvicorn's `--proxy-headers`
can only be told to trust a fixed set of proxy addresses, and its wildcard mode takes the
left-most (client-controlled) entry. The right-most entry is the one the last proxy wrote,
so that is the value used here.
"""

import ipaddress

from fastapi import Request

from app.core.config import get_settings


def _normalize(value: str) -> str | None:
    candidate = value.strip().strip('"')
    if not candidate:
        return None
    # IPv6 with a port, e.g. "[2001:db8::1]:4711".
    if candidate.startswith("["):
        candidate = candidate[1:].split("]", 1)[0]
    elif candidate.count(":") == 1:  # IPv4:port
        host, _, port = candidate.partition(":")
        if port.isdigit():
            candidate = host
    try:
        return str(ipaddress.ip_address(candidate))
    except ValueError:
        return None


def client_ip(request: Request) -> str:
    """Best-effort real client address, bounded to a valid IP literal."""
    peer = request.client.host if request.client else "unknown"
    if get_settings().trust_proxy_headers:
        forwarded = request.headers.get("x-forwarded-for", "")
        if forwarded:
            resolved = _normalize(forwarded.split(",")[-1])
            if resolved:
                return resolved
    return _normalize(peer) or "unknown"
