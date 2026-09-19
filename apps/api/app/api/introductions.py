from datetime import datetime, timezone
from uuid import UUID
from pydantic import BaseModel, Field
from fastapi import APIRouter
from sqlalchemy import or_, select
from app.api.deps import CurrentUser, DB
from app.core.errors import AppError
from app.domain.policy import ActorContext, PolicyEngine, PolicySnapshot
from app.domain.types import IntentType, IntroductionStatus
from app.models.entities import Conversation, ConversationMember, InteractionPolicy, Introduction, PrivacyGrant, ProductEvent, User

router = APIRouter(prefix="/introductions", tags=["introductions"])
class IntroCreate(BaseModel):
    target_id: UUID
    intent_type: IntentType
    requester_context: str = Field(min_length=10, max_length=1500)
    proposed_message: str = Field(min_length=10, max_length=1500)

def snapshot(p): return PolicySnapshot(discoverability=p.profile_discoverability, search=p.search, professional=p.professional_introductions, dating=p.dating_introductions, service=p.service_inquiries, recruitment=p.recruitment_inquiries, business=p.business_inquiries, unsolicited_dm=p.unsolicited_dms, contact_disclosure=p.contact_information_disclosure, mutual_introductions=p.mutual_connection_introductions, blocked_intents=tuple(p.blocked_intent_types or []))

@router.post("", status_code=201)
async def create(body: IntroCreate, user_id: CurrentUser, db: DB):
    if body.target_id == user_id: raise AppError(400, "self_introduction", "Choose another person.")
    target_policy = await db.scalar(select(InteractionPolicy).where(InteractionPolicy.user_id == body.target_id)); requester = await db.get(User, user_id)
    if not target_policy: raise AppError(404, "person_not_found", "Person is unavailable.")
    decision = PolicyEngine().can_request_introduction(ActorContext(user_id, requester.verification_level), snapshot(target_policy), body.intent_type)
    if not decision.allowed: raise AppError(403, decision.code, "This person does not accept this kind of introduction.")
    recent = (await db.scalars(select(Introduction).where(Introduction.requester_id == user_id, Introduction.status == IntroductionStatus.PENDING))).all()
    if len(recent) >= 10: raise AppError(429, "introduction_limit", "Resolve existing requests before sending more.")
    intro = Introduction(requester_id=user_id, **body.model_dump()); db.add(intro); await db.commit(); await db.refresh(intro); return intro

@router.get("")
async def list_intros(user_id: CurrentUser, db: DB): return (await db.scalars(select(Introduction).where(or_(Introduction.requester_id == user_id, Introduction.target_id == user_id)).order_by(Introduction.created_at.desc()))).all()

async def respond(intro_id: UUID, status: IntroductionStatus, user_id: UUID, db):
    intro = await db.get(Introduction, intro_id)
    if not intro or intro.target_id != user_id or intro.status != IntroductionStatus.PENDING: raise AppError(404, "introduction_not_actionable", "Introduction is unavailable.")
    intro.status = status; intro.responded_at = datetime.now(timezone.utc)
    if status == IntroductionStatus.ACCEPTED:
        conversation = Conversation(introduction_id=intro.id); db.add(conversation); await db.flush()
        db.add_all([ConversationMember(conversation_id=conversation.id, user_id=intro.requester_id), ConversationMember(conversation_id=conversation.id, user_id=intro.target_id), PrivacyGrant(grantor_id=intro.target_id, grantee_id=intro.requester_id, resource="message")])
    event_type = "INTRO_ACCEPTED" if status == IntroductionStatus.ACCEPTED else "INTRO_DECLINED" if status == IntroductionStatus.DECLINED else "INTRO_MORE_CONTEXT"
    db.add(ProductEvent(user_id=user_id, event_type=event_type, properties={"introduction_id": str(intro.id)}))
    await db.commit(); return {"status": status}

@router.post("/{intro_id}/accept")
async def accept(intro_id: UUID, user_id: CurrentUser, db: DB): return await respond(intro_id, IntroductionStatus.ACCEPTED, user_id, db)
@router.post("/{intro_id}/decline")
async def decline(intro_id: UUID, user_id: CurrentUser, db: DB): return await respond(intro_id, IntroductionStatus.DECLINED, user_id, db)
@router.post("/{intro_id}/more-context")
async def more_context(intro_id: UUID, user_id: CurrentUser, db: DB): return await respond(intro_id, IntroductionStatus.NEEDS_MORE_CONTEXT, user_id, db)
