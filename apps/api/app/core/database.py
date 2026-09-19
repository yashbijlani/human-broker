from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from app.core.config import get_settings
from app.models.base import Base

engine = create_async_engine(get_settings().database_url, pool_pre_ping=True)
SessionLocal = async_sessionmaker(engine, expire_on_commit=False)

async def get_db():
    async with SessionLocal() as session:
        yield session

async def create_schema() -> None:
    async with engine.begin() as conn:
        await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        await conn.run_sync(Base.metadata.create_all)
        # create_all does not alter columns created by the stage-1 prototype.
        # Upgrade its JSON embedding column in place so existing local databases
        # can move to native pgvector without being manually dropped.
        embedding_type = await conn.scalar(
            text("SELECT udt_name FROM information_schema.columns WHERE table_name='search_projections' AND column_name='embedding'")
        )
        if embedding_type == "jsonb":
            await conn.execute(text("DROP INDEX IF EXISTS ix_projection_embedding_hnsw"))
            await conn.execute(text("ALTER TABLE search_projections ALTER COLUMN embedding TYPE vector(64) USING CASE WHEN embedding IS NULL THEN NULL ELSE translate(embedding::text, ' ', '')::vector(64) END"))
            await conn.execute(text("CREATE INDEX IF NOT EXISTS ix_projection_embedding_hnsw ON search_projections USING hnsw (embedding vector_cosine_ops)"))
