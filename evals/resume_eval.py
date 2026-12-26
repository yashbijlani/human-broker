"""Local-only resume pipeline eval: real CVs -> deterministic extraction -> ranking sanity.

NEVER run in CI and never point at production data: the corpus is real people's
resumes. Everything here is deterministic (no LLM calls, no network beyond
local file reads), so no resume text leaves the machine. Test users are never
created; this mirrors evals/hiring_eval.py stages in-memory.

Usage:
  python evals/resume_eval.py --corpus "/path/to/ALL_CVS" [--n 300] [--seed 42]
Prints fill rates by format plus top-5 per query with evidence snippets for
eyeball precision checks. Pass --json-out to save aggregate metrics + doc
indices (no resume text) for before/after comparison.
"""

import argparse
import json
import random
import re
import subprocess
import sys
import tempfile
import zipfile
from collections import defaultdict
from pathlib import Path
from types import SimpleNamespace
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps" / "api"))

from app.agent.intents import candidate_passes_query_filters  # noqa: E402
from app.agent.text import (  # noqa: E402
    build_search_criteria,
    extract_resume_facts,
    prepare_scoring_context,
    score_candidate_profile,
)

QUERIES = [
    "senior software engineers with 5+ years of experience",
    "backend developers with Python experience for hiring",
    "frontend developers who know React and TypeScript",
    "data analysts with SQL experience",
    "machine learning engineers with Python",
    "DevOps engineers with Kubernetes and AWS experience",
    "product designers with Figma experience",
    "marketing managers with digital marketing experience",
    "sales executives with B2B sales experience",
    "accountants with finance and taxation experience",
    "senior managers with 8+ years of experience",
    "HR recruiters with hiring experience",
]

FORMAT_CAPS = {"pdf": 150, "docx": 75, "doc": 60, "rtf": 15}


def _xml_text(xml_bytes: bytes, tag_suffix: str) -> str:
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError:
        return ""
    parts: list[str] = []
    for el in root.iter():
        if el.tag.endswith(tag_suffix) and el.text:
            parts.append(el.text)
    return " ".join(parts)


def extract_docx(path: Path) -> str:
    with zipfile.ZipFile(path) as zf:
        try:
            data = zf.read("word/document.xml")
        except KeyError:
            return ""
    root = ET.fromstring(data)
    paras: list[str] = []
    for p in root.iter():
        if p.tag.endswith("}p"):
            texts = [t.text for t in p.iter() if t.tag.endswith("}t") and t.text]
            if texts:
                paras.append("".join(texts))
    return "\n".join(paras)


def extract_odt(path: Path) -> str:
    with zipfile.ZipFile(path) as zf:
        data = zf.read("content.xml")
    return _xml_text(data, "p")


def extract_rtf(path: Path) -> str:
    raw = path.read_bytes().decode("utf-8", errors="ignore")
    # Drop destination groups (font/color tables, stylesheets, pictures) by brace depth;
    # otherwise font names leak into the text and pollute keyword extraction.
    cleaned: list[str] = []
    i = 0
    destinations = ("fonttbl", "colortbl", "stylesheet", "info", "pict", "header", "footer")
    while i < len(raw):
        if raw[i] == "{":
            head = raw[i : i + 24].lower()
            if any(f"\\{d}" in head or f"{{\\*\\{d}" in head for d in destinations):
                depth = 0
                while i < len(raw):
                    if raw[i] == "{":
                        depth += 1
                    elif raw[i] == "}":
                        depth -= 1
                        if depth == 0:
                            i += 1
                            break
                    i += 1
                cleaned.append(" ")
                continue
        cleaned.append(raw[i])
        i += 1
    raw = "".join(cleaned)
    raw = re.sub(r"\\'([0-9a-f]{2})", " ", raw)
    raw = re.sub(r"\\[a-zA-Z]+-?\d*\s?", " ", raw)
    raw = re.sub(r"[{}]", " ", raw)
    return re.sub(r"\s+", " ", raw).strip()


