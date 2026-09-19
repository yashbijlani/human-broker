from uuid import UUID

from fastapi import APIRouter, Request
from sqlalchemy import select

from app.api.deps import CurrentUser, DB
from app.core.config import get_settings
from app.core.errors import AppError
from app.models.entities import AIInvocation, BrokerSession
from app.schemas.broker import BrokerMessageRequest, BrokerMessageResponse, BrokerState
from app.services.broker import BrokerService

router = APIRouter(prefix="/broker", tags=["broker"])


@router.post("/message", response_model=BrokerMessageResponse)
async def message(body: BrokerMessageRequest, request: Request, user_id: CurrentUser, db: DB):
    session = await db.get(BrokerSession, body.session_id) if body.session_id else None
    if session and session.user_id != user_id:
        raise AppError(404, "broker_session_not_found", "Broker session not found.")
    if not session:
        session = BrokerSession(
            user_id=user_id,
            title=body.message[:120],
            state=BrokerState().model_dump(mode="json"),
            messages=[],
        )
        db.add(session)
        await db.flush()
    response = await BrokerService(db, user_id, request).handle(body.message, session)
    await db.commit()
    return response


@router.get("/sessions/{session_id}")
async def get_session(session_id: UUID, user_id: CurrentUser, db: DB):
    session = await db.get(BrokerSession, session_id)
    if not session or session.user_id != user_id:
        raise AppError(404, "broker_session_not_found", "Broker session not found.")
    return session


@router.get("/lab")
async def ai_lab(user_id: CurrentUser, db: DB):
    if not get_settings().debug:
        raise AppError(404, "not_found", "Not found.")
    invocations = list(
        (
            await db.scalars(
                select(AIInvocation)
                .where(AIInvocation.user_id == user_id)
                .order_by(AIInvocation.created_at.desc())
                .limit(100)
            )
        ).all()
    )
    sessions = list(
        (
            await db.scalars(
                select(BrokerSession)
                .where(BrokerSession.user_id == user_id)
                .order_by(BrokerSession.updated_at.desc())
                .limit(20)
            )
        ).all()
    )
    return {
        "environment": "development",
        "provider": get_settings().ai_provider,
        "models": {
            "reasoning": get_settings().ai_reasoning_model,
            "fast": get_settings().ai_fast_model,
            "embedding": get_settings().ai_embedding_model,
            "evaluator": get_settings().ai_evaluator_model,
        },
        "sessions": sessions,
        "invocations": invocations,
    }
