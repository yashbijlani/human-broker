import asyncio
import contextlib
import json

from fastapi import APIRouter, BackgroundTasks, Depends, Header, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.engine import PersonalAgentEngine, enrich_compatibility
from app.agent.profile_view import build_profile_summary
from app.agent.protocol import AgentIntroductionPacket
from app.agent.safety import redact_profile, sanitize_untrusted
from app.api.deps import get_current_user, user_rate_limit, within_llm_budget
from app.core.config import get_settings
from app.core.database import get_db
from app.core.errors import AppError
from app.core.idempotency import fetch_cached_response, normalize_key, store_response
from app.models.entities import (
    PENDING_OUTREACH_STATUS,
    AgentMessage,
    IntroductionRequest,
    PendingOutreach,
    User,
)
from app.services.notifications import send_incoming_notifications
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
    messages = await engine.get_conversation_history(current_user.id, limit=100)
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
                "metadata": m.metadata_ or {},
                "created_at": m.created_at.isoformat(),
            }
            for m in messages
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
    __: None = Depends(within_llm_budget),
    x_idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
):
    key = normalize_key(x_idempotency_key)
    cached = await fetch_cached_response(db, current_user.id, "agent.chat", key)
    if cached is not None:
        return cached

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
    __: None = Depends(within_llm_budget),
):
    """Same turn as POST /chat, with server-sent stage events while it runs.

    Turns that end in a plain-language reply also stream `token` events fragment by fragment.
    Turns whose work is a structured document (search, ingest) stream stages only, since there
    is no partial document worth showing.
    """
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


