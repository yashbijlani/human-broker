"""Discovery candidate retrieval boundary.

Keeps candidate recall behind a small module (lexical + typed hard filters) so the
ranking/turn code does not grow SQL. A future index-backed read model replaces this
module without touching the agent engine.

All predicates here are coarse/correctness-preserving: a NULL/unknown typed field passes
(``candidate_passes_query_filters`` in intents.py stays authoritative in Python).
"""

import re
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import load_only

from app.agent.text import extract_normalized_terms
from app.agent.wiki import profile_completeness_predicate
from app.models.entities import Profile, User


def query_filter_predicates(criteria, profile_model):
    """SQL equivalents of the cheap QueryPlan filters (unknowns always pass)."""
    if criteria is None:
        return []
    preds = []
    seniority = (getattr(criteria, "seniority", "") or "").strip().lower()
    if seniority:
        col = func.coalesce(func.lower(profile_model.seniority), "")
        allowed = [seniority]
        if seniority == "senior":
            allowed.append("staff")
        preds.append(or_(col == "", col.in_(allowed)))
    remote = (getattr(criteria, "remote", "") or "").strip().lower()
    if remote:
        col = func.coalesce(func.lower(profile_model.remote_preference), "")
        preds.append(or_(col == "", col == "any", col == remote))
    min_years = getattr(criteria, "min_years", None)
    if min_years is not None:
        preds.append(
            or_(
                profile_model.years_experience.is_(None),
                profile_model.years_experience >= min_years,
            )
        )
    availability = (getattr(criteria, "availability", "") or "").strip().lower()
    if availability == "available_now":
        col = func.coalesce(func.lower(profile_model.availability), "")
        preds.append(or_(col == "", col == "available_now"))
    return preds


async def lexical_recall(
    db: AsyncSession,
    query_text: str,
    sender_id: UUID,
    *,
    consent_predicate=None,
    criteria=None,
    limit: int = 100,
) -> list[tuple[User, Profile]]:
    """Bounded Postgres full-text prefilter (canonical stems + synonyms, OR semantics)."""
    fts_terms: list[str] = []
    for term in extract_normalized_terms(query_text):
        if term not in fts_terms and re.fullmatch(r"[a-z0-9+#-]{3,}", term):
            fts_terms.append(term)
    fts_terms = fts_terms[:14]
    if not fts_terms:
        return []

    tsquery = func.websearch_to_tsquery("simple", " or ".join(fts_terms))
    conditions = [
        User.id != sender_id,
        Profile.search_vector.op("@@")(tsquery),
        profile_completeness_predicate(),
        *query_filter_predicates(criteria, Profile),
    ]
    if consent_predicate is not None:
        conditions.append(consent_predicate)
    statement = (
        select(User, Profile)
        .join(Profile, Profile.user_id == User.id)
        .options(
            load_only(
                Profile.user_id,
                Profile.headline,
                Profile.profile_markdown,
                Profile.structured_data,
                Profile.hidden_sections,
                Profile.seniority,
                Profile.remote_preference,
                Profile.availability,
                Profile.comp_expectation,
                Profile.work_authorization,
                Profile.years_experience,
                Profile.primary_role,
            )
        )
        .where(*conditions)
        .order_by(func.ts_rank(Profile.search_vector, tsquery).desc())
        .limit(limit)
    )
    return list((await db.execute(statement)).all())


async def recent_complete_profiles(
    db: AsyncSession,
    sender_id: UUID,
    *,
    criteria=None,
    consent_predicate=None,
    exclude_ids=(),
    limit: int = 10,
) -> list[tuple[User, Profile]]:
    """Recent complete profiles for sparse corpora / narrow queries, same hard filters."""
    conditions = [
        User.id != sender_id,
        profile_completeness_predicate(),
        *query_filter_predicates(criteria, Profile),
    ]
    if consent_predicate is not None:
        conditions.append(consent_predicate)
    if exclude_ids:
        conditions.append(User.id.notin_(list(exclude_ids)))
    statement = (
        select(User, Profile)
        .join(Profile, Profile.user_id == User.id)
        .where(*conditions)
        .order_by(Profile.updated_at.desc())
        .limit(limit)
    )
    return list((await db.execute(statement)).all())
