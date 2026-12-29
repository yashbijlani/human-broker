"""Evaluator-model ablation: GLM-5.3-flash vs Muse Ember 1.1 on evaluate_incoming_compatibility.

Fixed synthetic sender/recipient pairs across overlap tiers (high/med/low/none).
Each pair is evaluated by the real engine method twice, switching
settings.ai_evaluator_model between the two models. Gate (flip the prod
default to Ember only if all hold):
  - mean absolute score diff <= 10
  - tier ordering identical between models (and matching expected tier order)
  - zero fallback failures (model result identical to the deterministic
    provisional evaluation means the LLM call failed and fell back)

Usage (live provider + key from env / repo-root .env):
  cd apps/api && ../../.venv/bin/python ../../evals/evaluator_ablation.py
Exit code 0 = gate passes, 1 = gate fails.
"""

import os

os.environ.setdefault("DEBUG", "true")
os.environ.setdefault("DEMO_MODE", "true")
os.environ.setdefault("REDIS_URL", "")
os.environ.setdefault("JWT_SECRET", "ablation-secret-at-least-32-characters-long")

# Load AI_API_KEY from the main checkout .env without printing it.
_MAIN_ENV = "/home/penguin/work/NameOne/.env"
if not os.environ.get("AI_API_KEY") and os.path.exists(_MAIN_ENV):
    for _line in open(_MAIN_ENV):
        if _line.startswith("AI_API_KEY="):
            os.environ["AI_API_KEY"] = _line.split("=", 1)[1].strip().strip('"')
            break

import asyncio
import sys
import time
import uuid
from datetime import date, datetime, timezone

from sqlalchemy import delete

from app.agent.engine import PersonalAgentEngine
from app.agent.protocol import AgentIntroductionPacket, SearchCriteria
from app.api.deps import provision_user_records
from app.core.config import get_settings
from app.core.database import SessionLocal, engine as db_engine
from app.models.entities import AIInvocation, Profile, User

MODELS = ["glm-5.3-flash", "muse-ember-1.1"]

RECIPIENT_MD = """# Recipient

## Summary
Berlin-based jazz drummer. Plays live improvisation gigs, collects vinyl, wants sparring partners for weekend jam sessions.

## Background & Skills
- Jazz drums, live improvisation, session drumming
- Vinyl record collecting

## Interests & Curiosity
- Live jazz gigs in Berlin
- Vinyl records and hi-fi audio

## Current Goals
- Find regular jam partners in Berlin
"""

RECIPIENT_MD2 = """# Recipient Two

## Summary
Senior Python backend engineer in London. Builds APIs with FastAPI and Postgres, cares about developer tooling.

## Background & Skills
- Python, FastAPI, PostgreSQL, Redis
- API design, testing, CI

## Interests & Curiosity
- Developer tooling and open source
- Systems design reading groups

## Current Goals
- Meet other backend engineers for a side project
"""

SENDERS = [
    # (tier, recipient_index, sender_markdown, search_intent)
    (
        "high",
        0,
        "# Sender\n\n## Summary\nJazz drummer in Berlin looking for jam session partners. Love live improvisation and vinyl records.\n\n## Background & Skills\n- Jazz drums and live improvisation\n",
        "find jazz drummers in Berlin for jam sessions",
    ),
    (
        "med",
        0,
        "# Sender\n\n## Summary\nTrumpet player in Berlin who enjoys live gigs and collecting records.\n\n## Background & Skills\n- Trumpet, live performance\n",
        "find musicians for jam sessions in Berlin",
    ),
    (
        "low",
        0,
        "# Sender\n\n## Summary\nWeekend painter in Munich who occasionally collects vinyl.\n\n## Background & Skills\n- Watercolour painting\n",
        "find people who like live music and vinyl",
    ),
    (
        "none",
        0,
        "# Sender\n\n## Summary\nAccountant in Munich. Enjoys hiking and spreadsheets.\n\n## Background & Skills\n- Bookkeeping, taxation\n",
        "find accountants in Munich",
    ),
    (
        "high",
        1,
        "# Sender\n\n## Summary\nPython backend engineer in London working with FastAPI and PostgreSQL. Interested in developer tooling.\n\n## Background & Skills\n- Python, FastAPI, PostgreSQL, Redis\n",
        "find backend engineers in London for a side project",
    ),
    (
        "med",
        1,
        "# Sender\n\n## Summary\nFull-stack developer in London using Python and React.\n\n## Background & Skills\n- Python, React, REST APIs\n",
        "find developers in London for a side project",
    ),
    (
        "low",
        1,
        "# Sender\n\n## Summary\nHR manager in Manchester focused on recruitment.\n\n## Background & Skills\n- Recruitment, onboarding\n",
        "find people in tech",
    ),
    (
        "none",
        1,
        "# Sender\n\n## Summary\nChef in Edinburgh running a fine-dining kitchen.\n\n## Background & Skills\n- Menu planning, kitchen management\n",
        "find chefs in Edinburgh",
    ),
]

TIER_ORDER = ["high", "med", "low", "none"]


