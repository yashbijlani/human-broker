"""Semantic recall over profile embeddings, fused with lexical retrieval.

Embeddings are an *optional* recall layer: they widen the candidate pool for queries that
share meaning but not vocabulary ("offline-first replication" vs "local-first sync"). Final
ranking still runs through the deterministic hybrid scorer, so a bad or missing embedding can
only lose recall, never invent a match.

Every database or provider interaction degrades gracefully: if pgvector, the embedding table,
or the provider's embedding model is unavailable, discovery silently falls back to lexical
retrieval alone.
"""

import hashlib
import logging
from typing import TYPE_CHECKING, Hashable, Iterable, Sequence, TypeVar
from uuid import UUID

from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.discovery import query_filter_predicates
from app.agent.protocol import ProfileStructuredData
from app.agent.safety import redact_profile, redacted_structured
from app.agent.wiki import profile_completeness_predicate
from app.core.config import get_settings
from app.models.entities import Profile, ProfileEmbedding, User

if TYPE_CHECKING:
    from app.ai.gateway import AIGateway

logger = logging.getLogger(__name__)

MAX_EMBEDDING_TEXT_CHARS = 4000

T = TypeVar("T", bound=Hashable)


def embeddings_available(settings) -> bool:
    """Semantic recall needs a real embedding model (the mock is only for tests)."""
    if not settings.embedding_recall_enabled:
        return False
    if settings.ai_provider == "mock":
        return True
    return bool(settings.ai_embedding_model)


def _model_name(settings) -> str:
    return settings.ai_embedding_model or "default"


def embedding_text(
    headline: str,
    markdown: str,
    structured: dict | ProfileStructuredData | None,
) -> str:
    """Builds the canonical text embedded for a profile.

    Uses the typed fields when present (they are already deduplicated and ordered), and falls
    back to the rendered Markdown so a profile is never embedded as an empty string.
    """
    data = (
        structured.model_copy(deep=True)
        if isinstance(structured, ProfileStructuredData)
        else ProfileStructuredData.model_validate(structured or {})
    )
    parts: list[str] = [headline.strip()] if headline.strip() else []
    if data.location:
        parts.append(f"Location: {data.location}")
    for label, items in (
        ("Skills", data.skills),
        ("Interests", data.interests),
        ("Goals", data.goals),
        ("Personality", data.personality),
        ("Looking to meet", data.looking_for),
    ):
        clean = [item.strip() for item in items if item.strip() and not item.startswith("_")]
        if clean:
            parts.append(f"{label}: " + "; ".join(clean))
    if data.domains:
        parts.append("Domains: " + ", ".join(data.domains))
    if len(parts) <= 1 and markdown.strip():
        parts.append(markdown.strip())
    return "\n".join(parts)[:MAX_EMBEDDING_TEXT_CHARS]


def content_hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def reciprocal_rank_fusion(
    ranked_lists: Sequence[Sequence[T]],
    *,
    k: int = 60,
) -> list[T]:
    """Reciprocal Rank Fusion over ordered id lists.

    RRF is rank-based, so a lexical score and a cosine distance (different scales) can be
    combined without calibration. Documents appearing in both lists rise to the top.
    """
    scores: dict[T, float] = {}
    for ranked in ranked_lists:
        for rank, item in enumerate(ranked, start=1):
            scores[item] = scores.get(item, 0.0) + 1.0 / (k + rank)
    return sorted(scores, key=lambda item: scores[item], reverse=True)


async def _upsert_embedding(
    db: AsyncSession,
    user_id: UUID,
    model: str,
    vector: list[float],
    digest: str,
) -> None:
    stmt = (
        insert(ProfileEmbedding)
        .values(
            user_id=user_id,
            model=model,
            dim=len(vector),
            content_hash=digest,
            embedding=vector,
        )
        .on_conflict_do_update(
            index_elements=[ProfileEmbedding.user_id],
            set_={
                "model": model,
                "dim": len(vector),
                "content_hash": digest,
                "embedding": vector,
                "updated_at": func.now(),
            },
        )
    )
    await db.execute(stmt)


async def refresh_profile_embedding(
    db: AsyncSession,
    gateway: "AIGateway",
    user_id: UUID,
    headline: str,
    markdown: str,
    structured: dict | ProfileStructuredData | None,
    *,
    force: bool = False,
    hidden_sections: list[str] | None = None,
) -> bool:
    """Embeds (or re-embeds) one profile. Best-effort: never raises into the request path."""
    settings = get_settings()
    if not embeddings_available(settings):
        return False
    # Semantic index must respect the same privacy toggles as Markdown sharing.
    markdown = redact_profile(markdown, hidden_sections)
    if isinstance(structured, dict):
        structured = redacted_structured(structured, hidden_sections)
    text = embedding_text(headline, markdown, structured)
    if not text.strip():
        return False
    digest = content_hash(text)
    model = _model_name(settings)
    try:
        existing_hash = await db.scalar(
            select(ProfileEmbedding.content_hash).where(
                ProfileEmbedding.user_id == user_id,
                ProfileEmbedding.model == model,
            )
        )
        if not force and existing_hash == digest:
            return True
        # No mock fallback here: a mock vector would be noise in the real index.
        vectors = await gateway.embed([text], allow_fallback=False)
        if not vectors:
            return False
        vector = vectors[0]
        if len(vector) != settings.embedding_dim:
            logger.warning(
                "embedding_dim_mismatch",
                extra={"expected": settings.embedding_dim, "actual": len(vector)},
            )
            return False
        await _upsert_embedding(db, user_id, model, vector, digest)
        return True
    except Exception as exc:  # noqa: BLE001 - embeddings must never break a request
        logger.warning(
            "embedding_refresh_failed",
            extra={"user_id": str(user_id), "error": type(exc).__name__},
        )
        return False


