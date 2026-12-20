"""Billing: checkout config for the SPA + Paddle webhook receiver.

The webhook is the source of truth for users.plan. Paddle sends
`Paddle-Signature: ts=<unix>;<hashes>` where the hash is hex HMAC-SHA256 of
`{ts}:{raw_body}` keyed by the endpoint secret (PADDLE_WEBHOOK_SECRET).
"""

import hashlib
import hmac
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
from app.models.entities import User

router = APIRouter(prefix="/billing", tags=["billing"])

_SYNC_EVENTS = {"subscription.created", "subscription.activated", "subscription.updated"}


@router.get("/config")
async def billing_config(
    current_user: User = Depends(get_current_user),
    _: None = Depends(user_rate_limit("read")),
):
    settings = get_settings()
    return {
        "client_token": settings.paddle_client_token,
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
    secret = settings.paddle_webhook_secret
    if not secret:
        raise AppError(503, "webhook_not_configured", "Billing webhooks are not configured.")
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
