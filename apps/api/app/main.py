from contextlib import asynccontextmanager
import asyncio
import time
import uuid
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
import structlog

from app.api import (
    account,
    agent,
    ai_diagnostics,
    auth,
    moderation,
    notifications,
    profile,
    requests,
)
from app.agent.embeddings import embeddings_available
from app.ai.http import close_shared_clients
from app.core.config import get_settings
from app.core.database import SessionLocal
from app.core.errors import AppError, app_error_handler, database_error_handler
from app.core.observability import configure_logging, init_sentry
from app.seed import run_seed

logger = structlog.get_logger()


@asynccontextmanager
async def lifespan(_: FastAPI):
    settings = get_settings()
    if settings.demo_endpoints_enabled:
        try:
            # Demo/dev only: seed personas. Production starts empty.
            await run_seed(force_reset=False)
        except Exception:
            # A cold database must not prevent the API from booting; /health reports it.
            pass
    semantic_recall = embeddings_available(settings)
    if not semantic_recall:
        logger.warning(
            "semantic_recall_disabled",
            reason="no embedding model configured" if not settings.ai_embedding_model else "disabled",
        )
    if not settings.debug and settings.llm_fallback_to_mock:
        # Not fatal (the provider may be healthy for years), but a blip would otherwise return
        # mock-generated compatibility scores stamped as if a real model produced them.
        logger.warning("llm_fallback_to_mock_enabled", hint="set LLM_FALLBACK_TO_MOCK=false")
    logger.info(
        "app_started",
        provider=settings.ai_provider,
        demo=settings.demo_endpoints_enabled,
        wiki_backend=settings.wiki_storage_backend,
        semantic_recall=semantic_recall,
    )
    try:
        yield
    finally:
        await close_shared_clients()


settings = get_settings()
configure_logging(json_logs=settings.log_json or not settings.debug)
init_sentry(settings.sentry_dsn, environment="production" if not settings.debug else "development")

app = FastAPI(
    title="Human Broker API",
    version="1.0.0",
    lifespan=lifespan,
    # Interactive docs reveal the whole surface; keep them off in production.
    docs_url="/docs" if settings.debug else None,
    redoc_url="/redoc" if settings.debug else None,
    openapi_url="/openapi.json" if settings.debug else None,
)

app.add_exception_handler(AppError, app_error_handler)
app.add_exception_handler(DBAPIError, database_error_handler)
app.add_exception_handler(ConnectionError, database_error_handler)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in settings.cors_origins.split(",") if o.strip()],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def request_context(request: Request, call_next):
    request.state.request_id = request.headers.get("x-request-id", str(uuid.uuid4()))
    started = time.perf_counter()
    response = await call_next(request)
    duration_ms = round((time.perf_counter() - started) * 1000, 1)
    response.headers["x-request-id"] = request.state.request_id
    response.headers["server-timing"] = f"app;dur={duration_ms}"
    if request.url.path != "/health":
        logger.info(
            "http_request",
            request_id=request.state.request_id,
            method=request.method,
            path=request.url.path,
            status=response.status_code,
            duration_ms=duration_ms,
        )
    return response


async def _database_status() -> str:
    try:
        async with asyncio.timeout(2):
            async with SessionLocal() as session:
                await session.execute(text("SELECT 1"))
        return "ok"
    except Exception:
        return "unavailable"


@app.get("/health")
@app.get("/api/health", include_in_schema=False)
async def health():
    db_status = await _database_status()
    payload = {
        "status": "ok" if db_status == "ok" else "degraded",
        "database": db_status,
        "llm_provider": settings.ai_provider,
        "llm_model": settings.ai_reasoning_model,
        "notifications": settings.notifications_enabled,
        "semantic_recall": "enabled" if embeddings_available(settings) else "disabled",
    }
    return JSONResponse(status_code=200 if db_status == "ok" else 503, content=payload)


for router in (
    auth.router,
    agent.router,
    profile.router,
    requests.router,
    account.router,
    moderation.router,
    notifications.router,
    ai_diagnostics.router,
):
    app.include_router(router, prefix="/api")
