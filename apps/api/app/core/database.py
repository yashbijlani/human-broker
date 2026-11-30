from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from app.core.config import get_settings
from app.models.base import Base
import app.models.entities  # noqa: F401

_settings = get_settings()

# Supabase's transaction pooler (port 6543) cannot persist prepared statements.
_pooler_connect_args = (
    {"statement_cache_size": 0, "prepared_statement_cache_size": 0}
    if ":6543" in _settings.database_url
    else {}
)

engine = create_async_engine(
    _settings.database_url,
    pool_pre_ping=True,
    connect_args=_pooler_connect_args,
)
SessionLocal = async_sessionmaker(engine, expire_on_commit=False)


async def get_db():
    async with SessionLocal() as session:
        yield session


async def create_schema() -> None:
    """Create missing tables. Never drops or alters existing data.

    Production should apply `supabase/migrations/*.sql` (or Alembic) ahead of deploy;
    `create_all` only fills in tables that do not exist yet.
    """
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
