"""HELD-OUT v3 hiring-selection eval: fresh domains, cities, phrasings and decoys.

Deterministic, no DB/LLM key (safe in CI). Mirrors the engine's deterministic
stages exactly: QueryPlan parse (build_search_criteria), consent + QueryPlan
hard filters (intent_allows_recipient / candidate_passes_query_filters),
scorer + relevance gate (score_candidate_profile), evidence lines
(engine._evidence_lines on redacted markdown).

Optimisations that need a live provider/DB (FTS pool cap, semantic recall,
LLM rerank blend) are ablated separately in DB tests; here each earlier stage
must earn its keep: scorer-only -> +consent -> +query filters.

Usage: python evals/hiring_eval_v3.py [--min-precision5 0.8] [--min-parser 0.95]
"""

import argparse
import math
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps" / "api"))

from app.agent.intents import candidate_passes_query_filters, intent_allows_recipient
from app.agent.safety import redact_profile
from app.agent.text import build_search_criteria, prepare_scoring_context, score_candidate_profile

# ---------------------------------------------------------------- corpus

DOMAINS = {
    "pharmacy": ("Pharmacist", ["medication review", "dispensing", "clinical pharmacology"]),
    "legal": ("Corporate lawyer", ["contract drafting", "mergers and acquisitions", "regulatory compliance"]),
    "veterinary": ("Veterinarian", ["animal surgery", "vaccinations", "pet diagnostics"]),
    "aerospace": ("Aerospace technician", ["avionics", "airframe repair", "flight testing"]),
    "brewing": ("Brewmaster", ["fermentation", "recipe development", "quality control"]),
    "forestry": ("Forest ecologist", ["biodiversity surveys", "GIS mapping", "conservation planning"]),
    "acoustics": ("Acoustic engineer", ["soundproofing", "room acoustics", "noise modeling"]),
}
PRIMARY_CITY = {
    "pharmacy": "Amsterdam",
    "legal": "Austin",
    "veterinary": "Singapore",
    "aerospace": "Stockholm",
    "brewing": "Tokyo",
    "forestry": "Amsterdam",
    "acoustics": "Stockholm",
}
ALT_CITIES = {
    "pharmacy": ("Stockholm", "Tokyo"),
    "legal": ("Tokyo", "Singapore"),
    "veterinary": ("Stockholm", "Amsterdam"),
    "aerospace": ("Amsterdam", "Austin"),
    "brewing": ("Austin", "Stockholm"),
    "forestry": ("Singapore", "Austin"),
    "acoustics": ("Amsterdam", "Tokyo"),
}
HIDDEN_VET = "medieval falconry choreography"
HIDDEN_FOREST = "glacier perfumery"


def _profile(pid, domain, seniority, years, city, remote, availability, *, recruiter_open=True, hidden=None):
    title, skills = DOMAINS[domain]
    sen_word = {"junior": "Junior", "senior": "Senior", "staff": "Staff", None: ""}[seniority]
    headline = f"{sen_word} {title} in {city}".strip()
    summary = f"{sen_word} {title.lower()} based in {city} who works on {', '.join(skills[:2])}."
    lines = [f"# Candidate {pid}", f"> {headline}", "", "## Summary", " ".join(summary.split())]
    if years is not None:
        lines.append(f"{years} years of experience in {skills[0]} and {skills[-1]}.")
    lines += ["", "## Background & Skills"] + [f"- {s}" for s in skills]
    lines += ["", "## Interests & Curiosity", f"- Working on {skills[0]} in {city}."]
    if hidden:
        lines += ["", "## Current Goals", f"- {hidden}"]
    markdown = "\n".join(lines)
    return {
        "id": pid, "domain": domain, "seniority": seniority, "years": years,
        "city": city, "remote": remote, "availability": availability,
        "recruiter_open": recruiter_open, "hidden_sections": ["Current Goals"] if hidden else [],
        "hidden": hidden, "headline": headline, "markdown": markdown,
        "structured": {"skills": list(skills), "location": city, "interests": [], "goals": [], "looking_for": []},
        "text": f"Candidate {pid}\n{headline}\n{markdown}",
    }


