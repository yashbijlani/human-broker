import base64
import json
from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, Query
from pydantic import BaseModel
from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.engine import PersonalAgentEngine
from app.agent.profile_view import build_profile_summary, looking_for_labels
from app.api.deps import get_current_user, user_rate_limit
from app.core.database import get_db
from app.core.errors import AppError
from app.core.moderation import blocked_user_ids
from app.models.entities import (
    PENDING_OUTREACH_STATUS,
    IntroductionRequest,
    PendingOutreach,
    User,
)
from app.services.account_email import require_adult, require_verified
from app.services.conversations import ensure_conversation
from app.services.jobs import enqueue_job
from app.services.notifications import (
    render_connection_notification,
    render_decision_notification,
    send_incoming_notifications,
)

router = APIRouter(prefix="/requests", tags=["requests"])


class RespondRequestPayload(BaseModel):
    decision: str
    decline_reason: str | None = None


class OutcomeFeedbackPayload(BaseModel):
    outcome: str


DECLINE_REASONS = frozenset({
    "not_relevant", "wrong_intent", "too_far", "not_my_type", "already_know", "other",
})

OUTCOME_FEEDBACK_VALUES = frozenset({"talking", "met", "no_connection"})

def _merge_profile_tags(summary, markdown: str, display_name: str = "") -> dict:
    """Rows dispatched before gender/location tags existed carry an older snapshot.

    Rebuild only the missing tags from the frozen profile text so every card shows them.
    """
    if not isinstance(summary, dict):
        summary = {}
    if summary.get("gender") and summary.get("location"):
        return summary
    fresh = build_profile_summary(markdown or "", [], display_name)
    merged = dict(summary)
    for key in ("gender", "location"):
        if not merged.get(key) and fresh.get(key):
            merged[key] = fresh[key]
    return merged


def _serialize_request(
    r: IntroductionRequest,
    viewer_id: UUID,
    counterparty_contact: str | None = None,
    avatars: dict[UUID, int] | None = None,
    synthetic: dict[UUID, bool] | None = None,
) -> dict:
    """One request, serialized for whoever is looking at it.

    The recipient's agent writes `compatibility_*`, `agent_rank` and `agent_custom_note` as a
    private assessment for its own human. The sender wrote the request, so they may see their
    own words, but returning the recipient's judgement to them would leak another person's
    notes and let a score be gamed by iterating searches.
    """
    sender_summary = _merge_profile_tags(
        r.sender_profile_summary, r.sender_profile_md, r.sender_name
    )
    payload = {
        "id": str(r.id),
        "sender_id": str(r.sender_id),
        "recipient_id": str(r.recipient_id),
        "sender_name": r.sender_name,
        "sender_is_synthetic": bool((synthetic or {}).get(r.sender_id, False)),
        "recipient_is_synthetic": bool((synthetic or {}).get(r.recipient_id, False)),
        "sender_agent_handle": r.sender_agent_handle,
        "sender_avatar_version": (avatars or {}).get(r.sender_id, 0),
        "recipient_name": r.recipient_name,
        "recipient_agent_handle": r.recipient_agent_handle,
        "recipient_avatar_version": (avatars or {}).get(r.recipient_id, 0),
        "sender_profile_summary": sender_summary,
        # Very short intent labels ("friends", "work"), derived from the shared summary.
        "sender_looking_for": looking_for_labels(sender_summary),
        "sender_reason": r.sender_reason,
        "sender_match_score": r.sender_match_score,
        "status": r.status,
        "responded_at": r.responded_at.isoformat() if r.responded_at else None,
        "decline_reason": r.decline_reason,
        "outcome_feedback": r.outcome_feedback,
        "outcome_feedback_at": r.outcome_feedback_at.isoformat() if r.outcome_feedback_at else None,
        "created_at": r.created_at.isoformat(),
        # Only populated for accepted requests, and only for the deciding pair.
        "counterparty_contact": counterparty_contact if r.status == "accepted" else None,
    }
    if r.sender_id == viewer_id:
        # The sender's own words and the parsed criteria. A recipient gets the reason their
        # agent wrote instead: the raw query can carry details the search never meant to share.
        payload["search_intent"] = r.search_intent
        payload["search_criteria"] = r.search_criteria or {}
        # The person they reached out to, so the sender can read who they were introduced to.
        payload["recipient_profile_summary"] = _merge_profile_tags(
            r.recipient_profile_summary,
            getattr(r, "recipient_profile_md", "") or "",
            r.recipient_name,
        )
    if r.recipient_id == viewer_id:
        payload.update(
            {
                "compatibility_score": r.compatibility_score,
                "compatibility_explanation": r.compatibility_explanation,
                "compatibility_breakdown": r.compatibility_breakdown or {},
                "compatibility_status": r.compatibility_status,
                "agent_rank": r.agent_rank,
                "agent_custom_note": r.agent_custom_note,
                "matches_active_filter": r.matches_active_filter,
            }
        )
    return payload


