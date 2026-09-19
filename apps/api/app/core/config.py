from functools import lru_cache
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_ENV = Path(__file__).resolve().parents[4] / ".env"

class Settings(BaseSettings):
    database_url: str = "postgresql+asyncpg://human:human@localhost:5432/human_broker"
    redis_url: str = "redis://localhost:6379/0"
    jwt_secret: str = "development-only-change-me"
    ai_api_key: str = ""
    ai_base_url: str = "https://opencode.ai/zen/go/v1"
    ai_reasoning_model: str = "glm-5.2"
    ai_fast_model: str = "glm-5.2"
    ai_embedding_model: str = ""
    ai_evaluator_model: str = "glm-5.2"
    ai_provider: str = "opencode_go"
    debug: bool = False
    dev_auth_bypass: bool = False
    dev_user_email: str = "alice@example.test"
    cors_origins: str = "http://localhost:3000"
    # The API is normally launched from apps/api, while .env lives at the
    # monorepo root. Use an absolute path so configuration is independent of cwd.
    model_config = SettingsConfigDict(env_file=ROOT_ENV, extra="ignore")

@lru_cache
def get_settings() -> Settings:
    return Settings()
