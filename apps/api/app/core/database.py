from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from app.core.config import get_settings
from app.models.base import Base
import app.models.entities  # noqa: F401

_settings = get_settings()


def connect_args_for_url(database_url: str) -> dict:
    """Supabase's transaction pooler (6543) cannot persist prepared statements."""
    return (
        {"statement_cache_size": 0, "prepared_statement_cache_size": 0}
        if ":6543" in database_url
        else {}
    )


engine = create_async_engine(
    _settings.database_url,
    pool_pre_ping=True,
    connect_args=connect_args_for_url(_settings.database_url),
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
        try:
            await conn.execute(text('CREATE EXTENSION IF NOT EXISTS vector'))
        except Exception:  # noqa: BLE001 - optional feature; lexical recall still works
            pass
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
    except Exception:  # noqa: BLE001 - e.g. pgvector unavailable in a vanilla Postgres
        async with engine.begin() as conn:
            await conn.run_sync(
                lambda sync_conn: Base.metadata.create_all(
                    sync_conn,
                    tables=[
                        table
                        for table in Base.metadata.sorted_tables
                        if table.name != "profile_embeddings"
                    ],
                )
            )
