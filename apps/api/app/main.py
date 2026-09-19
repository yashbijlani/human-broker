import time, uuid
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.exc import DBAPIError
from app.api import ai_diagnostics, ai_tools, auth, broker, conversations, feedback, introductions, me, onboarding, search
from app.core.config import get_settings
from app.core.errors import AppError, app_error_handler, database_error_handler

settings = get_settings(); app = FastAPI(title="Human Broker API", version="0.1.0")
app.add_exception_handler(AppError, app_error_handler)
app.add_exception_handler(DBAPIError, database_error_handler)
app.add_exception_handler(ConnectionError, database_error_handler)
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins.split(","), allow_credentials=True, allow_methods=["*"], allow_headers=["*"])
@app.middleware("http")
async def request_context(request: Request, call_next):
    request.state.request_id = request.headers.get("x-request-id", str(uuid.uuid4())); started=time.perf_counter(); response=await call_next(request); response.headers["x-request-id"]=request.state.request_id; response.headers["server-timing"]=f"app;dur={(time.perf_counter()-started)*1000:.1f}"; return response
@app.get("/health")
async def health(): return {"status":"ok"}
for router in (auth.router, me.router, onboarding.router, broker.router, search.router, introductions.router, conversations.router, ai_tools.router, ai_diagnostics.router, feedback.router): app.include_router(router, prefix="/api")
