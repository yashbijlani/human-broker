from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from app.core.config import get_settings
from app.models.base import Base
import app.models.entities  # noqa: F401

_settings = get_settings()


def connect_args_for_url(database_url: str) -> dict:
    """Connection options shared by the app and Alembic.

    Supabase's transaction pooler (6543) cannot persist prepared statements. The server-side
    timeouts are the other half of the availability story: a query that would otherwise pin a
    connection (and a worker) indefinitely is cancelled by Postgres instead.
    """
    args: dict = {}
    if ":6543" in database_url:
        args.update({"statement_cache_size": 0, "prepared_statement_cache_size": 0})
    args["server_settings"] = {
        "application_name": "human-broker",
        "statement_timeout": str(_settings.db_statement_timeout_ms),
        "idle_in_transaction_session_timeout": str(_settings.db_idle_transaction_timeout_ms),
    }
    return args


engine = create_async_engine(
    _settings.database_url,
    pool_pre_ping=True,
    # Model calls hold a session open for their duration; the pool must cover every
    # concurrent slot plus headroom for ordinary requests, or capacity means timeouts.
    pool_size=_settings.db_pool_size or max(20, _settings.llm_max_concurrency + 4),
    max_overflow=_settings.db_max_overflow,
    # Fail a request that cannot get a connection instead of queuing it behind an LLM call.
    pool_timeout=_settings.db_pool_timeout_s,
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
    if not _settings.debug:
        # Production schema comes from Alembic/Supabase migrations; create_all here would
        # silently build a drifted schema (e.g. without migration-only indexes) on a
        # fresh database and mask the missing migration.
        return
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
