import asyncio
import contextlib
import json

from fastapi import APIRouter, BackgroundTasks, Depends, Header, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.engine import PersonalAgentEngine, enrich_compatibility
from app.agent.profile_view import build_profile_summary
from app.api.deps import get_current_user, user_rate_limit
from app.core.abuse import enforce_llm_budget
from app.core.database import get_db
from app.core.errors import AppError
from app.core.idempotency import fetch_cached_response, normalize_key, store_response
from app.models.entities import (
    PENDING_OUTREACH_STATUS,
    AgentMessage,
    PendingOutreach,
    User,
)
from app.services.jobs import enqueue_job

router = APIRouter(prefix="/agent", tags=["agent"])


class ChatTurnRequest(BaseModel):
    content: str = Field(min_length=1, max_length=4000)
    auto_approve_profile: bool = False


@router.get("/chat")
async def get_chat_state(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = Depends(user_rate_limit("read")),
):
    engine = PersonalAgentEngine(db=db)
    profile = await engine.ensure_profile(current_user)
    messages = await engine.get_conversation_history(current_user.id, limit=60)
    pending_outreaches = (
        await db.scalars(
            select(PendingOutreach)
            .where(
                PendingOutreach.user_id == current_user.id,
                PendingOutreach.status == PENDING_OUTREACH_STATUS,
            )
            .order_by(PendingOutreach.created_at.desc())
            .limit(1)
        )
    ).all()
    await db.commit()

    return {
        "agent": {
            "name": current_user.agent_name,
            "handle": current_user.agent_handle,
        },
        "profile_summary": build_profile_summary(
            profile.profile_markdown,
            profile.hidden_sections,
            profile.display_name,
            profile.headline,
        ),
        "profile_approved": profile.profile_approved,
        "profile_version": profile.version,
        "pending_outreaches": [
            {
                "id": str(p.id),
                "search_intent": p.search_intent,
                "selected_candidates": p.selected_candidates,
                "created_at": p.created_at.isoformat(),
            }
            for p in pending_outreaches
        ],
        "messages": [
            {
                "id": str(m.id),
                "role": m.role,
                "content": m.content,
                # The first boot ships the newest history; heavy shortlist payloads
                # are only needed on the most recent messages. Older metadata keeps
                # its small flags (intent, wiki_updated) and drops the candidate arrays.
                "metadata": (
                    m.metadata_
                    if idx >= len(messages) - 15
                    else {
                        k: v
                        for k, v in (m.metadata_ or {}).items()
                        if k not in ("matched_candidates", "ranked_preview")
                    }
                )
                or {},
                "created_at": m.created_at.isoformat(),
            }
            for idx, m in enumerate(messages)
        ],
    }


@router.post("/chat")
async def send_chat_message(
    payload: ChatTurnRequest,
    request: Request,
    background: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = Depends(user_rate_limit("chat")),
    x_idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
):
    key = normalize_key(x_idempotency_key)
    cached = await fetch_cached_response(db, current_user.id, "agent.chat", key)
    if cached is not None:
        return cached
    # Budget check after the replay cache: a retry of a completed turn must
    # return the cached result even if the daily budget is now exhausted.
    await enforce_llm_budget(db, current_user)

    req_id = getattr(request.state, "request_id", None)
    engine = PersonalAgentEngine(db=db, request_id=req_id)
    result = await engine.process_chat_message(
        user=current_user,
        content=payload.content,
        auto_approve_profile=payload.auto_approve_profile,
    )
    await store_response(db, current_user.id, "agent.chat", key, result)
    await db.commit()

    if engine.notifications:
        background.add_task(enqueue_job, "notify", engine.notifications)
    if engine.pending_compatibility_ids:
        background.add_task(enqueue_job, "enrich", engine.pending_compatibility_ids)
    return result


def _sse(event: str, data) -> str:
    return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n"


@router.post("/chat/stream")
async def stream_chat_message(
    payload: ChatTurnRequest,
    request: Request,
    background: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = Depends(user_rate_limit("chat")),
    x_idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
):
    """Same turn as POST /chat, with server-sent stage events while it runs.

    Turns that end in a plain-language reply also stream `token` events fragment by fragment.
    Turns whose work is a structured document (search, ingest) stream stages only, since there
    is no partial document worth showing. Honors Idempotency-Key like POST /chat:
    a replay returns the cached result JSON instead of re-running the turn.
    """
    key = normalize_key(x_idempotency_key)
    if key:
        cached = await fetch_cached_response(db, current_user.id, "agent.chat.stream", key)
        if cached is not None:
            return cached
    await enforce_llm_budget(db, current_user)

    req_id = getattr(request.state, "request_id", None)
    engine = PersonalAgentEngine(db=db, request_id=req_id)
    queue: asyncio.Queue[tuple[str, object]] = asyncio.Queue(maxsize=128)

    async def on_stage(stage: str) -> None:
        await queue.put(("stage", stage))

    async def on_token(fragment: str) -> None:
        await queue.put(("token", fragment))

    async def run() -> None:
        try:
            result = await engine.process_chat_message(
                user=current_user,
                content=payload.content,
                auto_approve_profile=payload.auto_approve_profile,
                on_stage=on_stage,
                on_token=on_token,
            )
            await db.commit()
            if key:
                # Claim the result so a client retry after a dropped stream
                # replays instead of re-spending the turn.
                await store_response(db, current_user.id, "agent.chat.stream", key, result)
                await db.commit()
            if engine.notifications:
                background.add_task(enqueue_job, "notify", engine.notifications)
            if engine.pending_compatibility_ids:
                background.add_task(enqueue_job, "enrich", engine.pending_compatibility_ids)
            await queue.put(("result", result))
        except AppError as exc:
            with contextlib.suppress(Exception):
                await db.rollback()
            await queue.put(
                ("error", {"code": exc.code, "message": exc.message, "status": exc.status})
            )
        except Exception:
            with contextlib.suppress(Exception):
                await db.rollback()
            await queue.put(
                (
                    "error",
                    {
                        "code": "chat_failed",
                        "message": "The agent could not finish that turn. Please try again.",
                        "status": 500,
                    },
                )
            )

    task = asyncio.create_task(run())

    async def events():
        yield _sse("stage", {"stage": "thinking"})
        try:
            while True:
                kind, value = await queue.get()
                if kind == "stage":
                    yield _sse("stage", {"stage": value})
                elif kind == "token":
                    yield _sse("token", {"token": value})
                elif kind == "result":
                    yield _sse("message", value)
                    break
                else:
                    yield _sse("error", value)
                    break
        finally:
            if not task.done():
                task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.delete("/chat")
async def clear_chat(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = Depends(user_rate_limit("respond")),
):
    """Clear the visible conversation. The profile, wiki log and fact ledger survive."""
    result = await db.execute(
        delete(AgentMessage).where(AgentMessage.user_id == current_user.id)
    )
    await db.commit()
    return {"cleared": result.rowcount or 0}
