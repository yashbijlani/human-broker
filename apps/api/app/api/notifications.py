from fastapi import APIRouter, Depends, Query
from fastapi.responses import HTMLResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import ip_rate_limit
from app.core.database import get_db
from app.core.errors import AppError
from app.models.entities import User
from app.services.notifications import verify_unsubscribe_token

router = APIRouter(prefix="/notifications", tags=["notifications"])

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
