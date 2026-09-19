from uuid import UUID

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.api.deps import CurrentUser, DB
from app.core.errors import AppError
from app.models.entities import Conversation, ConversationMember, Message, ProductEvent

router = APIRouter(prefix="/conversations", tags=["messaging"])


class MessageCreate(BaseModel):
    content: str = Field(min_length=1, max_length=5000)


async def membership(conversation_id, user_id, db):
    member = await db.scalar(
        select(ConversationMember).where(
            ConversationMember.conversation_id == conversation_id,
            ConversationMember.user_id == user_id,
        )
    )
    if not member or member.blocked:
        raise AppError(403, "conversation_forbidden", "You cannot access this conversation.")
    return member


@router.get("")
async def list_conversations(user_id: CurrentUser, db: DB):
    return (
        await db.scalars(
            select(Conversation)
            .join(ConversationMember)
            .where(ConversationMember.user_id == user_id)
            .order_by(Conversation.updated_at.desc())
        )
    ).all()


@router.get("/{conversation_id}")
async def get_conversation(conversation_id: UUID, user_id: CurrentUser, db: DB):
    await membership(conversation_id, user_id, db)
    messages = (
        await db.scalars(
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(Message.created_at)
        )
    ).all()
    db.add(ProductEvent(user_id=user_id, event_type="MESSAGE_OPENED", properties={"conversation_id": str(conversation_id)}))
    await db.commit()
    return messages


@router.post("/{conversation_id}/messages", status_code=201)
async def send(conversation_id: UUID, body: MessageCreate, user_id: CurrentUser, db: DB):
    await membership(conversation_id, user_id, db)
    message = Message(conversation_id=conversation_id, sender_id=user_id, content=body.content)
    db.add(message)
    db.add(ProductEvent(user_id=user_id, event_type="MESSAGE_REPLIED", properties={"conversation_id": str(conversation_id)}))
    await db.commit()
    await db.refresh(message)
    return message