async def _provision(db, name):
    user = await provision_user_records(
        db, f"ablation-{uuid.uuid4().hex[:10]}@test.local", name, password_hash="x"
    )
    user.email_verified_at = datetime.now(timezone.utc)
    user.date_of_birth = date(1992, 3, 1)
    user.adult_attested_at = datetime.now(timezone.utc)
    await db.flush()
    return user


async def main() -> int:
    settings = get_settings()
    if not settings.ai_api_key and settings.ai_provider != "mock":
        print("FAIL: no AI_API_KEY configured (live run required)")
        return 1
    await db_engine.dispose()
    created_ids: list[uuid.UUID] = []
    results: dict[tuple[int, str], dict] = {}
    try:
        async with SessionLocal() as db:
            engine = PersonalAgentEngine(db=db)
            recipients = []
            for idx, md in enumerate([RECIPIENT_MD, RECIPIENT_MD2]):
                user = await _provision(db, f"Ablation Recipient {idx}")
                created_ids.append(user.id)
                profile = await engine.ensure_profile(user)
                profile.profile_markdown = md
                profile.headline = md.splitlines()[2][:120] if len(md.splitlines()) > 2 else idx.__str__()
                profile.profile_approved = True
                await db.flush()
                recipients.append((user, profile))
            await db.commit()

            for pair_idx, (tier, recip_idx, sender_md, intent) in enumerate(SENDERS):
                recip_user, recip_profile = recipients[recip_idx]
                packet = AgentIntroductionPacket(
                    packet_id=str(uuid.uuid4()),
                    sender_user_id=str(uuid.uuid4()),
                    sender_name=f"Ablation Sender {pair_idx}",
                    sender_agent_handle=f"ablation-sender-{pair_idx}",
                    recipient_user_id=str(recip_user.id),
                    recipient_name=recip_user.display_name,
                    recipient_agent_handle=recip_user.agent_handle,
                    search_intent=intent,
                    search_criteria=SearchCriteria(intent_summary=intent),
                    sender_profile_md=sender_md,
                    sender_reason="Ablation test introduction.",
                    sender_match_score=80,
                )
                provisional = engine._provisional_evaluation(packet, recip_profile)
                for model in MODELS:
                    settings.ai_evaluator_model = model
                    started = time.perf_counter()
                    ev = await engine.evaluate_incoming_compatibility(
                        packet=packet, recipient=recip_user, recipient_profile=recip_profile
                    )
                    latency = time.perf_counter() - started
                    fallback = (
                        ev.compatibility_score == provisional.compatibility_score
                        and ev.compatibility_explanation == provisional.compatibility_explanation
                    )
                    results[(pair_idx, model)] = {
                        "tier": tier,
                        "recip": recip_idx,
                        "score": ev.compatibility_score,
                        "latency_s": round(latency, 2),
                        "fallback": fallback,
                    }
                    print(
                        f"pair{pair_idx} recip{recip_idx} tier={tier:<5} model={model:<16} "
                        f"score={ev.compatibility_score:>3} latency={latency:5.2f}s fallback={fallback}"
                    )
    finally:
        settings.ai_evaluator_model = "glm-5.3-flash"
        async with SessionLocal() as db:
            await db.execute(delete(AIInvocation).where(AIInvocation.user_id.in_(created_ids)))
            await db.execute(delete(Profile).where(Profile.user_id.in_(created_ids)))
            for uid in created_ids:
                user = await db.get(User, uid)
                if user:
                    await db.delete(user)
            await db.commit()
        await db_engine.dispose()

    diffs = []
    failures = 0
    for pair_idx in range(len(SENDERS)):
        a = results[(pair_idx, MODELS[0])]
        b = results[(pair_idx, MODELS[1])]
        diffs.append(abs(a["score"] - b["score"]))
        failures += int(a["fallback"]) + int(b["fallback"])

    def tier_order(model):
        rows = [(results[(i, model)]["tier"], results[(i, model)]["score"], results[(i, model)]["recip"]) for i in range(len(SENDERS))]
        out = []
        for recip in (0, 1):
            ranked = sorted([r for r in rows if r[2] == recip], key=lambda r: -r[1])
            out.append(tuple(r[0] for r in ranked))
        return tuple(out)

    expected = (tuple(TIER_ORDER), tuple(TIER_ORDER))
    mean_diff = sum(diffs) / len(diffs) if diffs else 999
    gate = mean_diff <= 10 and failures == 0 and tier_order(MODELS[0]) == expected and tier_order(MODELS[1]) == expected
    print(f"\nmean_abs_diff={mean_diff:.2f} max_diff={max(diffs) if diffs else 0} fallbacks={failures}")
    print(f"tier_order glm={tier_order(MODELS[0])} ember={tier_order(MODELS[1])} expected={expected}")
    for model in MODELS:
        lats = [results[(i, model)]["latency_s"] for i in range(len(SENDERS))]
        print(f"latency {model}: mean={sum(lats)/len(lats):.2f}s")
    print("GATE:", "PASS — flip ai_evaluator_model default to muse-ember-1.1" if gate else "FAIL — keep glm-5.3-flash")
    return 0 if gate else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
