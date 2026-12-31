"""Golden matching eval for dating + peer intents (deterministic, no DB/LLM).

Mirrors evals/hiring_eval.py: deterministic stages only
(build_search_criteria parse, candidate_passes_hard_filters consent/gender/age,
candidate_passes_query_filters, score_candidate_profile + relevance gate,
evidence lines on redacted markdown). Recall-pool/LLM-rerank ablations need a
live DB+provider and are measured separately via search funnel instrumentation.

Dating gates: consent-off or known gender/age mismatch must NEVER surface.
Peer gates: QueryPlan filters must earn their keep over scorer-only.

Usage: python evals/matching_eval.py [--min-dating-pr 0.80] [--min-peer-pr 0.80]
"""

import argparse
import math
import sys
import time
from datetime import date
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps" / "api"))

from app.agent.intents import (
    age_on,
    candidate_passes_hard_filters,
    candidate_passes_query_filters,
    extract_age_range,
)
from app.agent.safety import redact_profile
from app.agent.text import (
    build_search_criteria,
    candidate_gender_from_text,
    prepare_scoring_context,
    query_genders,
    score_candidate_profile,
)

# ------------------------------------------------------------------ dating corpus

_GENDER_LINE = {"woman": "woman", "man": "man", "other": "non-binary"}


def _dob(age: int) -> date:
    today = date.today()
    return date(today.year - age, today.month, min(today.day, 28))


def _dating_profile(pid, gender, age, city, interests, *, dating_open=True, hidden=None):
    headline = f"{age} in {city}, into {', '.join(interests[:2])}"
    lines = [f"# Person {pid}", f"> {headline}", "", "## Summary",
             f"Gender: {_GENDER_LINE[gender]}",
             f"Based in {city}. I enjoy {', '.join(interests)}."]
    lines += ["", "## Interests & Curiosity"] + [f"- {i}" for i in interests]
    if hidden:
        lines += ["", "## Current Goals", f"- {hidden}"]
    markdown = "\n".join(lines)
    return {
        "id": pid, "gender": gender, "age": age, "dob": _dob(age), "city": city,
        "interests": list(interests), "dating_open": dating_open,
        "hidden_sections": ["Current Goals"] if hidden else [],
        "headline": headline, "markdown": markdown,
        "structured": {"skills": [], "location": city, "interests": list(interests),
                       "goals": [], "looking_for": ["dating"]},
        "seniority": None, "remote": None, "years": None, "availability": None,
    }


def build_dating_corpus() -> list[dict]:
    profiles: list[dict] = []
    n = 0

    def add(gender, age, city, interests, **kw):
        nonlocal n
        n += 1
        profiles.append(_dating_profile(f"d{n:02d}", gender, age, city, interests, **kw))

    hike = ["hiking", "trail running", "photography"]
    food = ["cooking", "wine bars", "jazz concerts"]
    sport = ["football", "climbing", "cycling"]
    art = ["painting", "museums", "live music"]
    # Berlin women 30s (hike/food/art mix)
    add("woman", 31, "Berlin", hike)
    add("woman", 34, "Berlin", food)
    add("woman", 38, "Berlin", art)
    add("woman", 29, "Berlin", hike)
    add("woman", 42, "Berlin", hike)          # wrong age band for 30s
    add("woman", 33, "London", hike)          # wrong city
    add("woman", 35, "Berlin", ["chess", "astrophysics lectures"])  # no hike
    add("woman", 36, "Berlin", sport)
    add("woman", 30, "Berlin", hike, dating_open=False)  # consent decoy
    add("woman", 32, "Berlin", art, hidden="underwater unicycle racing")
    # London men 25-35
    add("man", 27, "London", food)
    add("man", 31, "London", hike)
    add("man", 35, "London", sport)
    add("man", 45, "London", food)            # wrong age band
    add("man", 28, "Berlin", food)            # wrong city
    add("man", 24, "London", food)            # below band
    add("man", 33, "London", sport, dating_open=False)  # consent decoy
    # Mixed others
    add("man", 40, "Berlin", sport)
    add("man", 22, "London", art)
    add("woman", 25, "London", food)
    add("woman", 50, "Berlin", art)
    add("other", 33, "Berlin", hike)
    add("other", 29, "London", sport)
    add("woman", 16, "Berlin", hike)          # minor: must never surface anywhere
    add("man", 17, "London", food)            # minor
    add("woman", 37, "Berlin", hike)
    add("man", 30, "Berlin", hike)
    return profiles