def extract_pdf(path: Path) -> str:
    try:
        out = subprocess.run(
            ["pdftotext", "-layout", str(path), "-"],
            capture_output=True, text=True, timeout=30,
        )
        return out.stdout or ""
    except Exception:  # noqa: BLE001
        return ""


def convert_docs(paths: list[Path], outdir: Path) -> dict[str, str]:
    """Batch-convert legacy .doc via headless LibreOffice."""
    texts: dict[str, str] = {}
    if not paths:
        return texts
    try:
        subprocess.run(
            ["soffice", "--headless", "--convert-to", "txt", "--outdir", str(outdir),
             *[str(p) for p in paths]],
            capture_output=True, timeout=600,
        )
    except Exception:  # noqa: BLE001
        return texts
    for p in paths:
        txt = outdir / (p.stem + ".txt")
        if txt.exists():
            texts[str(p)] = txt.read_text(errors="ignore")
    return texts


def extract(path: Path, doc_texts: dict[str, str]) -> str:
    ext = path.suffix.lower().lstrip(".")
    try:
        if ext == "pdf":
            return extract_pdf(path)
        if ext in {"docx", "docm"}:
            return extract_docx(path)
        if ext == "odt":
            return extract_odt(path)
        if ext == "doc":
            return doc_texts.get(str(path), "")
        if ext == "rtf":
            return extract_rtf(path)
        if ext == "csv":
            return path.read_text(errors="ignore")[:20000]
    except Exception:  # noqa: BLE001
        return ""
    return ""


def sample_corpus(corpus: Path, n: int, seed: int) -> list[Path]:
    rng = random.Random(seed)
    by_fmt: dict[str, list[Path]] = defaultdict(list)
    for p in corpus.iterdir():
        if p.is_file():
            by_fmt[p.suffix.lower().lstrip(".")].append(p)
    picked: list[Path] = []
    total = sum(len(v) for v in by_fmt.values()) or 1
    for fmt, files in sorted(by_fmt.items()):
        if fmt in FORMAT_CAPS:
            quota = min(FORMAT_CAPS[fmt], len(files))
        else:
            quota = min(len(files), max(1, round(n * len(files) / total)))
        rng.shuffle(files)
        picked.extend(files[:quota])
    rng.shuffle(picked)
    return picked[:n] if len(picked) > n else picked


def candidate_from_text(idx: int, fmt: str, text: str) -> dict:
    facts = extract_resume_facts(text)
    first_lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    headline = " ".join(first_lines[:2])[:120]
    profile = SimpleNamespace(
        seniority=facts.get("seniority"),
        remote_preference=facts.get("remote_preference"),
        availability=facts.get("availability"),
        years_experience=facts.get("years_experience"),
        headline=headline,
        profile_markdown=text[:30000],
        structured_data={"skills": facts.get("skills", []), "location": facts.get("location", "")},
    )
    return {"idx": idx, "fmt": fmt, "facts": facts, "profile": profile, "text": text[:30000]}


