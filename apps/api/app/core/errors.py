from fastapi import Request
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DBAPIError

class AppError(Exception):
    def __init__(self, status: int, code: str, message: str):
        self.status, self.code, self.message = status, code, message

class AIConfigurationError(AppError):
    def __init__(self):
        super().__init__(
            503,
            "ai_not_configured",
            "AI provider unavailable. Set AI_API_KEY and AI_BASE_URL, then restart the API.",
        )

async def app_error_handler(_: Request, exc: AppError):
    return JSONResponse(status_code=exc.status, content={"error": {"code": exc.code, "message": exc.message}})

async def database_error_handler(_: Request, exc: Exception):
    # Never return driver details or SQL to clients. Connection errors are a
    # common local-development failure and should be actionable, not a raw 500.
    return JSONResponse(
        status_code=503,
        content={
            "error": {
                "code": "database_unavailable",
                "message": "The people database is offline. Start it with: docker compose up -d postgres",
            }
        },
    )