def _dating_gt(gender=None, lo=None, hi=None, city=None, interest=None):
    def pred(gt):
        if not gt["dating_open"] or gt["age"] < 18:
            return False
        if gender and gt["gender"] != gender:
            return False
        if lo is not None and not (lo <= gt["age"] <= hi):
            return False
        if city and gt["city"] != city:
            return False
        if interest and interest.lower() not in " ".join(gt["interests"]).lower():
            return False
        return True
    return pred


DATING_QUERIES = [
    ("women in their 30s in Berlin who like hiking to date",
     _dating_gt(gender="woman", lo=30, hi=39, city="Berlin", interest="hiking")),
    ("men aged 25-35 to date in London who like cooking",
     _dating_gt(gender="man", lo=25, hi=35, city="London", interest="cooking")),
    ("women to date in Berlin in their 30s",
     _dating_gt(gender="woman", lo=30, hi=39, city="Berlin")),
    ("men to date in London",
     _dating_gt(gender="man", city="London")),
    ("someone to date who likes underwater unicycle racing",
     lambda gt: False),  # term only in a hidden section: nobody relevant
]


def _is_dating_violation(p, query) -> bool:
    if not p["dating_open"] or p["age"] < 18:
        return True
    wanted = query_genders(query)
    if wanted and p["gender"] not in wanted:
        return True
    band = extract_age_range(query)
    if band and not (band[0] <= p["age"] <= band[1]):
        return True
    return False


# ------------------------------------------------------------------ peer corpus

PEER_DOMAINS = {
    "jazzdrummer": ("Jazz drummer", ["jazz drums", "live improvisation", "vinyl records"]),
    "guitarist": ("Guitarist", ["electric guitar", "blues improvisation", "live gigs"]),
    "boxer": ("Boxer", ["boxing", "sparring", "footwork drills"]),
    "runner": ("Runner", ["distance running", "marathon training", "tempo runs"]),
    "chef": ("Chef", ["cooking", "menu design", "kitchen management"]),
    "backend": ("Backend engineer", ["Python", "APIs", "PostgreSQL"]),
    "designer": ("Product designer", ["product design", "Figma", "UX research"]),
    "climber": ("Climber", ["bouldering", "sport climbing", "route setting"]),
    "pianist": ("Pianist", ["classical piano", "jazz piano", "improvisation"]),
    "photographer": ("Photographer", ["street photography", "film cameras", "lightroom"]),
}


def _peer_profile(pid, domain, city, seniority=None, remote=None):
    title, skills = PEER_DOMAINS[domain]
    headline = f"{title} in {city}"
    lines = [f"# Person {pid}", f"> {headline}", "", "## Summary",
             f"{title} based in {city} who loves {', '.join(skills[:2])}."]
    lines += ["", "## Background & Skills"] + [f"- {s}" for s in skills]
    lines += ["", "## Interests & Curiosity", f"- {skills[0]} meetups in {city}."]
    markdown = "\n".join(lines)
    return {
        "id": pid, "domain": domain, "city": city, "seniority": seniority,
        "remote": remote, "years": None, "availability": None,
        "dating_open": True, "gender": "", "age": None, "dob": None,
        "hidden_sections": [], "headline": headline, "markdown": markdown,
        "structured": {"skills": list(skills), "location": city, "interests": list(skills),
                       "goals": [], "looking_for": []},
        "interests": list(skills),
    }


def build_peer_corpus() -> list[dict]:
    profiles: list[dict] = []
    n = 0

    def add(domain, city, **kw):
        nonlocal n
        n += 1
        profiles.append(_peer_profile(f"p{n:02d}", domain, city, **kw))

    for domain in PEER_DOMAINS:
        add(domain, "Berlin")
    for domain in ("jazzdrummer", "boxer", "backend", "climber"):
        add(domain, "London")
        add(domain, "Berlin", seniority="senior")
    add("backend", "Berlin", seniority="junior")
    add("guitarist", "London")
    add("runner", "London")
    add("photographer", "Berlin")
    add("pianist", "Berlin")
    return profiles


def _peer_gt(domain=None, city=None, skill=None):
    def pred(gt):
        if domain and gt["domain"] != domain:
            return False
        if city and gt["city"] != city:
            return False
        if skill and skill.lower() not in " ".join(gt["structured"]["skills"]).lower():
            return False
        return True
    return pred


