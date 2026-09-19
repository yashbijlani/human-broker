from pydantic import BaseModel, Field
from sqlalchemy import select
from fastapi import APIRouter
from app.api.deps import CurrentUser, DB
from app.models.entities import OnboardingConversation, PersonFact, PersonModel
from app.schemas.person import EvidenceFact
from app.services.person_model import PersonModelBuilder

router = APIRouter(prefix="/onboarding", tags=["onboarding"])
class MessageIn(BaseModel): content: str = Field(min_length=2, max_length=5000)

@router.post("/message")
async def message(body: MessageIn, user_id: CurrentUser, db: DB):
    conversation = await db.scalar(select(OnboardingConversation).where(OnboardingConversation.user_id == user_id, OnboardingConversation.state == "active"))
    if not conversation: conversation = OnboardingConversation(user_id=user_id, messages=[]); db.add(conversation); await db.flush()
    conversation.messages = [*conversation.messages, {"role": "user", "content": body.content}]
    builder = PersonModelBuilder(); extracted = builder.extract_fallback(body.content, str(conversation.id))
    rows = [PersonFact(user_id=user_id, **fact.model_dump(exclude={"id"})) for fact in extracted]; db.add_all(rows)
    all_rows = list((await db.scalars(select(PersonFact).where(PersonFact.user_id == user_id, PersonFact.deleted_at.is_(None)))).all()) + rows
    facts = [EvidenceFact.model_validate({"id": x.id, "key": x.key, "value": x.value, "category": x.category, "source_type": x.source_type, "source_ref": x.source_ref, "confidence": x.confidence, "visibility": x.visibility, "last_confirmed_at": x.last_confirmed_at}) for x in all_rows]
    built = builder.build(facts); model = await db.scalar(select(PersonModel).where(PersonModel.user_id == user_id))
    for key in ("summary", "professional", "goals", "preferences", "current_objectives", "experience_signals", "confidence", "schema_version"):
        setattr(model, "model_version" if key == "schema_version" else key, getattr(built, key))
    response = "Thanks — I’ve separated what you explicitly said from any future inferences. Add what you can offer, what you’re looking for, and your availability, or review the model now."
    conversation.messages = [*conversation.messages, {"role": "assistant", "content": response}]
    await db.commit(); return {"reply": response, "extracted_facts": extracted, "person_model": built}