def evidence_lines(markdown: str, terms) -> list[str]:
    out: list[str] = []
    for term in (terms or [])[:3]:
        needle = str(term).lower()[:6]
        for line in markdown.splitlines():
            if needle and needle in line.lower():
                clipped = re.sub(r"\s+", " ", line).strip()[:160]
                if clipped and clipped not in out:
                    out.append(clipped)
                break
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--corpus", required=True)
    ap.add_argument("--n", type=int, default=300)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--json-out", default="")
    args = ap.parse_args()

    corpus = Path(args.corpus)
    files = sample_corpus(corpus, args.n, args.seed)
    doc_paths = [p for p in files if p.suffix.lower() == ".doc"]
    with tempfile.TemporaryDirectory() as td:
        doc_texts = convert_docs(doc_paths, Path(td))

    candidates: list[dict] = []
    fmt_stats: dict[str, dict] = defaultdict(lambda: {"n": 0, "extracted": 0})
    for i, p in enumerate(files):
        fmt = p.suffix.lower().lstrip(".")
        text = extract(p, doc_texts)
        fmt_stats[fmt]["n"] += 1
        if len(text.strip()) >= 200:
            fmt_stats[fmt]["extracted"] += 1
            candidates.append(candidate_from_text(i, fmt, text))

    print(f"sampled={len(files)} extracted_ok={len(candidates)}")
    for fmt in sorted(fmt_stats):
        s = fmt_stats[fmt]
        print(f"  {fmt}: {s['extracted']}/{s['n']} extracted")

    fields = ["seniority", "years_experience", "remote_preference", "availability",
              "location", "primary_role", "comp_expectation", "work_authorization"]
    fill: dict[str, int] = {f: 0 for f in fields}
    fill["skills>=3"] = 0
    fill["skills>=8"] = 0
    yrs: list[int] = []
    for c in candidates:
        f = c["facts"]
        for field in fields:
            if f.get(field):
                fill[field] += 1
        if len(f.get("skills", [])) >= 3:
            fill["skills>=3"] += 1
        if len(f.get("skills", [])) >= 8:
            fill["skills>=8"] += 1
        if isinstance(f.get("years_experience"), int):
            yrs.append(f["years_experience"])
    n = max(1, len(candidates))
    print("\nfill rates:")
    for k, v in fill.items():
        print(f"  {k}: {v/n:.1%}")
    if yrs:
        yrs_sorted = sorted(yrs)
        print(f"  years median={yrs_sorted[len(yrs)//2]} max={yrs_sorted[-1]}")

    results: dict = {"sampled": len(files), "by_format": dict(fmt_stats),
                     "fill": {k: round(v / n, 4) for k, v in fill.items()}, "queries": {}}
    print("\nquery top-5 (evidence snippets for eyeball precision):")
    for qtext in QUERIES:
        criteria = build_search_criteria(qtext)
        query_text = " ".join([criteria.intent_summary, *criteria.keywords,
                                *criteria.desired_skills, *criteria.desired_interests,
                                *criteria.desired_goals]).strip()
        ctx = prepare_scoring_context(query_text)
        scored: list[dict] = []
        for c in candidates:
            prof = c["profile"]
            if not candidate_passes_query_filters(criteria, prof):
                continue
            sc = score_candidate_profile(
                query_text, f"{prof.headline}\n{prof.profile_markdown}",
                candidate_structured=prof.structured_data, prepared=ctx)
            if not sc.get("query_relevant"):
                continue
            scored.append({"idx": c["idx"], "fmt": c["fmt"], "score": sc["heuristic_score"],
                           "terms": sc["matched_terms"][:5],
                           "evidence": evidence_lines(prof.profile_markdown, sc["matched_terms"]),
                           "seniority": prof.seniority, "years": prof.years_experience,
                           "skills_top": (prof.structured_data.get("skills") or [])[:6]})
        scored.sort(key=lambda r: -r["score"])
        top = scored[:5]
        results["queries"][qtext] = {
            "criteria": {"seniority": criteria.seniority, "remote": criteria.remote,
                         "min_years": criteria.min_years, "location": criteria.location,
                         "kind": criteria.intent_kind, "direction": criteria.hiring_direction},
            "relevant_total": len(scored), "top5_idx": [r["idx"] for r in top],
            "top5_scores": [r["score"] for r in top],
        }
        print(f"\nQ: {qtext}")
        print(f"   parsed: seniority={criteria.seniority!r} remote={criteria.remote!r} "
              f"min_years={criteria.min_years} loc={criteria.location!r} "
              f"kind={criteria.intent_kind}/{criteria.hiring_direction} relevant={len(scored)}")
        for r in top:
            print(f"   #{r['idx']} ({r['fmt']}) score={r['score']} sen={r['seniority']} yrs={r['years']} skills={r['skills_top']}")
            for ev in r["evidence"][:2]:
                print(f"      | {ev}")

    if args.json_out:
        Path(args.json_out).write_text(json.dumps(results, indent=2))
        print(f"\nwrote {args.json_out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
