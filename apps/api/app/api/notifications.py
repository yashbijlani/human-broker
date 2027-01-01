from fastapi import APIRouter, Depends, Query
from fastapi.responses import HTMLResponse
from sqlalchemy.ext.asyncio import AsyncSession

from pydantic import BaseModel, Field
from sqlalchemy import select

from app.api.deps import get_current_user, ip_rate_limit, user_rate_limit
from app.core.config import get_settings
from app.core.database import get_db
from app.core.errors import AppError
from app.models.entities import PushSubscription, User
from app.services.notifications import verify_unsubscribe_token

router = APIRouter(prefix="/notifications", tags=["notifications"])


class _PushKeysIn(BaseModel):
    p256dh: str = Field(min_length=1, max_length=512)
    auth: str = Field(min_length=1, max_length=512)


class _PushSubscriptionIn(BaseModel):
    endpoint: str = Field(min_length=1, max_length=4096)
    keys: _PushKeysIn


@router.get("/push/vapid-public-key")
async def vapid_public_key(_: None = Depends(user_rate_limit("read"))):
    return {"public_key": get_settings().vapid_public_key}


@router.get("/push-subscriptions")
async def list_push_subscriptions(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = Depends(user_rate_limit("read")),
):
    rows = (
        await db.scalars(
            select(PushSubscription).where(PushSubscription.user_id == current_user.id)
        )
    ).all()
    return {"subscriptions": [{"endpoint": row.endpoint} for row in rows]}


@router.post("/push-subscriptions")
async def create_push_subscription(
    payload: _PushSubscriptionIn,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = Depends(user_rate_limit("respond")),
):
    existing = await db.scalar(
        select(PushSubscription).where(PushSubscription.endpoint == payload.endpoint)
    )
    if existing is None:
        db.add(
            PushSubscription(
                user_id=current_user.id,
                endpoint=payload.endpoint,
                p256dh=payload.keys.p256dh,
                auth=payload.keys.auth,
            )
        )
    elif existing.user_id == current_user.id:
        existing.p256dh = payload.keys.p256dh
        existing.auth = payload.keys.auth
    else:
        raise AppError(409, "endpoint_in_use", "This push subscription belongs to another account.")
    await db.commit()
    return {"status": "subscribed"}


@router.delete("/push-subscriptions")
async def delete_push_subscription(
    endpoint: str = Query(min_length=1, max_length=4096),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = Depends(user_rate_limit("respond")),
):
    sub = await db.scalar(
        select(PushSubscription).where(
            PushSubscription.endpoint == endpoint,
            PushSubscription.user_id == current_user.id,
        )
    )
    if sub is not None:
        await db.delete(sub)
        await db.commit()
    return {"status": "unsubscribed"}

_PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>NameOne — notifications</title>
<style>
  body {{ font-family: ui-sans-serif, system-ui, sans-serif; background:#FAF9F6; color:#1c1917;
         display:flex; min-height:100vh; align-items:center; justify-content:center; margin:0; }}
  main {{ max-width:26rem; padding:2rem; text-align:center; }}
  h1 {{ font-size:1.15rem; margin:0 0 .5rem; }}
  p {{ font-size:.85rem; color:#57534e; line-height:1.6; }}
  button {{ margin-top:.75rem; font:inherit; font-size:.85rem; padding:.55rem 1rem; border-radius:8px;
            border:1px solid #1c1917; background:#1c1917; color:#FAF9F6; cursor:pointer; }}
</style></head>
<body><main><h1>{title}</h1><p>{message}</p>{action}</main></body></html>"""


async def _unsubscribe(token: str, db: AsyncSession, *, apply: bool) -> HTMLResponse:
    try:
        user_id = verify_unsubscribe_token(token)
    except ValueError:
        raise AppError(400, "invalid_token", "This unsubscribe link is invalid or has expired.")
    if apply:
        user = await db.get(User, user_id)
        if user:
            user.notifications_enabled = False
            await db.commit()
        return HTMLResponse(
            _PAGE.format(
                title="You're unsubscribed",
                message=(
                    "You will no longer receive email notifications about introduction requests. "
                    "Your agent and inbox keep working — you can re-enable email in Account settings."
                ),
                action="",
            )
        )
    # GET only renders a confirmation: mail scanners and link prefetchers follow
    # links automatically and must not change account state.
    return HTMLResponse(
        _PAGE.format(
            title="Unsubscribe from NameOne emails?",
            message="Confirm below to stop email notifications about introduction requests.",
            action=(
                '<form method="post" action="">'
                '<button type="submit">Unsubscribe</button>'
                "</form>"
            ),
        )
    )


@router.get("/unsubscribe", response_class=HTMLResponse)
async def unsubscribe_page(
    token: str = Query(...),
    db: AsyncSession = Depends(get_db),
    _: None = Depends(ip_rate_limit("read")),
):
    return await _unsubscribe(token, db, apply=False)


@router.post("/unsubscribe", response_class=HTMLResponse)
async def unsubscribe_one_click(
    token: str = Query(...),
    db: AsyncSession = Depends(get_db),
    _: None = Depends(ip_rate_limit("read")),
):
    """List-Unsubscribe-Post one-click target; the body is ignored."""
    return await _unsubscribe(token, db, apply=True)
