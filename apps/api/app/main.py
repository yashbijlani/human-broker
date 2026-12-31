from contextlib import asynccontextmanager
import asyncio
import json
import time
import uuid
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, SQLAlchemyError
import structlog

from app.api import (
    account,
    avatars,
    agent,
    billing,
    ai_diagnostics,
    conversations,
    auth,
    moderation,
    notifications,
    profile,
    requests,
    saved_searches,
)
from app.agent.embeddings import embeddings_available
from app.agent.resume_file import RESUME_FILE_MAX_BYTES
from app.ai.http import close_shared_clients
from app.core.config import get_settings
from app.core.database import SessionLocal
from app.core.errors import AppError, app_error_handler, database_error_handler
from app.core.observability import configure_logging, init_sentry
from app.seed import run_seed, run_synthetic_seed
from app.services import realtime

logger = structlog.get_logger()


@asynccontextmanager
async def lifespan(_: FastAPI):
    settings = get_settings()
    if settings.demo_endpoints_enabled:
        try:
            # Demo/dev only: seed personas and reset helpers.
            await run_seed(force_reset=False)
        except Exception:
            # A cold database must not prevent the API from booting; /health reports it.
            pass
    elif settings.seed_synthetic_profiles:
        try:
            # Production population, without exposing the demo account picker or reset route.
            await run_synthetic_seed()
        except Exception as exc:  # noqa: BLE001 - boot must survive a cold database
            logger.warning("synthetic_seed_failed", error=type(exc).__name__)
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
        synthetic_seed=settings.seed_synthetic_profiles,
        wiki_backend=settings.wiki_storage_backend,
        semantic_recall=semantic_recall,
    )
    await realtime.start_redis_listener()
    try:
        yield
    finally:
        await realtime.stop_redis_listener()
        await close_shared_clients()


settings = get_settings()
configure_logging(json_logs=settings.log_json or not settings.debug)
init_sentry(settings.sentry_dsn, environment="production" if not settings.debug else "development")

app = FastAPI(
    title="NameOne API",
    version="1.0.0",
    lifespan=lifespan,
    # Interactive docs reveal the whole surface; keep them off in production.
    docs_url="/docs" if settings.debug else None,
    redoc_url="/redoc" if settings.debug else None,
    openapi_url="/openapi.json" if settings.debug else None,
)

app.add_exception_handler(AppError, app_error_handler)
app.add_exception_handler(DBAPIError, database_error_handler)
app.add_exception_handler(SQLAlchemyError, database_error_handler)
app.add_exception_handler(ConnectionError, database_error_handler)

class BodySizeLimitMiddleware:
    """Reject oversized bodies before Starlette buffers them into memory.

    There is no upload or streaming endpoint, so every request body is a small JSON document.
    Without a ceiling a single client can make the process hold hundreds of megabytes.
    """

    def __init__(self, app, max_bytes: int):
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        # The resume upload path accepts multipart files up to RESUME_FILE_MAX_BYTES,
        # so its ceiling must cover the file plus multipart overhead. Every other route
        # (JSON-only) stays at the small default to bound buffering.
        limit = self.max_bytes
        if scope.get("path") == "/api/profile/import-resume-file":
            limit = max(limit, RESUME_FILE_MAX_BYTES + 128 * 1024)

        headers = {key.lower(): value for key, value in scope.get("headers", [])}
        declared = headers.get(b"content-length")
        if declared and declared.isdigit() and int(declared) > limit:
            return await _too_large(send, limit)

        received = 0
        rejected = False
        started = False

        async def limited_receive():
            # A framework that parses the body converts *any* exception raised here into its
            # own 400, so the refusal is written to the wire first and the app is told the
            # stream ended. Its attempt to answer is dropped below.
            nonlocal received, rejected
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit and not rejected:
                    rejected = True
                    await _too_large(send, limit)
                    return {"type": "http.disconnect"}
            return message

        async def tracked_send(message):
            nonlocal started
            if rejected:
                return
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, tracked_send)
        except Exception:
            if not rejected:
                raise