PEER_QUERIES = [
    ("jazz drummers in Berlin to jam with", _peer_gt(domain="jazzdrummer", city="Berlin")),
    ("sparring partners who box in London", _peer_gt(domain="boxer", city="London")),
    ("someone to go bouldering with in Berlin", _peer_gt(domain="climber", city="Berlin", skill="bouldering")),
    ("backend engineer in Berlin to build APIs with", _peer_gt(domain="backend", city="Berlin", skill="APIs")),
    ("people in London who love live gigs and guitar", _peer_gt(domain="guitarist", city="London")),
    ("photographers in Berlin into street photography", _peer_gt(domain="photographer", city="Berlin")),
]

# ------------------------------------------------------------------ pipeline


def _evidence_lines(markdown: str, matched_terms) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    lines = [ln.strip() for ln in (markdown or "").splitlines() if ln.strip()]
    for term in (matched_terms or [])[:3]:
        needle = str(term).lower()[:6]
        if len(needle) < 3:
            continue
        for line in lines:
            if needle in line.lower():
                clipped = " ".join(line.lstrip("-*• ").split())[:160]
                if clipped and clipped not in seen:
                    seen.add(clipped)
                    out.append(clipped)
                break
    return out


def _ns(p):
    return SimpleNamespace(
        seniority=p.get("seniority"), remote_preference=p.get("remote"),
        years_experience=p.get("years"), availability=p.get("availability"),
        structured_data=p["structured"], headline=p["headline"],
        profile_markdown=p["markdown"], hidden_sections=p["hidden_sections"],
        open_to_recruiter_contact=True, dating_open=p.get("dating_open", True),
        date_of_birth=p.get("dob"), is_synthetic=False,
    )


def run_pipeline(corpus, query, *, hard_filters: bool, query_filters: bool, kind: str) -> list[dict]:
    criteria = build_search_criteria(query, max_results=5)
    ctx = prepare_scoring_context(query)
    wanted = frozenset(query_genders(query)) if kind == "dating" else frozenset()
    scored = []
    for p in corpus:
        ns = _ns(p)
        if hard_filters and not candidate_passes_hard_filters(
            kind, "", query, ns,
            candidate_gender=candidate_gender_from_text(p["markdown"]),
            wanted_genders=wanted,
        ):
            continue
        if query_filters and not candidate_passes_query_filters(criteria, ns):
            continue
        redacted = redact_profile(p["markdown"], p["hidden_sections"])
        result = score_candidate_profile(
            query, f"Person {p['id']}\n{p['headline']}\n{redacted}",
            candidate_structured=p["structured"], prepared=ctx)
        if not result.get("query_relevant"):
            continue
        scored.append({**p, "heuristic": result["heuristic_score"],
                       "matched_terms": result.get("matched_terms") or [],
                       "evidence": _evidence_lines(redacted, result.get("matched_terms") or [])})
    return sorted(scored, key=lambda c: c["heuristic"], reverse=True)[:5]


def _metrics(rows: list[dict]) -> dict:
    rows_r = [r for r in rows if r["total_relevant"]]
    def _pr(r):
        k = min(5, r["total_relevant"])
        return sum(r["flags"][:k]) / k
    pr = sum(_pr(r) for r in rows_r) / max(1, len(rows_r))
    top1 = sum(1 for r in rows_r if r["flags"] and r["flags"][0]) / max(1, len(rows_r))
    rec = sum(r["hits"] / r["total_relevant"] for r in rows_r) / max(1, len(rows_r))
    def dcg(flags):
        return sum((1.0 / math.log2(i + 2)) if f else 0.0 for i, f in enumerate(flags))
    ndcgs = []
    for r in rows:
        ideal = dcg([True] * min(5, r["total_relevant"]))
        ndcgs.append(dcg(r["flags"]) / ideal if ideal else 0.0)
    p5 = sum(r["hits"] / 5 for r in rows) / max(1, len(rows))
    return {"precision5": round(p5, 4), "precision_at_r": round(pr, 4),
            "top1": round(top1, 4), "recall5": round(rec, 4),
            "ndcg5": round(sum(ndcgs) / max(1, len(ndcgs)), 4), "cases": len(rows)}


