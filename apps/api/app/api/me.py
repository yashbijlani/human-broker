from uuid import UUID
from pydantic import BaseModel, Field
from sqlalchemy import select
from fastapi import APIRouter
from app.api.deps import CurrentUser, DB
from app.core.errors import AppError
from app.domain.types import PolicyLevel, Visibility
from app.models.entities import InteractionPolicy, PersonFact, PersonModel, ProductEvent, Profile, User
from app.services.memory import MemoryService

router = APIRouter(tags=["me"])
class ProfilePatch(BaseModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=100)
    headline: str | None = Field(default=None, max_length=240)
    bio: str | None = Field(default=None, max_length=3000)
    city: str | None = Field(default=None, max_length=120)
class FactPatch(BaseModel): value: str | None = Field(default=None, max_length=1000); visibility: Visibility | None = None; incorrect: bool = False
class MemoryPatch(BaseModel):
    content: str | None = Field(default=None, min_length=2, max_length=1000)
    visibility: Visibility | None = None
    action: str = Field(default="update", pattern="^(update|confirm|delete|discard)$")
class PrivacyPatch(BaseModel):
    profile_discoverability: PolicyLevel | None = None
    search: PolicyLevel | None = None
    professional_introductions: PolicyLevel | None = None
    dating_introductions: PolicyLevel | None = None
    service_inquiries: PolicyLevel | None = None
    recruitment_inquiries: PolicyLevel | None = None
    business_inquiries: PolicyLevel | None = None
    unsolicited_dms: PolicyLevel | None = None
    mutual_connection_introductions: bool | None = None
    contact_information_disclosure: PolicyLevel | None = None

@router.get("/me")
async def me(user_id: CurrentUser, db: DB):
    user = await db.get(User, user_id); profile = await db.scalar(select(Profile).where(Profile.user_id == user_id))
    return {"id": user.id, "email": user.email, "verification_level": user.verification_level, "profile": profile}

@router.patch("/me/profile")
async def patch_profile(body: ProfilePatch, user_id: CurrentUser, db: DB):
    profile = await db.scalar(select(Profile).where(Profile.user_id == user_id))
    for key, value in body.model_dump(exclude_none=True).items(): setattr(profile, key, value)
    await db.commit(); return profile

@router.get("/person-model")
async def person_model(user_id: CurrentUser, db: DB):
    model = await db.scalar(select(PersonModel).where(PersonModel.user_id == user_id)); facts = (await db.scalars(select(PersonFact).where(PersonFact.user_id == user_id, PersonFact.deleted_at.is_(None)))).all()
    return {"model": model, "facts": facts}

@router.patch("/person-model/facts/{fact_id}")
async def patch_fact(fact_id: str, body: FactPatch, user_id: CurrentUser, db: DB):
    fact = await db.get(PersonFact, fact_id)
    if not fact or fact.user_id != user_id: raise AppError(404, "fact_not_found", "Fact not found.")
    if body.incorrect: from datetime import datetime, timezone; fact.deleted_at = datetime.now(timezone.utc)
    if body.value is not None: fact.value = body.value
    if body.visibility is not None: fact.visibility = body.visibility
    db.add(ProductEvent(user_id=user_id, event_type="AI_PROFILE_CORRECTED", properties={"fact_id": str(fact.id), "deleted": body.incorrect}))
    await MemoryService(db).rebuild_person_model(user_id)
    await db.commit(); return {"ok": True}

@router.get("/memory")
async def memory(user_id: CurrentUser, db: DB):
    return await MemoryService(db).list(user_id)

@router.patch("/memory/{memory_id}")
async def patch_memory(memory_id: UUID, body: MemoryPatch, user_id: CurrentUser, db: DB):
    item = await MemoryService(db).update(user_id, memory_id, **body.model_dump())
    await db.commit()
    return item

@router.get("/privacy")
async def privacy(user_id: CurrentUser, db: DB): return await db.scalar(select(InteractionPolicy).where(InteractionPolicy.user_id == user_id))

@router.patch("/privacy")
async def patch_privacy(body: PrivacyPatch, user_id: CurrentUser, db: DB):
    policy = await db.scalar(select(InteractionPolicy).where(InteractionPolicy.user_id == user_id))
    for key, value in body.model_dump(exclude_none=True).items(): setattr(policy, key, value)
    await db.commit(); return policy