async def _too_large(send, max_bytes: int) -> None:
    body = json.dumps(
        {
            "error": {
                "code": "request_too_large",
                "message": f"Request body exceeds {max_bytes} bytes.",
            }
        }
    ).encode()
    await send(
        {
            "type": "http.response.start",
            "status": 413,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode()),
                (b"connection", b"close"),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})


def _security_headers(response, *, debug: bool) -> None:
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
    response.headers.setdefault("Permissions-Policy", "geolocation=(), microphone=(), camera=()")
    if not debug:
        response.headers.setdefault(
            "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
        )


async def request_context(request: Request, call_next):
    request.state.request_id = request.headers.get("x-request-id", str(uuid.uuid4()))
    # Cookie-authenticated mutations must carry an allowed Origin (the access cookie may
    # be SameSite=None for cross-site API hosting, so Origin is the CSRF boundary).
    if (
        request.method in {"POST", "PUT", "PATCH", "DELETE"}
        and request.url.path.startswith("/api")
        and request.cookies.get("nb_access")
        and not request.headers.get("authorization")
    ):
        origin = request.headers.get("origin")
        if origin:
            allowed = {
                o.strip().rstrip("/")
                for o in settings.cors_origins.split(",")
                if o.strip()
            }
            if settings.public_base_url:
                allowed.add(settings.public_base_url.rstrip("/"))
            host = request.headers.get("host", "")
            if host:
                allowed.add(f"{request.url.scheme}://{host}")
            if origin.rstrip("/") not in allowed:
                return JSONResponse(
                    status_code=403,
                    content={"error": {"code": "invalid_origin", "message": "Cross-site request refused."}},
                )
    started = time.perf_counter()
    response = await call_next(request)
    duration_ms = round((time.perf_counter() - started) * 1000, 1)
    response.headers["x-request-id"] = request.state.request_id
    _security_headers(response, debug=settings.debug)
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


# Added inner-first: the last middleware added is the outermost. CORS must wrap the 413s
# raised by the body limit, and the request context must wrap it to attach the request id.
app.add_middleware(BodySizeLimitMiddleware, max_bytes=settings.max_request_bytes)
app.add_middleware(BaseHTTPMiddleware, dispatch=request_context)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in settings.cors_origins.split(",") if o.strip()],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


_health_cache: tuple[float, str] = (0.0, "unavailable")
_HEALTH_TTL_S = 2.0
_health_lock = asyncio.Lock()


async def _database_status() -> str:
    """Cheap, coalesced liveness probe.

    `/health` is unauthenticated and called by the platform every few seconds; without a
    short cache, polling it is a free way to consume the connection pool.
    """
    global _health_cache
    cached_at, cached = _health_cache
    if time.monotonic() - cached_at < _HEALTH_TTL_S:
        return cached
    # Single-flight: a burst after the TTL must not open one connection per caller.
    async with _health_lock:
        cached_at, cached = _health_cache
        if time.monotonic() - cached_at < _HEALTH_TTL_S:
            return cached
        try:
            async with asyncio.timeout(2):
                async with SessionLocal() as session:
                    await session.execute(text("SELECT 1"))
            status = "ok"
        except Exception:
            status = "unavailable"
        _health_cache = (time.monotonic(), status)
        return status


@app.get("/health")
@app.get("/api/health", include_in_schema=False)
async def health():
    db_status = await _database_status()
    payload = {
        "status": "ok" if db_status == "ok" else "degraded",
        "database": db_status,
    }
    return JSONResponse(status_code=200 if db_status == "ok" else 503, content=payload)


for router in (
    auth.router,
    agent.router,
    conversations.router,
    profile.router,
    requests.router,
    account.router,
    avatars.router,
    moderation.router,
    notifications.router,
    ai_diagnostics.router,
    billing.router,
    saved_searches.router,
):
    app.include_router(router, prefix="/api")
