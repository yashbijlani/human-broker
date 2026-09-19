from uuid import UUID
from pydantic import BaseModel
from fastapi import APIRouter
from sqlalchemy import or_, select
from app.api.deps import CurrentUser, DB
from app.core.errors import AppError
from app.models.entities import Introduction, ReputationEvent

router = APIRouter(prefix="/feedback", tags=["feedback"])
ALLOWED = {"INTRO_RELEVANT", "INTRO_IRRELEVANT", "USEFUL_INTRODUCTION", "POOR_INTRODUCTION", "RESULTED_IN_CONVERSATION", "RESULTED_IN_COLLABORATION", "INTERESTED", "NOT_INTERESTED"}
class FeedbackCreate(BaseModel):
    introduction_id: UUID
    event_type: str
    context: dict = {}

@router.post("", status_code=201)
async def create_feedback(body: FeedbackCreate, user_id: CurrentUser, db: DB):
    if body.event_type not in ALLOWED: raise AppError(422, "invalid_feedback_type", "Unsupported feedback type.")
    intro = await db.scalar(select(Introduction).where(Introduction.id == body.introduction_id, or_(Introduction.requester_id == user_id, Introduction.target_id == user_id)))
    if not intro: raise AppError(404, "introduction_not_found", "Introduction not found.")
    subject = intro.target_id if intro.requester_id == user_id else intro.requester_id
    event = ReputationEvent(subject_user_id=subject, actor_user_id=user_id, introduction_id=intro.id, event_type=body.event_type, context=body.context)
    db.add(event); await db.commit(); return {"recorded": True}