async def backfill_missing_embeddings(
    db: AsyncSession,
    gateway: "AIGateway",
    limit: int,
) -> int:
    """Embeds up to `limit` profiles that have no embedding yet, newest profiles first."""
    if limit <= 0:
        return 0
    settings = get_settings()
    if not embeddings_available(settings):
        return 0
    model = _model_name(settings)
    try:
        rows = (
            await db.execute(
                select(User, Profile)
                .join(Profile, Profile.user_id == User.id)
                .outerjoin(
                    ProfileEmbedding,
                    (ProfileEmbedding.user_id == User.id)
                    & (ProfileEmbedding.model == model),
                )
                .where(ProfileEmbedding.user_id.is_(None))
                .order_by(Profile.updated_at.desc())
                .limit(limit)
            )
        ).all()
    except Exception as exc:  # noqa: BLE001 - missing table/extension must not break search
        logger.warning("embedding_backfill_unavailable", extra={"error": type(exc).__name__})
        return 0
    if not rows:
        return 0

    texts = [
        embedding_text(
            profile.headline,
            redact_profile(profile.profile_markdown, profile.hidden_sections),
            redacted_structured(profile.structured_data or {}, profile.hidden_sections),
        )
        for _, profile in rows
    ]
    try:
        vectors = await gateway.embed(texts, allow_fallback=False)
    except Exception as exc:  # noqa: BLE001
        logger.warning("embedding_backfill_failed", extra={"error": type(exc).__name__})
        return 0
    if len(vectors) != len(rows):
        return 0

    written = 0
    for (user, _), text, vector in zip(rows, texts, vectors):
        if len(vector) != settings.embedding_dim:
            continue
        try:
            await _upsert_embedding(db, user.id, model, vector, content_hash(text))
            written += 1
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "embedding_backfill_write_failed",
                extra={"user_id": str(user.id), "error": type(exc).__name__},
            )
    return written


async def semantic_recall_ids(
    db: AsyncSession,
    gateway: "AIGateway",
    query: str,
    *,
    exclude_user_ids: Iterable[UUID] = (),
    limit: int | None = None,
    consent_predicate=None,
    criteria=None,
) -> list[UUID]:
    """Returns user ids ordered by cosine similarity to the query, best first."""
    settings = get_settings()
    if not embeddings_available(settings) or not query.strip():
        return []
    try:
        vectors = await gateway.embed(
            [query.strip()[:MAX_EMBEDDING_TEXT_CHARS]], allow_fallback=False
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("embedding_query_failed", extra={"error": type(exc).__name__})
        return []
    if not vectors:
        return []
    query_vector = vectors[0]
    if len(query_vector) != settings.embedding_dim:
        return []

    distance = ProfileEmbedding.embedding.cosine_distance(query_vector)
    want = max(1, int(limit or settings.embedding_recall_limit))
    stmt = (
        select(ProfileEmbedding.user_id, (1 - distance).label("similarity"))
        .join(Profile, Profile.user_id == ProfileEmbedding.user_id)
        .where(
            ProfileEmbedding.model == _model_name(settings),
            profile_completeness_predicate(),
            *query_filter_predicates(criteria, Profile),
        )
    )
    excluded = [uid for uid in exclude_user_ids if uid is not None]
    if excluded:
        stmt = stmt.where(ProfileEmbedding.user_id.notin_(excluded))
    if consent_predicate is not None:
        stmt = stmt.join(User, User.id == ProfileEmbedding.user_id).where(consent_predicate)
    # Bounded top-K in SQL. pgvector's HNSW index stops early when a filter rejects
    # candidates, so enable iterative scanning when the server supports it (0.8+);
    # the savepoint keeps an unsupported SET from poisoning the transaction.
    stmt = stmt.order_by(distance).limit(want)
    try:
        try:
            async with db.begin_nested():
                await db.execute(text("SET LOCAL hnsw.iterative_scan = relaxed_order"))
        except Exception:
            pass
        rows = (await db.execute(stmt)).all()
    except Exception as exc:  # noqa: BLE001
        logger.warning("embedding_recall_unavailable", extra={"error": type(exc).__name__})
        return []

    floor = settings.embedding_min_similarity
    return [
        user_id
        for user_id, similarity in rows
        if similarity is None or similarity >= floor
    ][:want]
