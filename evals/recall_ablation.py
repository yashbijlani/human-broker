"""Recall-pool ablation (Phase 2): FTS lexical vs semantic vs RRF-fused recall@50.

Local DB only. Seeds a synthetic corpus (@ablation.local), embeds it through the
configured gateway (real OpenCode inference gateway when AI_API_KEY is set in the
environment, mock otherwise), measures per-stage recall against ground truth,
then deletes every seeded row. Not a CI gate (needs DB + optionally a key).

Usage (from repo root):
  set -a; source /home/penguin/work/NameOne/.env; set +a
  /home/penguin/work/NameOne/.venv/bin/python evals/recall_ablation.py
"""

import asyncio
import sys
import uuid
from datetime import date, datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps" / "api"))

from sqlalchemy import delete, select

from app.agent.embeddings import backfill_missing_embeddings, reciprocal_rank_fusion, semantic_recall_ids
from app.agent.engine import PersonalAgentEngine
from app.agent.text import build_search_criteria
from app.ai.gateway import AIGateway, AIOperationContext
from app.api.deps import provision_user_records
from app.core.config import get_settings
from app.core.database import SessionLocal
from app.models.entities import AgentMessage, Profile, ProfileEmbedding, ProfileImpression, SearchEvent, User

DOMAINS = {
    "rust": ("Rust engineer", ["Rust", "Tokio", "systems programming"]),
    "python": ("Backend engineer", ["Python", "Django", "REST APIs"]),
    "ml": ("Machine learning engineer", ["machine learning", "PyTorch", "Python"]),
    "frontend": ("Frontend engineer", ["React", "TypeScript", "CSS"]),
    "data": ("Data analyst", ["SQL", "dbt", "analytics engineering"]),
    "design": ("Product designer", ["product design", "Figma", "UX research"]),
    "jazz": ("Jazz drummer", ["jazz drums", "live improvisation", "vinyl records"]),
    "boxer": ("Boxer", ["boxing", "sparring", "footwork drills"]),
}
CITIES = ["Berlin", "London", "Toronto", "New York"]

QUERIES = [
    ("senior remote Rust engineers in Berlin with 5+ years, must know Rust", "rust", "Berlin"),
    ("backend engineers in London with Python and Django", "python", "London"),
    ("machine learning engineers who work with PyTorch", "ml", None),
    ("frontend engineers in Toronto with React", "frontend", "Toronto"),
    ("data analysts with SQL in New York", "data", "New York"),
    ("product designers with Figma in Berlin", "design", "Berlin"),
    ("jazz drummers in London to jam with", "jazz", "London"),
    ("boxers in Berlin for sparring", "boxer", "Berlin"),
]


def _markdown(title, city, skills, n):
    lines = [f"# Ablation {n}", f"> {title} in {city}", "", "## Summary",
             f"{title.lower()} based in {city} who works on {', '.join(skills)}.",
             "6 years of experience in " + skills[0] + ".",
             "", "## Background & Skills"] + [f"- {s}" for s in skills]
    lines += ["", "## Interests & Curiosity", f"- {skills[0]} meetups in {city}."]
    return "\n".join(lines)