async def _contacts_for(
    db: AsyncSession, requests: list[IntroductionRequest], viewer_id: UUID
) -> dict[UUID, str | None]:
    ids = {
        (r.sender_id if r.recipient_id == viewer_id else r.recipient_id)
        for r in requests
        if r.status == "accepted"
    }
    if not ids:
        return {}
    users = (await db.scalars(select(User).where(User.id.in_(ids)))).all()
    return {user.id: user.contact_note for user in users}


async def _synthetic_flags(
    db: AsyncSession, rows: list[IntroductionRequest], viewer_id: UUID
) -> dict[UUID, bool]:
    """Live `is_synthetic` per sender/recipient, so rows dispatched before the flag was
    serialized still label synthetic counterparties correctly."""
    ids = {
        (r.sender_id if r.recipient_id == viewer_id else r.recipient_id) for r in rows
    }
    ids |= {r.sender_id for r in rows}
    ids |= {r.recipient_id for r in rows}
    if not ids:
        return {}
    result = await db.execute(select(User.id, User.is_synthetic).where(User.id.in_(ids)))
    return {user_id: bool(flag) for user_id, flag in result.all()}


async def _avatar_versions(
    db: AsyncSession, rows: list[IntroductionRequest], viewer_id: UUID
) -> dict[UUID, int]:
    ids = {
        (r.sender_id if r.recipient_id == viewer_id else r.recipient_id) for r in rows
    }
    ids |= {r.sender_id for r in rows}
    if not ids:
        return {}
    result = await db.execute(select(User.id, User.avatar_version).where(User.id.in_(ids)))
    return {user_id: version or 0 for user_id, version in result.all()}


async def _counterparties(
    db: AsyncSession, rows: list[IntroductionRequest], viewer_id: UUID
) -> tuple[dict[UUID, str | None], dict[UUID, int], dict[UUID, bool]]:
    """Contacts, avatars and synthetic flags in one query instead of three round-trips."""
    ids = {r.sender_id for r in rows} | {r.recipient_id for r in rows}
    if not ids:
        return {}, {}, {}
    result = await db.execute(
        select(User.id, User.avatar_version, User.is_synthetic, User.contact_note).where(
            User.id.in_(ids)
        )
    )
    contacts: dict[UUID, str | None] = {}
    avatars: dict[UUID, int] = {}
    synthetic: dict[UUID, bool] = {}
    for user_id, avatar_version, is_synthetic, contact_note in result.all():
        avatars[user_id] = avatar_version or 0
        synthetic[user_id] = bool(is_synthetic)
        if contact_note is not None:
            contacts[user_id] = contact_note
    return contacts, avatars, synthetic


async def _unread_incoming(db: AsyncSession, user: User, blocked: set[UUID]) -> int:
    since = user.incoming_seen_at or datetime(1970, 1, 1, tzinfo=timezone.utc)
    query = (
        select(func.count())
        .select_from(IntroductionRequest)
        .where(
            IntroductionRequest.recipient_id == user.id,
            IntroductionRequest.status == "pending",
            IntroductionRequest.created_at > since,
        )
    )
    if blocked:
        query = query.where(IntroductionRequest.sender_id.notin_(blocked))
    return int(await db.scalar(query) or 0)


