"""Semantic recall: embedding text, RRF fusion, pgvector round-trip, and graceful degradation."""

import uuid

import pytest
from sqlalchemy import delete, select

from app.agent.embeddings import (
    backfill_missing_embeddings,
    content_hash,
    embedding_text,
    embeddings_available,
    reciprocal_rank_fusion,
    refresh_profile_embedding,
    semantic_recall_ids,
)
from app.core.config import get_settings
from app.core.database import SessionLocal, engine
from app.models.entities import Profile, ProfileEmbedding, User

DIM = get_settings().embedding_dim


class StubGateway:
    """Deterministic concept embedding: axis 0 = systems, axis 1 = design."""

    def __init__(self, dim: int = DIM):
        self.dim = dim

    async def embed(
        self, texts: list[str], *, allow_fallback: bool = True
    ) -> list[list[float]]:
        vectors = []
        for text in texts:
            lower = text.lower()
            systems = sum(
                lower.count(word)
                for word in ("rust", "systems", "distributed", "local-first", "sync", "compiler")
            )
            design = sum(
                lower.count(word)
                for word in ("design", "designer", "typography", "interface", "frontend")
            )
            vector = [0.0] * self.dim
            vector[0] = float(systems)
            vector[1] = float(design)
            vectors.append(vector)
        return vectors


def test_embedding_text_uses_typed_fields_and_falls_back_to_markdown():
    text = embedding_text(
        "Systems engineer",
        "# Ignored\n",
        {
            "location": "Berlin",
            "skills": ["Rust", "distributed systems"],
            "interests": ["local-first software"],
            "looking_for": ["design-minded builders"],
        },
    )
    assert "Systems engineer" in text
    assert "Berlin" in text
    assert "Rust" in text
    assert "local-first" in text
    assert "design-minded" in text

    fallback = embedding_text("", "# Only markdown\n\nSome prose.", {})
    assert "Some prose." in fallback


def test_embeddings_available_requires_a_real_model():
    from types import SimpleNamespace

    def settings(**overrides):
        base = dict(
            embedding_recall_enabled=True,
            ai_provider="openai_compatible",
            ai_embedding_model="",
        )
        base.update(overrides)
        return SimpleNamespace(**base)

    # No embedding model configured: semantic recall must stay off (no mock-vector index).
    assert embeddings_available(settings()) is False
    # Explicitly disabled.
    assert embeddings_available(settings(embedding_recall_enabled=False)) is False
    # Configured model.
    assert embeddings_available(settings(ai_embedding_model="text-embedding-3-small")) is True
    # Mock provider is allowed without a model (tests only).
    assert embeddings_available(settings(ai_provider="mock")) is True


def test_reciprocal_rank_fusion_rewards_agreement():
    a, b, c, d = uuid.uuid4(), uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    fused = reciprocal_rank_fusion([[a, b, c], [b, d]])
    # `b` appears in both lists, so it must outrank everything else.
    assert fused[0] == b
    assert set(fused) == {a, b, c, d}


