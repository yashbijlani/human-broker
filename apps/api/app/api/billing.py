"""Billing: checkout config for the SPA + Paddle webhook receiver.

The webhook is the source of truth for users.plan. Paddle sends
`Paddle-Signature: ts=<unix>;<hashes>` where the hash is hex HMAC-SHA256 of
`{ts}:{raw_body}` keyed by the endpoint secret (PADDLE_WEBHOOK_SECRET).
"""

import hashlib
import hmac
import ipaddress
import json
import time

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, user_rate_limit
from app.core.billing import PLAN_CAPS, plan_for_price, price_ids
from app.core.config import get_settings
from app.core.database import get_db
from app.core.errors import AppError
from sqlalchemy.exc import IntegrityError

from app.models.entities import IdempotencyKey, User

router = APIRouter(prefix="/billing", tags=["billing"])

_SYNC_EVENTS = {"subscription.created", "subscription.activated", "subscription.updated"}


def _client_token(settings) -> str:
    if settings.paddle_environment == "live" and settings.paddle_client_token_live:
        return settings.paddle_client_token_live
    return settings.paddle_client_token


def _webhook_secret(settings) -> str:
    if settings.paddle_environment == "live" and settings.paddle_webhook_secret_live:
        return settings.paddle_webhook_secret_live
    return settings.paddle_webhook_secret


_ip_allowlist_cache: tuple[float, tuple[ipaddress.IPv4Network, ...]] = (0.0, ())


async def _paddle_ip_networks() -> tuple[ipaddress.IPv4Network, ...]:
    global _ip_allowlist_cache
    cached_at, networks = _ip_allowlist_cache
    if networks and time.time() - cached_at < 3600:
        return networks
    import httpx

    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.get("https://api.paddle.com/ips")
        resp.raise_for_status()
        cidrs = (resp.json().get("data") or {}).get("ipv4_cidrs") or []
    networks = tuple(
        ipaddress.ip_network(cidr, strict=False)
        for cidr in cidrs
        if isinstance(cidr, str) and cidr
    )
    if networks:
        _ip_allowlist_cache = (time.time(), networks)
    return networks


async def _check_ip_allowlist(request: Request) -> None:
    """Optional source-IP gate (default off). HMAC remains authoritative."""
    from app.core.net import client_ip

    networks = await _paddle_ip_networks()
    # Fail closed only on a successfully fetched non-empty list; a fetch error
    # propagates as its own failure rather than silently allowing everything.
    try:
        ip = ipaddress.ip_address(client_ip(request))
    except ValueError:
        raise AppError(403, "ip_not_allowed", "Webhook source not allowed.") from None
    def _allowed() -> bool:
        try:
            return any(ip in net for net in networks)
        except TypeError:
            return False

    if not _allowed():
        raise AppError(403, "ip_not_allowed", "Webhook source not allowed.")


@router.get("/config")
async def billing_config(
    current_user: User = Depends(get_current_user),
    _: None = Depends(user_rate_limit("read")),
):
    settings = get_settings()
    return {
        "client_token": _client_token(settings),
        "environment": settings.paddle_environment,
        "prices": price_ids(),
        "plan_caps": {
            plan: {
                "tokens_per_month": caps.tokens_per_month,
                "searches_per_day": caps.searches_per_day,
                "intros_per_day": caps.intros_per_day,
            }
            for plan, caps in PLAN_CAPS.items()
        },
        "current_plan": getattr(current_user, "plan", None) or "free",
    }


def _verify_signature(secret: str, signature_header: str, raw_body: bytes) -> bool:
    ts = ""
    expected = ""
    for part in (signature_header or "").split(";"):
        key, _, value = part.partition("=")
        if key.strip() == "ts":
            ts = value.strip()
        elif key.strip() == "h1":
            expected = value.strip()
    if not ts or not expected:
        return False
    try:
        if abs(time.time() - int(ts)) > 300:
            return False
    except (TypeError, ValueError):
        return False
    digest = hmac.new(
        secret.encode("utf-8"), f"{ts}:".encode("utf-8") + raw_body, hashlib.sha256
    ).hexdigest()
    return hmac.compare_digest(digest, expected)


def _first_price_id(data: dict) -> str | None:
    for item in data.get("items") or []:
        price = item.get("price") or {}
        if price.get("price_id"):
            return price["price_id"]
        if item.get("price_id"):
            return item["price_id"]
    return None


@router.post("/webhooks/paddle")
async def paddle_webhook(request: Request, db: AsyncSession = Depends(get_db)):
    settings = get_settings()
    secret = _webhook_secret(settings)
    if not secret:
        raise AppError(503, "webhook_not_configured", "Billing webhooks are not configured.")
    if (
        getattr(settings, "paddle_webhook_ip_allowlist", False)
        and settings.paddle_environment == "live"
    ):
        await _check_ip_allowlist(request)
    raw_body = await request.body()
    if not _verify_signature(secret, request.headers.get("paddle-signature", ""), raw_body):
        raise AppError(401, "invalid_signature", "Invalid webhook signature.")
    try:
        event = json.loads(raw_body.decode("utf-8") or "{}")
    except (ValueError, UnicodeDecodeError):
        raise AppError(400, "invalid_payload", "Invalid webhook payload.") from None

    event_type = event.get("event_type", "")
    data = event.get("data") or {}
    if event_type not in _SYNC_EVENTS | {"subscription.canceled"}:
        return {"received": True}

    custom_data = data.get("custom_data") or {}
    user_id = custom_data.get("user_id")
    customer_id = data.get("customer_id")
    user: User | None = None
    if user_id:
        try:
            from uuid import UUID

            user = await db.get(User, UUID(str(user_id)))
        except (ValueError, TypeError):
            user = None
    if user is None and customer_id:
        user = await db.scalar(
            select(User).where(User.paddle_customer_id == customer_id)
        )
    if user is None:
        return {"received": True}

    # Event dedup: Paddle delivers at-least-once, and a replayed grant event must
    # not resurrect a plan after a later cancel already downgraded the user. Claim
    # the event_id in the idempotency table inside this same transaction; a second
    # delivery finds the row (or loses the unique-insert race) and is acked without
    # re-applying anything. Events without an id fall through unclaimed.
    event_id = str(event.get("event_id") or "")[:200]
    if event_id:
        existing = await db.scalar(
            select(IdempotencyKey.id).where(
                IdempotencyKey.user_id == user.id,
                IdempotencyKey.endpoint == "paddle.webhook",
                IdempotencyKey.key == event_id,
            )
        )
        if existing is not None:
            return {"received": True, "duplicate": True}
        db.add(
            IdempotencyKey(
                user_id=user.id,
                endpoint="paddle.webhook",
                key=event_id,
                status_code=200,
                response={"received": True},
            )
        )
        try:
            await db.flush()
        except IntegrityError:
            await db.rollback()
            return {"received": True, "duplicate": True}

    if customer_id:
        user.paddle_customer_id = customer_id
    if data.get("id"):
        user.paddle_subscription_id = data["id"]
    user.subscription_status = data.get("status") or event_type.split(".")[-1]

    if event_type == "subscription.canceled":
        user.plan = "free"
    elif data.get("status") in ("active", "trialing"):
        plan = plan_for_price(_first_price_id(data))
        if plan:
            user.plan = plan
    await db.commit()
    return {"received": True}