async def _unread_outgoing(db: AsyncSession, user: User) -> int:
    since = user.outgoing_seen_at or datetime(1970, 1, 1, tzinfo=timezone.utc)
    return int(
        await db.scalar(
            select(func.count())
            .select_from(IntroductionRequest)
            .where(
                IntroductionRequest.sender_id == user.id,
                IntroductionRequest.status.in_(["accepted", "declined"]),
                IntroductionRequest.responded_at.is_not(None),
                IntroductionRequest.responded_at > since,
            )
        )
        or 0
    )


def _encode_cursor(*parts) -> str:
    payload = json.dumps([str(p) for p in parts], separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(payload).decode().rstrip("=")


def _decode_cursor(cursor: str) -> list[str]:
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        data = json.loads(base64.urlsafe_b64decode(padded.encode()).decode())
        if not isinstance(data, list):
            raise ValueError
        return data
    except Exception as exc:
        raise AppError(400, "invalid_cursor", "Invalid pagination cursor.") from exc


@router.get("/outgoing")
async def list_outgoing_requests(
    offset: int = Query(default=0, ge=0, le=5000),
    limit: int = Query(default=50, ge=1, le=200),
    cursor: str | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = Depends(user_rate_limit("read")),
):
    # An accepted introduction moves to Messages; keeping it here duplicates the contact
    # card and the thread. Declined requests stay: they are the record of a "no".
    filters = [
        IntroductionRequest.sender_id == current_user.id,
        IntroductionRequest.status != "accepted",
    ]
    blocked = await blocked_user_ids(db, current_user.id)
    if blocked:
        filters.append(IntroductionRequest.recipient_id.not_in(blocked))
    total = int(
        await db.scalar(
            select(func.count()).select_from(IntroductionRequest).where(*filters)
        )
        or 0
    )
    row_query = select(IntroductionRequest).where(*filters)
    if cursor:
        parts = _decode_cursor(cursor)
        if len(parts) != 2:
            raise AppError(400, "invalid_cursor", "Invalid pagination cursor.")
        try:
            c_at, c_id = datetime.fromisoformat(parts[0]), UUID(parts[1])
        except ValueError as exc:
            raise AppError(400, "invalid_cursor", "Invalid pagination cursor.") from exc
        row_query = row_query.where(
            or_(
                IntroductionRequest.created_at < c_at,
                and_(
                    IntroductionRequest.created_at == c_at,
                    IntroductionRequest.id < c_id,
                ),
            )
        )
    row_query = row_query.order_by(
        IntroductionRequest.created_at.desc(), IntroductionRequest.id.desc()
    ).limit(limit)
    if not cursor:
        row_query = row_query.offset(offset)
    rows = list((await db.scalars(row_query)).all())
    next_cursor = (
        _encode_cursor(rows[-1].created_at.isoformat(), rows[-1].id)
        if len(rows) == limit
        else None
    )
    contacts, avatars, synthetic = await _counterparties(db, rows, current_user.id)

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

    return {
        "outgoing_requests": [
            _serialize_request(
                r,
                current_user.id,
                contacts.get(r.recipient_id if r.sender_id == current_user.id else r.sender_id),
                avatars,
                synthetic,
            )
            for r in rows
        ],
        "total_count": total,
        "new_count": await _unread_outgoing(db, current_user),
        "next_offset": offset + limit if not cursor and offset + limit < total else None,
        "next_cursor": next_cursor,
        "pending_outreaches": [
            {
                "id": str(p.id),
                "search_intent": p.search_intent,
                "selected_candidates": p.selected_candidates,
                "created_at": p.created_at.isoformat(),
            }
            for p in pending_outreaches
        ],
    }


@router.get("/incoming")
async def list_incoming_requests(
    offset: int = Query(default=0, ge=0, le=5000),
    limit: int = Query(default=50, ge=1, le=200),
    cursor: str | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = Depends(user_rate_limit("read")),
):
    """Incoming requests still awaiting a decision, sorted by the agent's ranking.

    Accepted introductions move to Messages, where the conversation lives; declining keeps
    the card so the decision stays visible. Requests from users you explicitly blocked are
    excluded; they remain listed under Blocked people in Account.
    """
    blocked = await blocked_user_ids(db, current_user.id)
    filters = [
        IntroductionRequest.recipient_id == current_user.id,
        IntroductionRequest.status != "accepted",
    ]
    if blocked:
        filters.append(IntroductionRequest.sender_id.notin_(blocked))

    total = int(
        await db.scalar(
            select(func.count()).select_from(IntroductionRequest).where(*filters)
        )
        or 0
    )
    row_query = select(IntroductionRequest).where(*filters)
    if cursor:
        parts = _decode_cursor(cursor)
        if len(parts) != 4:
            raise AppError(400, "invalid_cursor", "Invalid pagination cursor.")
        try:
            c_rank, c_score = int(parts[0]), int(parts[1])
            c_at, c_id = datetime.fromisoformat(parts[2]), UUID(parts[3])
        except ValueError as exc:
            raise AppError(400, "invalid_cursor", "Invalid pagination cursor.") from exc
        row_query = row_query.where(
            or_(
                IntroductionRequest.agent_rank > c_rank,
                and_(
                    IntroductionRequest.agent_rank == c_rank,
                    IntroductionRequest.compatibility_score < c_score,
                ),
                and_(
                    IntroductionRequest.agent_rank == c_rank,
                    IntroductionRequest.compatibility_score == c_score,
                    IntroductionRequest.created_at < c_at,
                ),
                and_(
                    IntroductionRequest.agent_rank == c_rank,
                    IntroductionRequest.compatibility_score == c_score,
                    IntroductionRequest.created_at == c_at,
                    IntroductionRequest.id < c_id,
                ),
            )
        )
    row_query = row_query.order_by(
        IntroductionRequest.agent_rank.asc(),
        IntroductionRequest.compatibility_score.desc(),
        IntroductionRequest.created_at.desc(),
        IntroductionRequest.id.desc(),
    ).limit(limit)
    if not cursor:
        row_query = row_query.offset(offset)
    rows = list((await db.scalars(row_query)).all())
    next_cursor = (
        _encode_cursor(
            rows[-1].agent_rank,
            rows[-1].compatibility_score,
            rows[-1].created_at.isoformat(),
            rows[-1].id,
        )
        if len(rows) == limit
        else None
    )
    contacts, avatars, synthetic = await _counterparties(db, rows, current_user.id)

    return {
        "active_filter_instruction": current_user.incoming_filter_instruction,
        "total_count": total,
        "new_count": await _unread_incoming(db, current_user, blocked),
        "next_offset": offset + limit if not cursor and offset + limit < total else None,
        "next_cursor": next_cursor,
        "incoming_requests": [
            _serialize_request(
                r,
                current_user.id,
                contacts.get(r.sender_id if r.recipient_id == current_user.id else r.recipient_id),
                avatars,
                synthetic,
            )
            for r in rows
        ],
    }


@router.post("/incoming/seen")
async def mark_incoming_seen(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = Depends(user_rate_limit("respond")),
):
    current_user.incoming_seen_at = datetime.now(timezone.utc)
    await db.commit()
    return {"status": "ok"}


@router.post("/outgoing/seen")
async def mark_outgoing_seen(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = Depends(user_rate_limit("respond")),
):
    current_user.outgoing_seen_at = datetime.now(timezone.utc)
    await db.commit()
    return {"status": "ok"}


@router.post("/{request_id}/respond")
async def respond_to_incoming_request(
    request_id: UUID,
    payload: RespondRequestPayload,
    background: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = Depends(user_rate_limit("respond")),
):
    if payload.decision not in {"accepted", "declined"}:
        raise AppError(400, "invalid_decision", "Decision must be 'accepted' or 'declined'.")
    if payload.decline_reason is not None and payload.decline_reason not in DECLINE_REASONS:
        raise AppError(400, "invalid_decline_reason", "Unknown decline reason.")
    if payload.decision == "accepted":
        require_verified(current_user)
        require_adult(current_user)

    req = await db.get(IntroductionRequest, request_id)
    if not req or req.recipient_id != current_user.id:
        raise AppError(404, "request_not_found", "Incoming introduction request not found.")

    sender = await db.get(User, req.sender_id)
    if sender and sender.id in await blocked_user_ids(db, current_user.id):
        raise AppError(409, "user_blocked", "Unblock this person before responding.")

    # Compare-and-set on `pending`: a double click or a retry must not re-decide the request,
    # rewrite `responded_at`, or queue a second pair of emails.
    transition = await db.execute(
        update(IntroductionRequest)
        .where(
            IntroductionRequest.id == request_id,
            IntroductionRequest.recipient_id == current_user.id,
            IntroductionRequest.status == "pending",
        )
        .values(
            status=payload.decision,
            responded_at=datetime.now(timezone.utc),
            decline_reason=payload.decline_reason if payload.decision == "declined" else None,
        )
        .execution_options(synchronize_session=False)
    )
    if transition.rowcount == 0:
        await db.rollback()
        raise AppError(
            409,
            "request_already_resolved",
            "This introduction request has already been answered.",
        )
    await db.commit()
    await db.refresh(req)

    accepted = payload.decision == "accepted"
    if accepted:
        # A yes opens the only place the two humans can actually talk.
        await ensure_conversation(db, req)
        await db.commit()
    notifications: list[dict] = []
    if sender and sender.notifications_enabled:
        subject, body = render_decision_notification(
            sender_name=sender.display_name,
            recipient_name=current_user.display_name,
            accepted=accepted,
            recipient_contact=current_user.contact_note,
        )
        notifications.append(
            {"to": sender.email, "subject": subject, "body": body, "user_id": sender.id}
        )

    if accepted and current_user.notifications_enabled and sender:
        subject, body = render_connection_notification(
            recipient_name=current_user.display_name,
            sender_name=sender.display_name,
            sender_contact=sender.contact_note,
            recipient_contact=current_user.contact_note,
        )
        notifications.append(
            {"to": current_user.email, "subject": subject, "body": body, "user_id": current_user.id}
        )
    if notifications:
        background.add_task(enqueue_job, "notify", notifications)

    return {
        "request": _serialize_request(
            req,
            current_user.id,
            sender.contact_note if sender else None,
            {sender.id: sender.avatar_version or 0} if sender else {},
            (
                {sender.id: bool(sender.is_synthetic), current_user.id: bool(current_user.is_synthetic)}
                if sender
                else {current_user.id: bool(current_user.is_synthetic)}
            ),
        )
    }


@router.post("/{request_id}/outcome")
async def submit_request_outcome(
    request_id: UUID,
    payload: OutcomeFeedbackPayload,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = Depends(user_rate_limit("respond")),
):
    """Either participant reports how an accepted introduction went."""
    if payload.outcome not in OUTCOME_FEEDBACK_VALUES:
        raise AppError(400, "invalid_outcome", "Unknown outcome feedback.")
    req = await db.get(IntroductionRequest, request_id)
    if not req or current_user.id not in (req.sender_id, req.recipient_id):
        raise AppError(404, "request_not_found", "Introduction request not found.")
    if req.status != "accepted":
        raise AppError(409, "request_not_accepted", "Only accepted introductions can be rated.")
    req.outcome_feedback = payload.outcome
    req.outcome_feedback_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(req)
    return {
        "status": "ok",
        "request_id": str(req.id),
        "outcome_feedback": req.outcome_feedback,
        "outcome_feedback_at": req.outcome_feedback_at.isoformat() if req.outcome_feedback_at else None,
    }


@router.post("/incoming/reset-filter")
async def reset_incoming_filter(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = Depends(user_rate_limit("respond")),
):
    current_user.incoming_filter_instruction = None
    # One statement instead of loading every request, mutating it, and writing it back.
    await db.execute(
        update(IntroductionRequest)
        .where(IntroductionRequest.recipient_id == current_user.id)
        .values(matches_active_filter=True, agent_custom_note=None)
        .execution_options(synchronize_session=False)
    )
    engine = PersonalAgentEngine(db=db)
    await engine.recalculate_recipient_ranks(current_user.id)
    await db.commit()
    return {"status": "ok"}
