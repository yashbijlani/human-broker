import time
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.gateway import AIGateway, AIOperationContext
from app.ai.provider import ChatMessage
from app.api.deps import get_current_user, user_rate_limit, within_llm_budget
from app.core.config import get_settings
from app.core.database import get_db
from app.core.errors import AppError
from app.models.entities import AIInvocation, User

router = APIRouter(prefix="/ai/diagnostics", tags=["ai"])


class ProviderTestRequest(BaseModel):
    prompt: str = Field(default="Reply with exactly BROKER TEST OK", max_length=2000)


@router.get("")
async def diagnostics(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    settings = get_settings()
    if not settings.debug:
        raise AppError(404, "not_found", "Not found.")
    last = await db.scalar(
        select(AIInvocation)
        .where(AIInvocation.user_id == current_user.id)
        .order_by(AIInvocation.created_at.desc())
    )
    return {
        "configured": bool(settings.ai_api_key) or settings.ai_provider == "mock",
        "provider": settings.ai_provider,
        "base_url": settings.ai_base_url,
        "models": {
            "reasoning": settings.ai_reasoning_model,
            "fast": settings.ai_fast_model,
        },
        "last_request_latency_ms": last.latency_ms if last else None,
        "last_request_success": last.success if last else None,
    }


@router.post("/test")
async def test_provider(
    body: ProviderTestRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
    _: None = Depends(user_rate_limit("chat")),
    __: None = Depends(within_llm_budget),
):
    settings = get_settings()
    if not settings.debug:
        raise AppError(404, "not_found", "Not found.")
    started = time.perf_counter()
    gateway = AIGateway(
        db,
        AIOperationContext(
            current_user.id,
            getattr(request.state, "request_id", None),
            "provider_connectivity_test",
        ),
    )
    result = await gateway.chat(
        [ChatMessage(role="user", content=body.prompt)],
        model=settings.ai_fast_model,
    )
    await db.commit()
    return {
        "configured": True,
        "provider": gateway.provider.name,
        "model": result.model,
        "protocol": result.protocol,
        "latency_ms": round((time.perf_counter() - started) * 1000),
        "response": result.content,
    }
