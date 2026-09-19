import time

from fastapi import APIRouter, Request
from pydantic import BaseModel
from sqlalchemy import select

from app.ai.gateway import AIGateway, AIOperationContext
from app.ai.provider import ChatMessage
from app.api.deps import CurrentUser, DB
from app.core.config import get_settings
from app.core.errors import AppError
from app.models.entities import AIInvocation

router = APIRouter(prefix="/ai/diagnostics", tags=["ai"])


class ProviderTestRequest(BaseModel):
    prompt: str = "Reply with exactly BROKER TEST OK"


class ProviderTestResponse(BaseModel):
    configured: bool
    provider: str
    base_url: str
    model: str
    protocol: str
    connectivity: str
    latency_ms: int
    response: str
    exact_match: bool
    usage: dict


@router.get("")
async def diagnostics(user_id: CurrentUser, db: DB):
    settings = get_settings()
    if not settings.debug:
        raise AppError(404, "not_found", "Not found.")
    last = await db.scalar(
        select(AIInvocation)
        .where(AIInvocation.user_id == user_id)
        .order_by(AIInvocation.created_at.desc())
    )
    return {
        "configured": bool(settings.ai_api_key),
        "provider": settings.ai_provider,
        "base_url": settings.ai_base_url,
        "models": {
            "reasoning": settings.ai_reasoning_model,
            "fast": settings.ai_fast_model,
            "evaluator": settings.ai_evaluator_model,
            "embedding": settings.ai_embedding_model or None,
        },
        "connectivity": "not_tested",
        "last_request_latency_ms": last.latency_ms if last else None,
        "last_request_success": last.success if last else None,
    }


@router.post("/test", response_model=ProviderTestResponse)
async def test_provider(body: ProviderTestRequest, request: Request, user_id: CurrentUser, db: DB):
    settings = get_settings()
    if not settings.debug:
        raise AppError(404, "not_found", "Not found.")
    started = time.perf_counter()
    gateway = AIGateway(db, AIOperationContext(user_id, request.state.request_id, "provider_connectivity_test"))
    result = await gateway.chat([ChatMessage(role="user", content=body.prompt)], model=settings.ai_fast_model)
    expected = "BROKER TEST OK" if body.prompt.strip() == "Reply with exactly BROKER TEST OK" else None
    await db.commit()
    return {
        "configured": True,
        "provider": gateway.provider.name,
        "base_url": settings.ai_base_url,
        "model": result.model,
        "protocol": result.protocol,
        "connectivity": "ok",
        "latency_ms": round((time.perf_counter() - started) * 1000),
        "response": result.content,
        "exact_match": expected is not None and result.content.strip() == expected,
        "usage": result.usage.model_dump(),
    }