@pytest.mark.asyncio
async def test_refresh_and_semantic_recall_roundtrip():
    await engine.dispose()
    suffix = uuid.uuid4().hex[:8]
    gateway = StubGateway()
    created: list[uuid.UUID] = []
    try:
        async with SessionLocal() as db:
            systems_user = User(
                email=f"sys.{suffix}@example.com",
                display_name="Sys Person",
                agent_name="Sys Agent",
                agent_handle=f"sys-{suffix}",
            )
            design_user = User(
                email=f"des.{suffix}@example.com",
                display_name="Design Person",
                agent_name="Design Agent",
                agent_handle=f"des-{suffix}",
            )
            db.add_all([systems_user, design_user])
            await db.flush()
            created = [systems_user.id, design_user.id]

            db.add_all(
                [
                    Profile(
                        user_id=systems_user.id,
                        display_name="Sys Person",
                        headline="Rust distributed systems engineer",
                        profile_markdown="Rust, distributed systems, local-first sync engines.",
                        structured_data={"skills": ["Rust", "distributed systems"]},
                    ),
                    Profile(
                        user_id=design_user.id,
                        display_name="Design Person",
                        headline="Product designer",
                        profile_markdown="Product design, typography and calm interfaces.",
                        structured_data={"skills": ["product design", "typography"]},
                    ),
                ]
            )
            await db.flush()

            assert await refresh_profile_embedding(
                db,
                gateway,
                systems_user.id,
                "Rust distributed systems engineer",
                "Rust, distributed systems, local-first sync engines.",
                {"skills": ["Rust", "distributed systems"]},
            )
            assert await refresh_profile_embedding(
                db,
                gateway,
                design_user.id,
                "Product designer",
                "Product design, typography and calm interfaces.",
                {"skills": ["product design", "typography"]},
            )

            recalled = await semantic_recall_ids(
                db,
                gateway,
                "distributed sync in rust",
                exclude_user_ids=[],
                limit=10,
            )
            assert recalled, "semantic recall should return embedded profiles"
            assert recalled[0] == systems_user.id
            assert design_user.id not in recalled[:1]

            # Unchanged content is a no-op (no re-embed, no extra row).
            before = await db.scalar(
                select(ProfileEmbedding.content_hash).where(
                    ProfileEmbedding.user_id == systems_user.id
                )
            )
            assert before == content_hash(
                embedding_text(
                    "Rust distributed systems engineer",
                    "Rust, distributed systems, local-first sync engines.",
                    {"skills": ["Rust", "distributed systems"]},
                )
            )
            await db.commit()
    finally:
        async with SessionLocal() as db:
            if created:
                await db.execute(delete(User).where(User.id.in_(created)))
                await db.commit()


@pytest.mark.asyncio
async def test_dimension_mismatch_is_rejected():
    await engine.dispose()
    suffix = uuid.uuid4().hex[:8]
    try:
        async with SessionLocal() as db:
            user = User(
                email=f"dim.{suffix}@example.com",
                display_name="Dim Person",
                agent_name="Dim Agent",
                agent_handle=f"dim-{suffix}",
            )
            db.add(user)
            await db.flush()

            wrong = StubGateway(dim=DIM - 1)
            ok = await refresh_profile_embedding(
                db, wrong, user.id, "Headline", "Some profile text.", {}
            )
            assert ok is False
            stored = await db.scalar(
                select(ProfileEmbedding).where(ProfileEmbedding.user_id == user.id)
            )
            assert stored is None
            await db.rollback()
    finally:
        async with SessionLocal() as db:
            await db.execute(delete(User).where(User.email == f"dim.{suffix}@example.com"))
            await db.commit()


@pytest.mark.asyncio
async def test_backfill_embeds_profiles_missing_vectors():
    await engine.dispose()
    suffix = uuid.uuid4().hex[:8]
    try:
        async with SessionLocal() as db:
            user = User(
                email=f"fill.{suffix}@example.com",
                display_name="Fill Person",
                agent_name="Fill Agent",
                agent_handle=f"fill-{suffix}",
            )
            db.add(user)
            await db.flush()
            db.add(
                Profile(
                    user_id=user.id,
                    display_name="Fill Person",
                    headline="Systems engineer",
                    profile_markdown="Rust and distributed systems.",
                    structured_data={"skills": ["Rust"]},
                )
            )
            await db.flush()

            written = await backfill_missing_embeddings(db, StubGateway(), limit=50)
            assert written >= 1
            stored = await db.scalar(
                select(ProfileEmbedding).where(ProfileEmbedding.user_id == user.id)
            )
            assert stored is not None and stored.dim == DIM
            await db.commit()
    finally:
        async with SessionLocal() as db:
            await db.execute(delete(User).where(User.email == f"fill.{suffix}@example.com"))
            await db.commit()