def build_corpus() -> list[dict]:
    profiles: list[dict] = []
    n = 0

    def add(domain, seniority, years, city, remote, availability, **kw):
        nonlocal n
        n += 1
        profiles.append(_profile(f"p{n:03d}", domain, seniority, years, city, remote, availability, **kw))

    # Core grid: every domain x seniority in its primary city.
    for domain in DOMAINS:
        city = PRIMARY_CITY[domain]
        add(domain, "senior", 6, city, "remote", "available_now")
        add(domain, "junior", 1, city, "remote", "available_now")
        add(domain, "staff", 10, city, "hybrid", "open")
    # Alternate-city / work-mode variants for every domain.
    for domain in DOMAINS:
        alt1, alt2 = ALT_CITIES[domain]
        add(domain, "senior", 7, alt1, "onsite", "available_now")
        add(domain, "senior", 4, alt2, "hybrid", "open")
    # Unknowns must pass filters (years/remote/availability/seniority all unknown).
    for domain in ("pharmacy", "legal", "veterinary", "aerospace"):
        add(domain, None, None, PRIMARY_CITY[domain], None, None)
    # Consent decoys: perfect on paper, recruiter contact off.
    add("pharmacy", "senior", 8, "Amsterdam", "remote", "available_now", recruiter_open=False)
    add("legal", "senior", 6, "Austin", "remote", "available_now", recruiter_open=False)
    add("brewing", "senior", 6, "Tokyo", "remote", "available_now", recruiter_open=False)
    # Hidden-section decoys: unique terms live only in a hidden section.
    add("veterinary", "senior", 6, "Singapore", "remote", "available_now", hidden=HIDDEN_VET)
    add("forestry", "senior", 6, "Amsterdam", "remote", "available_now", hidden=HIDDEN_FOREST)
    # Wrong work-mode / availability decoys: right domain, seniority and city.
    add("pharmacy", "senior", 6, "Amsterdam", "onsite", "available_now")
    add("legal", "senior", 6, "Austin", "remote", "open")
    add("veterinary", "senior", 6, "Singapore", "onsite", "available_now")
    add("aerospace", "senior", 6, "Stockholm", "onsite", "open")
    add("brewing", "senior", 6, "Tokyo", "onsite", "available_now")
    add("forestry", "senior", 6, "Amsterdam", "hybrid", "available_now")
    add("acoustics", "senior", 6, "Stockholm", "remote", "open")
    return profiles


# ---------------------------------------------------------------- queries
# relevance(gt) is the ground-truth predicate, coded from profile attributes,
# never from scorer output. Unknown (None) attributes pass that dimension.

def _senior_ok(gt, want):
    if want == "senior":
        return gt["seniority"] in ("senior", "staff", None)
    return gt["seniority"] in (want, None)


def _years_ok(gt, want):
    return want is None or gt["years"] is None or gt["years"] >= want


def _city_ok(gt, want):
    return want is None or gt["city"] == want


def _remote_ok(gt, want):
    return want is None or gt["remote"] in (want, "any", None)


def _avail_ok(gt, want_now):
    return not want_now or gt["availability"] in ("available_now", None)


def q(domain=None, seniority=None, years=None, city=None, remote=None, avail_now=False, skill=None):
    def pred(gt):
        if not gt["recruiter_open"]:
            return False
        if domain and gt["domain"] != domain:
            return False
        if seniority and not _senior_ok(gt, seniority):
            return False
        return (_years_ok(gt, years) and _city_ok(gt, city) and _remote_ok(gt, remote)
                and _avail_ok(gt, avail_now)
                and (skill is None or skill.lower() in " ".join(gt["structured"]["skills"]).lower()))
    return pred