async def main() -> int:
    settings = get_settings()
    print(f"provider={settings.ai_provider} embedding_model={settings.ai_embedding_model!r} "
          f"key_set={bool(settings.ai_api_key)} semantic_limit={settings.embedding_recall_limit}")
    seeded: list[uuid.UUID] = []
    ground: dict[str, set[uuid.UUID]] = {}
    async with SessionLocal() as db:
        engine = PersonalAgentEngine(db=db)
        searcher = await provision_user_records(
            db, f"ablation-searcher-{uuid.uuid4().hex[:12]}@ablation.local", "Ablation Searcher",
            password_hash="x")
        searcher.email_verified_at = datetime.now(timezone.utc)
        searcher.date_of_birth = date(1992, 3, 1)
        searcher.adult_attested_at = datetime.now(timezone.utc)
        sprofile = await engine.ensure_profile(searcher)
        smd = _markdown("Backend engineer", "Berlin", ["Python", "Django"], 0)
        sprofile.profile_markdown = smd
        sprofile.headline = smd.splitlines()[1].lstrip("> ").strip()
        seeded.append(searcher.id)
        n = 0
        for domain, (title, skills) in DOMAINS.items():
            for city in CITIES:
                n += 1
                user = await provision_user_records(
                    db, f"ablation-{uuid.uuid4().hex[:12]}@ablation.local", f"Ablation {n}",
                    password_hash="x")
                user.email_verified_at = datetime.now(timezone.utc)
                user.date_of_birth = date(1992, 3, 1)
                user.adult_attested_at = datetime.now(timezone.utc)
                profile = await engine.ensure_profile(user)
                md = _markdown(title, city, skills, n)
                profile.profile_markdown = md
                profile.headline = md.splitlines()[1].lstrip("> ").strip()
                profile.profile_approved = True
                profile.structured_data = {
                    "skills": list(skills), "location": city,
                    "interests": list(skills), "goals": [], "looking_for": [],
                    "personality": [], "preferences": [],
                }
                seeded.append(user.id)
                ground.setdefault(f"{domain}|{city}", set()).add(user.id)
                ground.setdefault(domain, set()).add(user.id)
        await db.commit()

        gw = AIGateway(db, AIOperationContext(user_id=searcher.id, request_id="ablation", operation="ablation"))
        embedded = await backfill_missing_embeddings(db, gw, 500)
        await db.commit()
        print(f"seeded={len(seeded)} embedded={embedded}")

        rows_out = []
        for text, domain, city in QUERIES:
            criteria = build_search_criteria(text, max_results=5)
            query_text = " ".join([criteria.intent_summary, *criteria.keywords,
                                   *criteria.desired_skills, *criteria.desired_interests,
                                   *criteria.desired_goals]).strip() or text
            # Engine recall feeds the scorer with the raw user sentence too; use both forms.
            lex_rows = await engine._lexical_recall(text, searcher.id)
            lex_ids = [u.id for u, _ in lex_rows]
            sem_ids = await semantic_recall_ids(db, gw, text, exclude_user_ids=[searcher.id])
            fused = reciprocal_rank_fusion([lex_ids, sem_ids])[:50] if sem_ids else lex_ids[:50]
            want = ground[f"{domain}|{city}"] if city else ground[domain]
            want.discard(searcher.id)

            def rec(ids):
                return round(len(set(ids) & want) / max(1, len(want)), 3)

            rows_out.append((text, len(want), len(lex_ids), len(sem_ids), len(fused),
                             rec(lex_ids), rec(sem_ids), rec(fused)))
            print(f"q={text!r} relevant={len(want)} lex={len(lex_ids)} sem={len(sem_ids)} fused={len(fused)} "
                  f"R@lex={rec(lex_ids):.3f} R@sem={rec(sem_ids):.3f} R@fused={rec(fused):.3f}")

        def avg(idx):
            return round(sum(r[idx] for r in rows_out) / max(1, len(rows_out)), 3)

        print(f"\nMEANS recall: lexical={avg(5)} semantic={avg(6)} fused={avg(7)}")
        print(f"union check: fused>=lexical on {sum(1 for r in rows_out if r[7] >= r[5])}/{len(rows_out)} queries")

        # cleanup
        await db.execute(delete(ProfileEmbedding).where(ProfileEmbedding.user_id.in_(seeded)))
        await db.execute(delete(SearchEvent).where(SearchEvent.user_id.in_(seeded)))
        await db.execute(delete(ProfileImpression).where(
            ProfileImpression.viewer_id.in_(seeded) | ProfileImpression.profile_user_id.in_(seeded)))
        await db.execute(delete(AgentMessage).where(AgentMessage.user_id.in_(seeded)))
        await db.execute(delete(Profile).where(Profile.user_id.in_(seeded)))
        for uid in seeded:
            u = await db.get(User, uid)
            if u:
                await db.delete(u)
        await db.commit()
        print(f"cleaned={len(seeded)} seeded users")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
