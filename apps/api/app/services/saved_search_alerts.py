"""Periodic saved-search checks with new-match email digests.

Each saved search is checked at most once per min-gap window, consumes one
discovery slot from the owner's daily quota, writes the same search audit as a
chat run, and emails only when the result set contains an unseen match.
"""

import logging
import time
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.agent.engine import PersonalAgentEngine
from app.agent.protocol import SearchCriteria
from app.agent.wiki import profile_is_complete
from app.core.abuse import enforce_discovery_quota
from app.core.config import get_settings
from app.core.database import SessionLocal
from app.core.errors import AppError
from app.models.entities import SavedSearch, User
from app.services.notifications import send_incoming_notifications

logger = logging.getLogger(__name__)


def _render_alert(user: User, saved: SavedSearch, new_candidates: list[dict]) -> dict:
    lines = [
        f"Hi {user.display_name},",
        "",
        f"New matches for your saved search \u201c{saved.name}\u201d:",
        "",
    ]
    for cand in new_candidates[:10]:
        name = cand.get("recipient_name") or "New match"
        reason = (cand.get("sender_reason") or "").strip()
        lines.append(f"- {name}: {reason}" if reason else f"- {name}")
    lines += [
        "",
        "Open NameOne to review the shortlist and approve any introduction.",
        "",
    ]
    return {
        "to": user.email,
        "subject": f"New matches for \u201c{saved.name}\u201d on NameOne",
        "body": "\n".join(lines),
        "user_id": user.id,
    }


async def run_saved_search_alerts() -> dict:
    settings = get_settings()
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(hours=settings.saved_search_alert_min_gap_hours)
    async with SessionLocal() as db:
        ids = list(
            (
                await db.scalars(
                    select(SavedSearch.id)
                    .where(SavedSearch.alerts_enabled.is_(True))
                    .order_by(SavedSearch.created_at.asc())
                    .limit(settings.saved_search_alert_batch)
                )
            ).all()
        )

    checked = alerted = 0
    for saved_id in ids:
        async with SessionLocal() as db:
            saved = await db.get(SavedSearch, saved_id)
            if not saved or not saved.alerts_enabled:
                continue
            if saved.last_run_at is not None and saved.last_run_at > cutoff:
                continue
            user = await db.get(User, saved.user_id)
            if (
                not user
                or not user.notifications_enabled
                or user.email_verified_at is None
            ):
                continue
            engine = PersonalAgentEngine(db=db)
            profile = await engine.ensure_profile(user)
            if not profile_is_complete(profile):
                continue
            try:
                await enforce_discovery_quota(db, user)
            except AppError:
                await db.rollback()
                continue
            criteria = SearchCriteria.model_validate(
                saved.criteria or {"intent_summary": saved.query_text}
            )
            started = time.perf_counter()
            turn_started_at = datetime.now(timezone.utc)
            try:
                candidates, _summary = await engine.discover_and_rank_candidates(
                    user, profile, criteria
                )
                await engine._record_search_audit(
                    user,
                    saved.query_text,
                    criteria,
                    candidates,
                    latency_ms=int((time.perf_counter() - started) * 1000),
                    turn_started_at=turn_started_at,
                )
                result_ids = [str(c["recipient_user_id"]) for c in candidates]
                previous = set(saved.last_result_ids or [])
                new_ids = [cid for cid in result_ids if cid not in previous]
                by_id = {str(c["recipient_user_id"]): c for c in candidates}
                new_candidates = [by_id[cid] for cid in new_ids]
                checked += 1
                if new_ids:
                    new_candidates.sort(key=lambda c: -int(c.get("match_score") or 0))
                    await send_incoming_notifications(
                        [_render_alert(user, saved, new_candidates)]
                    )
                    saved.last_alerted_at = datetime.now(timezone.utc)
                    alerted += 1
                saved.last_result_ids = result_ids
                saved.last_run_at = datetime.now(timezone.utc)
                await db.commit()
            except Exception as exc:  # noqa: BLE001 - one search must not block the batch
                await db.rollback()
                logger.warning(
                    "saved_search_alert_failed",
                    extra={"saved_search_id": str(saved_id), "error": type(exc).__name__},
                )
    return {"checked": checked, "alerted": alerted}