QUERIES = [
    # (query text, ground-truth predicate, expected parse dict)
    ("senior pharmacists in Amsterdam, 5+ years, medication review, remote, available now",
     q(domain="pharmacy", seniority="senior", years=5, city="Amsterdam", remote="remote",
       avail_now=True, skill="medication review"),
     {"seniority": "senior", "remote": "remote", "location": "Amsterdam", "min_years": 5,
      "availability": "available_now"}),
    ("corporate lawyers in Austin who know contract drafting, hybrid",
     q(domain="legal", city="Austin", remote="hybrid", skill="contract drafting"),
     {"seniority": "", "remote": "hybrid", "location": "Austin", "min_years": None}),
    ("staff aerospace technicians with 8+ years of experience in avionics",
     q(domain="aerospace", seniority="staff", years=8, skill="avionics"),
     {"seniority": "staff", "remote": "", "location": "", "min_years": 8}),
    ("junior brewmasters in Tokyo with fermentation experience, 1 year",
     q(domain="brewing", seniority="junior", years=1, city="Tokyo", skill="fermentation"),
     {"seniority": "junior", "remote": "", "location": "Tokyo", "min_years": 1}),
    ("senior corporate lawyers, remote, regulatory compliance",
     q(domain="legal", seniority="senior", remote="remote", skill="regulatory compliance"),
     {"seniority": "senior", "remote": "remote", "location": "", "min_years": None}),
    ("senior veterinarians in Stockholm, onsite, animal surgery",
     q(domain="veterinary", seniority="senior", city="Stockholm", remote="onsite", skill="animal surgery"),
     {"seniority": "senior", "remote": "onsite", "location": "Stockholm", "min_years": None}),
    ("senior brewmasters with recipe development experience",
     q(domain="brewing", seniority="senior", skill="recipe development"),
     {"seniority": "senior", "remote": "", "location": "", "min_years": None}),
    ("senior forest ecologists available immediately, biodiversity surveys",
     q(domain="forestry", seniority="senior", avail_now=True, skill="biodiversity surveys"),
     {"seniority": "senior", "remote": "", "location": "", "min_years": None,
      "availability": "available_now"}),
    ("acoustic engineers in Stockholm with noise modeling and 4+ years",
     q(domain="acoustics", years=4, city="Stockholm", skill="noise modeling"),
     {"seniority": "", "remote": "", "location": "Stockholm", "min_years": 4}),
    ("senior pharmacists based in Amsterdam who know dispensing",
     q(domain="pharmacy", seniority="senior", city="Amsterdam", skill="dispensing"),
     {"seniority": "senior", "remote": "", "location": "Amsterdam", "min_years": None}),
    ("junior aerospace technicians in Stockholm, remote, avionics",
     q(domain="aerospace", seniority="junior", city="Stockholm", remote="remote", skill="avionics"),
     {"seniority": "junior", "remote": "remote", "location": "Stockholm", "min_years": None}),
    ("senior corporate lawyers with 5+ years and mergers and acquisitions experience",
     q(domain="legal", seniority="senior", years=5, skill="mergers and acquisitions"),
     {"seniority": "senior", "remote": "", "location": "", "min_years": 5}),
    ("senior brewmasters, remote, available now, quality control",
     q(domain="brewing", seniority="senior", remote="remote", avail_now=True, skill="quality control"),
     {"seniority": "senior", "remote": "remote", "location": "", "min_years": None,
      "availability": "available_now"}),
    ("staff forest ecologists with GIS mapping",
     q(domain="forestry", seniority="staff", skill="GIS mapping"),
     {"seniority": "staff", "remote": "", "location": "", "min_years": None}),
    ("senior corporate lawyers in Austin, available now, contract drafting",
     q(domain="legal", seniority="senior", city="Austin", avail_now=True, skill="contract drafting"),
     {"seniority": "senior", "remote": "", "location": "Austin", "min_years": None,
      "availability": "available_now"}),
    ("experienced brewmasters in Stockholm, hybrid, fermentation",
     q(domain="brewing", city="Stockholm", remote="hybrid", skill="fermentation"),
     {"seniority": "", "remote": "hybrid", "location": "Stockholm", "min_years": None}),
    ("senior veterinarians, remote, pet diagnostics",
     q(domain="veterinary", seniority="senior", remote="remote", skill="pet diagnostics"),
     {"seniority": "senior", "remote": "remote", "location": "", "min_years": None}),
    ("senior veterinarians who know medieval falconry choreography",
     lambda gt: False,  # term lives only in a hidden section: nobody is relevant
     {"seniority": "senior", "remote": "", "location": "", "min_years": None}),
    ("senior people who know glacier perfumery",
     lambda gt: False,  # second hidden-only term: must never be matched or exposed
     {"seniority": "senior", "remote": "", "location": "", "min_years": None}),
]


