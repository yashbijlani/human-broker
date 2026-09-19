from dataclasses import dataclass
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.entities import ConversationMember, Message, Profile


@dataclass(frozen=True)
class RankedConversation:
    conversation_id: UUID
    participant_name: str
    preview: str
    category: str
    reason: str
    score: float
    needs_response: bool


class InboxRankingService:
    """Replaceable heuristic ranker. It deliberately does not claim to be learned."""

    async def rank_messages(
        self, db: AsyncSession, user_id: UUID, *, query: str = ""
    ) -> list[RankedConversation]:
        memberships = list(
            (
                await db.scalars(
                    select(ConversationMember).where(
                        ConversationMember.user_id == user_id,
                        ConversationMember.blocked.is_(False),
                        ConversationMember.muted.is_(False),
                    )
                )
            ).all()
        )
        now = datetime.now(timezone.utc)
        ranked: list[RankedConversation] = []
        for membership in memberships:
            messages = list(
                (
                    await db.scalars(
                        select(Message)
                        .where(Message.conversation_id == membership.conversation_id)
                        .order_by(Message.created_at.desc())
                        .limit(20)
                    )
                ).all()
            )
            if not messages:
                continue
            latest = messages[0]
            other_member = await db.scalar(
                select(ConversationMember).where(
                    ConversationMember.conversation_id == membership.conversation_id,
                    ConversationMember.user_id != user_id,
                )
            )
            profile = (
                await db.scalar(select(Profile).where(Profile.user_id == other_member.user_id))
                if other_member
                else None
            )
            text = latest.content.lower()
            needs_response = latest.sender_id != user_id
            opportunity = any(term in text for term in ("project", "collaborate", "hire", "invest", "opportunity"))
            urgency = any(term in text for term in ("urgent", "today", "tomorrow", "deadline", "asap"))
            query_relevance = any(term in text for term in query.lower().split() if len(term) > 3)
            age_hours = max(0.0, (now - latest.created_at).total_seconds() / 3600)
            recency = max(0.0, 1 - age_hours / (24 * 30))
            score = 0.35 * float(needs_response) + 0.25 * float(opportunity) + 0.15 * float(urgency) + 0.15 * recency + 0.1 * float(query_relevance)
            category = "opportunity" if opportunity else "needs_response" if needs_response else "low_priority"
            reasons = []
            if needs_response: reasons.append("latest message is from them")
            if opportunity: reasons.append("contains a collaboration or opportunity signal")
            if urgency: reasons.append("contains time-sensitive language")
            if not reasons: reasons.append("recent conversation")
            ranked.append(RankedConversation(membership.conversation_id, profile.display_name if profile else "Unknown member", latest.content[:240], category, "; ".join(reasons), round(score, 3), needs_response))
        return sorted(ranked, key=lambda item: item.score, reverse=True)