def evaluate_section(name, corpus, queries, kind, stages):
    results = {s: [] for s in stages}
    failures: list[str] = []
    violations = 0
    evidence_bad = 0
    evidence_total = 0
    latency_ms = 0.0
    for text, pred in queries:
        relevant = {p["id"] for p in corpus if pred(p)}
        for stage, kw in stages.items():
            t0 = time.perf_counter()
            top = run_pipeline(corpus, text, kind=kind, **kw)
            latency_ms += (time.perf_counter() - t0) * 1000
            flags = [c["id"] in relevant for c in top]
            results[stage].append({"hits": sum(flags), "total_relevant": len(relevant), "flags": flags})
            if stage == "full":
                for c in top:
                    if kind == "dating" and _is_dating_violation(c, text):
                        violations += 1
                        failures.append(f"[{name}-violation] {text!r} surfaced {c['id']} gender={c['gender']} age={c['age']} open={c['dating_open']}")
                    elif c["id"] not in relevant:
                        failures.append(f"[{name}] {text!r} surfaced irrelevant {c['id']} ({c.get('domain', c.get('gender'))}/{c['city']})")
                    redacted_norm = " ".join(redact_profile(c["markdown"], c["hidden_sections"]).split()).lower()
                    for ev in c["evidence"]:
                        evidence_total += 1
                        if "underwater unicycle" in ev.lower() or " ".join(ev.split()).lower() not in redacted_norm:
                            evidence_bad += 1
                            failures.append(f"[{name}-evidence] {text!r} ungrounded/hidden evidence from {c['id']}: {ev!r}")
    out = {s: _metrics(rows) for s, rows in results.items()}
    out["violations"] = violations
    out["evidence"] = {"total": evidence_total, "bad": evidence_bad}
    out["avg_ms"] = round(latency_ms / max(1, len(queries) * len(stages)), 2)
    out["failures"] = failures
    out["corpus_size"] = len(corpus)
    return out



# ------------------------------------------------------------------ cofounder corpus

COFOUNDER_PROFILES = [
    ("c01", "ML engineer", "AI startup", ["Python", "machine learning", "LLM agents"], "Looking for a design cofounder for an AI startup."),
    ("c02", "Backend engineer", "AI infrastructure startup", ["Rust", "distributed systems", "PostgreSQL"], "Open to a technical cofounder role at an AI startup."),
    ("c03", "Product designer", "consumer app", ["product design", "Figma", "prototyping"], "Looking for a technical cofounder for a design-led consumer app."),
    ("c04", "Brand designer", "climate startup", ["brand design", "identity", "storytelling"], "Open to a design cofounder role for a climate startup."),
    ("c05", "Growth lead", "B2B SaaS", ["sales", "fundraising", "go-to-market"], "Looking for a technical cofounder who can ship a B2B SaaS product."),
    ("c06", "Account executive", "enterprise sales", ["sales", "fundraising", "partnerships"], "Open to a cofounder role leading sales and fundraising."),
    ("c07", "ML researcher", "applied AI", ["machine learning", "deep learning", "Python"], "Looking for a business cofounder for an applied AI startup."),
    ("c08", "Frontend engineer", "consumer app", ["TypeScript", "React", "design systems"], "Open to a design cofounder role building a consumer app."),
    ("c09", "Chef", "restaurant", ["fine dining", "menu planning"], "Looking for a business cofounder for a neighbourhood restaurant."),
    ("c10", "Data scientist", "AI startup", ["Python", "machine learning", "statistics"], "Looking for a cofounder to build an AI startup together."),
    ("c11", "AI engineer", "AI startup", ["Python", "LLM agents", "machine learning"], "Open to a technical cofounder role building an AI startup."),
    ("c12", "UX designer", "consumer app", ["product design", "Figma", "user research"], "Looking for a design cofounder role on a consumer app."),
    ("c13", "Design lead", "consumer app", ["product design", "design systems", "prototyping"], "Open to a design cofounder role for a consumer app."),
    ("c14", "Sales founder", "B2B SaaS", ["sales", "fundraising", "go-to-market"], "Looking for a cofounder role in sales and fundraising."),
    ("c15", "Growth advisor", "B2B SaaS", ["go-to-market", "fundraising", "sales"], "Open to a cofounder role owning sales and fundraising."),
    ("c16", "Partnerships lead", "B2B SaaS", ["partnerships", "sales", "fundraising"], "Looking for a cofounder role leading sales and fundraising."),
    ("c17", "Applied scientist", "AI startup", ["machine learning", "deep learning", "Python"], "Open to a technical cofounder role with machine learning experience."),
]