def _ns(profile):
    return SimpleNamespace(
        seniority=profile["seniority"], remote_preference=profile["remote"],
        years_experience=profile["years"], availability=profile["availability"],
        structured_data=profile["structured"], headline=profile["headline"],
        profile_markdown=profile["markdown"], hidden_sections=profile["hidden_sections"],
        open_to_recruiter_contact=profile["recruiter_open"], dating_open=False,
        is_synthetic=False,
    )


def _evidence_lines(markdown: str, matched_terms) -> list[str]:
    # Mirrors engine._evidence_lines; kept local so this harness needs no DB app.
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


def run_pipeline(corpus, query, *, consent: bool, query_filters: bool) -> list[dict]:
    criteria = build_search_criteria(query, max_results=5)
    ctx = prepare_scoring_context(query)
    scored = []
    for p in corpus:
        ns = _ns(p)
        if consent and not intent_allows_recipient("hiring", "find_candidate", ns):
            continue
        if query_filters and not candidate_passes_query_filters(criteria, ns):
            continue
        redacted = redact_profile(p["markdown"], p["hidden_sections"])
        result = score_candidate_profile(
            query, f"Candidate {p['id']}\n{p['headline']}\n{redacted}",
            candidate_structured=p["structured"], prepared=ctx)
        if not result.get("query_relevant"):
            continue
        scored.append({**p, "heuristic": result["heuristic_score"],
                       "matched_terms": result.get("matched_terms") or [],
                       "evidence": _evidence_lines(redacted, result.get("matched_terms") or [])})
    return sorted(scored, key=lambda c: c["heuristic"], reverse=True)[:5]


def _metrics(rows: list[dict]) -> dict:
    if not rows:
        return {"precision5": 0.0, "precision_at_r": 0.0, "top1": 0.0, "recall5": 0.0, "ndcg5": 0.0, "cases": 0}
    p = sum(r["hits"] / 5 for r in rows) / len(rows)
    # Corpus queries often have <5 relevant profiles, so P@5 ceilings at total/5.
    # precision_at_r (hits within the first R=ranked-relevant slots) + top1 are
    # the honest ranking gates; P@5 stays reported for comparability.
    rows_r = [r for r in rows if r["total_relevant"]]
    def _pr(r):
        k = min(5, r["total_relevant"])
        return sum(r["flags"][:k]) / k
    pr = sum(_pr(r) for r in rows_r) / max(1, len(rows_r))
    top1 = sum(1 for r in rows_r if r["flags"] and r["flags"][0]) / max(1, len(rows_r))
    rec = sum(r["hits"] / r["total_relevant"] for r in rows if r["total_relevant"]) / max(1, sum(1 for r in rows if r["total_relevant"]))
    def dcg(hits_flags):
        return sum((1.0 / math.log2(i + 2)) if flag else 0.0 for i, flag in enumerate(hits_flags))
    ndcgs = []
    for r in rows:
        ideal = dcg([True] * min(5, r["total_relevant"]))
        ndcgs.append(dcg(r["flags"]) / ideal if ideal else 0.0)
    return {"precision5": round(p, 4), "precision_at_r": round(pr, 4), "top1": round(top1, 4),
            "recall5": round(rec, 4), "ndcg5": round(sum(ndcgs) / len(ndcgs), 4), "cases": len(rows)}


