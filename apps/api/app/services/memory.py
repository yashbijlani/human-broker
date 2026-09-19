from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.domain.types import FactSource, Visibility
from app.models.entities import MemoryItem, PersonFact, PersonModel, ProductEvent
from app.schemas.person import EvidenceFact
from app.services.person_model import PersonModelBuilder


class MemoryService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def list(self, user_id: UUID, *, include_proposed: bool = True) -> list[MemoryItem]:
        statuses = ["active", "proposed"] if include_proposed else ["active"]
        return list(
            (
                await self.db.scalars(
                    select(MemoryItem)
                    .where(MemoryItem.user_id == user_id, MemoryItem.status.in_(statuses))
                    .order_by(MemoryItem.updated_at.desc())
                )
            ).all()
        )

    async def propose(
        self,
        user_id: UUID,
        content: str,
        *,
        source: str = "broker",
        memory_type: str = "explicit",
        source_ref: str | None = None,
    ) -> MemoryItem:
        item = MemoryItem(
            user_id=user_id,
            content=content.strip(),
            memory_type=memory_type,
            source=source,
            source_ref=source_ref,
            confidence=0.9 if memory_type == "explicit" else 0.65,
            visibility=Visibility.PRIVATE,
            status="proposed",
        )
        self.db.add(item)
        await self.db.flush()
        return item

    async def update(
        self,
        user_id: UUID,
        memory_id: UUID,
        *,
        content: str | None = None,
        visibility: Visibility | None = None,
        action: str = "update",
    ) -> MemoryItem:
        item = await self.db.get(MemoryItem, memory_id)
        if not item or item.user_id != user_id or item.status == "deleted":
            raise AppError(404, "memory_not_found", "Memory item not found.")
        if action == "delete" or action == "discard":
            item.status = "deleted"
        elif action == "confirm":
            item.status = "active"
            item.confidence = max(item.confidence, 0.95)
            await self._upsert_fact(item)
        else:
            if content is not None:
                item.content = content.strip()
            if visibility is not None:
                item.visibility = visibility
            if item.status == "active":
                await self._upsert_fact(item)
        self.db.add(
            ProductEvent(
                user_id=user_id,
                event_type="AI_MEMORY_CORRECTED",
                properties={"memory_id": str(item.id), "action": action},
            )
        )
        await self.db.flush()
        return item

    async def _upsert_fact(self, item: MemoryItem) -> None:
        fact = await self.db.scalar(
            select(PersonFact).where(
                PersonFact.user_id == item.user_id,
                PersonFact.source_ref == f"memory:{item.id}",
                PersonFact.deleted_at.is_(None),
            )
        )
        if fact:
            fact.value = item.content
            fact.visibility = item.visibility
            fact.confidence = item.confidence
            fact.last_confirmed_at = datetime.now(timezone.utc)
        else:
            self.db.add(
                PersonFact(
                    user_id=item.user_id,
                    key="memory.preference",
                    value=item.content,
                    category="preference",
                    source_type=FactSource.EXPLICIT if item.memory_type == "explicit" else FactSource.INFERRED,
                    source_ref=f"memory:{item.id}",
                    confidence=item.confidence,
                    visibility=item.visibility,
                    last_confirmed_at=datetime.now(timezone.utc),
                )
            )
        await self.db.flush()
        await self.rebuild_person_model(item.user_id)

    async def rebuild_person_model(self, user_id: UUID) -> PersonModel:
        rows = list(
            (
                await self.db.scalars(
                    select(PersonFact).where(
                        PersonFact.user_id == user_id, PersonFact.deleted_at.is_(None)
                    )
                )
            ).all()
        )
        facts = [
            EvidenceFact.model_validate(
                {
                    "id": row.id,
                    "key": row.key,
                    "value": row.value,
                    "category": row.category,
                    "source_type": row.source_type,
                    "source_ref": row.source_ref,
                    "confidence": row.confidence,
                    "visibility": row.visibility,
                    "last_confirmed_at": row.last_confirmed_at,
                }
            )
            for row in rows
        ]
        built = PersonModelBuilder().build(facts)
        model = await self.db.scalar(select(PersonModel).where(PersonModel.user_id == user_id))
        if not model:
            model = PersonModel(user_id=user_id)
            self.db.add(model)
        model.summary = built.summary
        model.professional = built.professional
        model.goals = built.goals
        model.preferences = built.preferences
        model.current_context = {"objectives": built.current_objectives}
        model.confidence = built.confidence
        model.model_version = built.schema_version
        await self.db.flush()
        return model