@router.post("/external-packet")
async def receive_external_agent_packet(
    packet: AgentIntroductionPacket,
    request: Request,
    background: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = Depends(user_rate_limit("outreach")),
    __: None = Depends(within_llm_budget),
    x_idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
):
    """Protocol endpoint for API-driven agents to submit an introduction packet.

    Trust boundary: the sender identity and the shared profile come from our own records.
    Anything the caller puts in `sender_profile_md` or `sender_name` is ignored, and the
    request is refused until the owner has reviewed what will be shared.
    """
    from uuid import UUID

    key = normalize_key(x_idempotency_key)
    cached = await fetch_cached_response(db, current_user.id, "agent.external_packet", key)
    if cached is not None:
        return cached

    if str(current_user.id) != packet.sender_user_id:
        raise AppError(403, "sender_mismatch", "Sender user ID must match authenticated user.")

    engine = PersonalAgentEngine(db=db, request_id=getattr(request.state, "request_id", None))
    sender_profile = await engine.ensure_profile(current_user)
    if not sender_profile.profile_approved:
        raise AppError(
            403,
            "profile_not_approved",
            "Review what will be shared before sending introduction requests.",
        )

    # The same gates the in-app dispatch path applies.
    from app.core.abuse import enforce_llm_budget, enforce_outreach_daily_cap

    engine._require_sendable(current_user)
    await enforce_outreach_daily_cap(db, current_user)

    recipient = await db.get(User, UUID(packet.recipient_user_id))
    if not recipient:
        raise AppError(404, "recipient_not_found", "Recipient user does not exist.")
    if recipient.id == current_user.id:
        raise AppError(400, "self_request", "Cannot send an introduction request to yourself.")

    from app.core.abuse import blocked_recipient_ids, recipient_contact_block
    from app.core.moderation import blocked_user_ids

    # Symmetric: either side blocking the other ends the conversation, and this endpoint is
    # reachable by external agents that never pass through `prepare_outreach`.
    if recipient.id in await blocked_user_ids(db, current_user.id):
        raise AppError(
            409,
            "user_blocked",
            "An introduction cannot be sent between these accounts.",
        )
    if recipient.id in await blocked_recipient_ids(db, current_user):
        raise AppError(
            409,
            "recently_declined",
            "This person declined a recent request. Respect the cooldown before trying again.",
        )
    block_reason = await recipient_contact_block(db, current_user, recipient.id)
    if block_reason:
        raise AppError(409, "request_already_pending", block_reason)

    # Intent consent: dating and recruiter-to-candidate packets only reach recipients
    # who opted in — this endpoint never passes through discovery or prepare_outreach.
    from app.agent.intents import classify_search_intent, intent_allows_recipient, normalize_kind

    packet_kind = normalize_kind(getattr(packet.search_criteria, "intent_kind", "peer"))
    packet_direction = getattr(packet.search_criteria, "hiring_direction", "") or ""
    if packet_kind == "peer" and not packet_direction:
        packet_kind, packet_direction = classify_search_intent(packet.search_intent)
    if not intent_allows_recipient(packet_kind, packet_direction, recipient):
        raise AppError(
            403,
            "consent_required",
            "This person has not opted in to this kind of introduction.",
        )
    packet.search_criteria.intent_kind = packet_kind
    packet.search_criteria.hiring_direction = packet_direction

    # Rebuild the packet from server-owned data so the client cannot forge what is shared.
    shared_markdown = redact_profile(
        sender_profile.profile_markdown, sender_profile.hidden_sections
    )
    shared_summary = build_profile_summary(
        shared_markdown,
        sender_profile.hidden_sections,
        current_user.display_name,
        sender_profile.headline,
    )
    trusted_packet = packet.model_copy(
        update={
            "sender_name": current_user.display_name,
            "sender_agent_handle": current_user.agent_handle,
            "recipient_name": recipient.display_name,
            "recipient_agent_handle": recipient.agent_handle,
            "sender_profile_md": shared_markdown,
            # Free text from the caller: it will be shown to, and embedded in the prompt of,
            # another user's agent. Neutralise instruction-shaped lines before it is stored.
            "search_intent": sanitize_untrusted(packet.search_intent, max_chars=400),
            "sender_reason": sanitize_untrusted(packet.sender_reason, max_chars=600),
        }
    )

    # Budget and duplicate-pair checks run before the (paid) evaluation: a packet to an
    # exhausted recipient, or one duplicating a pending request, must not burn tokens on
    # work that is then discarded — and the daily counter only counts committed calls.
    await enforce_llm_budget(db, recipient)
    already_pending = await db.scalar(
        select(IntroductionRequest.id).where(
            IntroductionRequest.sender_id == current_user.id,
            IntroductionRequest.recipient_id == recipient.id,
            IntroductionRequest.status == "pending",
        )
    )
    if already_pending is not None:
        raise AppError(
            409,
            "request_already_pending",
            "An introduction request to this person is already pending.",
        )

    recipient_profile = await engine.ensure_profile(recipient)
    evaluation = await engine.evaluate_incoming_compatibility(
        packet=trusted_packet,
        recipient=recipient,
        recipient_profile=recipient_profile,
    )
    intro_req = IntroductionRequest(
        sender_id=current_user.id,
        recipient_id=recipient.id,
        sender_name=current_user.display_name,
        sender_agent_handle=current_user.agent_handle,
        recipient_name=recipient.display_name,
        recipient_agent_handle=recipient.agent_handle,
        search_intent=trusted_packet.search_intent,
        search_criteria=trusted_packet.search_criteria.model_dump(),
        sender_profile_md=shared_markdown,
        sender_profile_summary=shared_summary,
        sender_reason=trusted_packet.sender_reason,
        sender_match_score=max(0, min(100, trusted_packet.sender_match_score)),
        compatibility_score=evaluation.compatibility_score,
        compatibility_explanation=evaluation.compatibility_explanation,
        compatibility_breakdown={
            "shared_interests": evaluation.shared_interests,
            "complementary_skills": evaluation.complementary_skills,
            "common_goals": evaluation.common_goals,
            "preference_alignment": evaluation.preference_alignment,
            "intent_relevance": evaluation.intent_relevance,
            "intent_kind": packet_kind,
        },
        agent_rank=1,
        matches_active_filter=True,
        status="pending",
    )
    try:
        # Add inside the savepoint: `begin_nested()` flushes pending objects *before* it
        # emits SAVEPOINT, so an add outside would escape the duplicate-pair guard.
        async with db.begin_nested():
            db.add(intro_req)
            await db.flush()
            await engine.recalculate_recipient_ranks(recipient.id)
    except IntegrityError:
        raise AppError(
            409,
            "request_already_pending",
            "An introduction request to this person is already pending.",
        ) from None

    if get_settings().notifications_enabled and recipient.notifications_enabled:
        from app.services.notifications import render_incoming_notification

        subject, body = render_incoming_notification(
            recipient_name=recipient.display_name,
            sender_name=current_user.display_name,
            sender_handle=current_user.agent_handle,
            score=intro_req.compatibility_score,
            explanation=intro_req.compatibility_explanation,
        )
        engine.notifications.append(
            {"to": recipient.email, "subject": subject, "body": body, "user_id": recipient.id}
        )

    response = {
        "request_id": str(intro_req.id),
        # The recipient's assessment is theirs, not the sender's.
        "status": intro_req.status,
        "shared_profile_source": "server_stored_approved_profile",
        "max_shared_chars": get_settings().max_shared_profile_chars,
    }
    await store_response(db, current_user.id, "agent.external_packet", key, response)
    await db.commit()

    if engine.notifications:
        background.add_task(enqueue_job, "notify", engine.notifications)
    return response