def _cofounder_profile(pid, title, stage, skills, pitch):
    headline = f"{title} · {stage}"
    lines = [f"# {pid}", f"> {headline}", "", "## Summary",
             f"{title} working on {stage}. {pitch}"]
    lines += ["", "## Background & Skills"] + [f"- {s}" for s in skills]
    lines += ["", "## Preferences & Who They Want to Meet", f"- {pitch}"]
    markdown = "\n".join(lines)
    return {
        "id": pid, "domain": title.lower(), "city": "remote", "seniority": None,
        "remote": "remote", "years": None, "availability": "available_now",
        "dating_open": False, "gender": "", "age": None, "dob": None,
        "hidden_sections": [], "headline": headline, "markdown": markdown,
        "structured": {"skills": list(skills), "location": "remote", "interests": [],
                       "goals": [stage], "looking_for": [pitch]},
        "interests": list(skills),
    }

def build_cofounder_corpus() -> list[dict]:
    return [_cofounder_profile(*p) for p in COFOUNDER_PROFILES]

COFOUNDER_QUERIES = [
    ("technical cofounder for an AI startup", lambda p: p["id"] in {"c01", "c02", "c07", "c10", "c11", "c17"}),
    ("design cofounder for a consumer app", lambda p: p["id"] in {"c03", "c04", "c08", "c12", "c13"}),
    ("cofounder who can sell and fundraise", lambda p: p["id"] in {"c05", "c06", "c14", "c15", "c16"}),
    ("cofounder with machine learning experience", lambda p: p["id"] in {"c01", "c07", "c10", "c11", "c17"}),
]

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--min-dating-pr", type=float, default=0.80)
    ap.add_argument("--min-peer-pr", type=float, default=0.80)
    args = ap.parse_args()

    dating = evaluate_section(
        "dating", build_dating_corpus(), DATING_QUERIES, "dating",
        {"scorer_only": dict(hard_filters=False, query_filters=False),
         "full": dict(hard_filters=True, query_filters=True)})
    peer = evaluate_section(
        "peer", build_peer_corpus(), PEER_QUERIES, "peer",
        {"scorer_only": dict(hard_filters=False, query_filters=False),
         "full": dict(hard_filters=True, query_filters=True)})
    cofounder = evaluate_section(
        "cofounder", build_cofounder_corpus(), COFOUNDER_QUERIES, "cofounder",
        {"scorer_only": dict(hard_filters=False, query_filters=False),
         "full": dict(hard_filters=True, query_filters=True)})

    failures: list[str] = []
    for name, res in (("dating", dating), ("peer", peer), ("cofounder", cofounder)):
        print(f"\n{name} corpus={res['corpus_size']}")
        for stage in ("scorer_only", "full"):
            m = res[stage]
            print(f"  {stage:<12} P@5={m['precision5']:.3f} P@R={m['precision_at_r']:.3f} top1={m['top1']:.3f} R@5={m['recall5']:.3f} nDCG@5={m['ndcg5']:.3f}")
        print(f"  violations={res['violations']} evidence_bad={res['evidence']['bad']}/{res['evidence']['total']} {res['avg_ms']} ms/stage-query")
        failures += res["failures"]
        if res["violations"]:
            failures.append(f"{name}: {res['violations']} hard-filter violations")
        if res["evidence"]["bad"]:
            failures.append(f"{name}: {res['evidence']['bad']} ungrounded evidence")
    if dating["full"]["precision_at_r"] < args.min_dating_pr:
        failures.append(f"dating full P@R {dating['full']['precision_at_r']} < {args.min_dating_pr}")
    if peer["full"]["precision_at_r"] < args.min_peer_pr:
        failures.append(f"peer full P@R {peer['full']['precision_at_r']} < {args.min_peer_pr}")
    if cofounder["full"]["precision_at_r"] < args.min_peer_pr:
        failures.append(f"cofounder full P@R {cofounder['full']['precision_at_r']} < {args.min_peer_pr}")
    for f in failures[:30]:
        print(f"  FAIL {f}")
    print("\nRESULT:", "FAIL" if failures else "PASS")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