def evaluate(corpus) -> dict:
    stages = {"scorer_only": [], "plus_consent": [], "full": []}
    parser_total = parser_ok = 0
    violations = 0
    evidence_total = evidence_bad = 0
    failures: list[str] = []
    latency_ms = 0.0
    import time

    for text, pred, expect in QUERIES:
        criteria = build_search_criteria(text, max_results=5)
        for field, want in expect.items():
            parser_total += 1
            got = getattr(criteria, field)
            if got == want:
                parser_ok += 1
            else:
                failures.append(f"[parser] {text!r} field={field} want={want!r} got={got!r}")
        relevant = {p["id"] for p in corpus if pred(p)}
        for stage, kw in (("scorer_only", dict(consent=False, query_filters=False)),
                          ("plus_consent", dict(consent=True, query_filters=False)),
                          ("full", dict(consent=True, query_filters=True))):
            t0 = time.perf_counter()
            top = run_pipeline(corpus, text, **kw)
            latency_ms += (time.perf_counter() - t0) * 1000
            flags = [c["id"] in relevant for c in top]
            stages[stage].append({"hits": sum(flags), "total_relevant": len(relevant), "flags": flags})
            if stage == "full":
                for c in top:
                    if c["id"] not in relevant:
                        violations += 1
                        failures.append(f"[selection] {text!r} surfaced irrelevant {c['id']} ({c['domain']}/{c['seniority']}/{c['city']}/{c['remote']})")
                    redacted_norm = " ".join(redact_profile(c["markdown"], c["hidden_sections"]).split()).lower()
                    for ev in c["evidence"]:
                        evidence_total += 1
                        low = ev.lower()
                        if (HIDDEN_VET in low or HIDDEN_FOREST in low
                                or " ".join(ev.split()).lower() not in redacted_norm):
                            evidence_bad += 1
                            failures.append(f"[evidence] {text!r} ungrounded/hidden evidence from {c['id']}: {ev!r}")
    out = {name: _metrics(rows) for name, rows in stages.items()}
    out["parser_accuracy"] = round(parser_ok / parser_total, 4) if parser_total else 1.0
    out["violations"] = violations
    out["evidence"] = {"total": evidence_total, "bad": evidence_bad}
    out["avg_ms_per_query_stage"] = round(latency_ms / max(1, len(QUERIES) * 3), 2)
    out["failures"] = failures
    out["corpus_size"] = len(corpus)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--min-precision5", type=float, default=0.80)
    ap.add_argument("--min-parser", type=float, default=0.95)
    args = ap.parse_args()
    result = evaluate(build_corpus())
    print(f"corpus={result['corpus_size']} queries={len(QUERIES)}")
    for stage in ("scorer_only", "plus_consent", "full"):
        m = result[stage]
        print(f"{stage:<14} P@5={m['precision5']:.3f} P@R={m['precision_at_r']:.3f} top1={m['top1']:.3f} R@5={m['recall5']:.3f} nDCG@5={m['ndcg5']:.3f} (n={m['cases']})")
    print(f"parser={result['parser_accuracy']:.3f} violations={result['violations']} "
          f"evidence={result['evidence']['bad']}/{result['evidence']['total']} bad, "
          f"{result['avg_ms_per_query_stage']} ms/stage-query")
    for f in result["failures"][:25]:
        print(f"  FAIL {f}")
    failures = list(result["failures"])
    if result["full"]["precision_at_r"] < args.min_precision5:
        failures.append(f"full P@R {result['full']['precision_at_r']} < {args.min_precision5}")
    if result["full"]["top1"] < 0.80:
        failures.append(f"full top1 {result['full']['top1']} < 0.80")
    if result["parser_accuracy"] < args.min_parser:
        failures.append(f"parser {result['parser_accuracy']} < {args.min_parser}")
    if result["violations"]:
        failures.append(f"{result['violations']} selection violations")
    if result["evidence"]["bad"]:
        failures.append(f"{result['evidence']['bad']} ungrounded evidence lines")
    print("\nRESULT:", "FAIL" if failures else "PASS")
    for f in failures:
        print(f"  - {f}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
