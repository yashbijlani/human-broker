"""Deterministic text, normalization, and typed candidate-scoring helpers."""

from dataclasses import dataclass
import math
import re

from app.agent.turn_support import detect_self_update

STOPWORDS = {
    "the", "and", "for", "with", "who", "that", "this", "from", "have", "has",
    "are", "was", "were", "want", "meet", "find", "looking", "someone", "people",
    "person", "into", "about", "interested", "like", "would", "could", "can",
    "you", "your", "their", "them", "they", "what", "how", "why", "please",
    "agent", "human", "broker", "profile", "shared", "summary", "background",
    "skills", "interests", "curiosity", "current", "goals", "personality",
    "working", "style", "preferences", "member", "represented", "conversations",
    "also", "very", "really", "just", "more", "some", "other", "both", "each",
    "over", "under", "after", "before", "while", "where", "when", "been", "being",
    "work", "works", "build", "building", "builds", "care", "cares",
    "deeply", "strong", "high", "focused", "exploring", "based", "years", "year",
}

# Canonical morphological/domain equivalences so "designer" <-> "designing" <-> "design", etc.
SYNONYM_CANONICAL: dict[str, str] = {
    "design": "design",
    "designer": "design",
    "designers": "design",
    "designing": "design",
    "designed": "design",
    "ui": "interface",
    "ux": "interface",
    "interface": "interface",
    "interfaces": "interface",
    "frontend": "frontend",
    "front-end": "frontend",
    "backend": "backend",
    "back-end": "backend",
    "architect": "architecture",
    "architects": "architecture",
    "architecture": "architecture",
    "architectural": "architecture",
    "engineer": "engineering",
    "engineers": "engineering",
    "engineering": "engineering",
    "research": "research",
    "researcher": "research",
    "researchers": "research",
    "researching": "research",
    "founder": "founder",
    "founders": "founder",
    "cofounder": "founder",
    "co-founder": "founder",
    "cofounding": "founder",
    "co-founding": "founder",
    "investor": "investor",
    "investors": "investor",
    "investing": "investor",
    "investment": "investor",
    "vc": "investor",
    "angel": "investor",
    "seed": "seed",
    "seed-stage": "seed",
    "quantization": "quantization",
    "quantized": "quantization",
    "quantize": "quantization",
    "quantizing": "quantization",
    "inference": "inference",
    "inferencing": "inference",
    "compiler": "compiler",
    "compilers": "compiler",
    "compilation": "compiler",
    "distributed": "distributed",
    "distribution": "distributed",
    "database": "database",
    "databases": "database",
    "db": "database",
    "postgres": "postgres",
    "postgresql": "postgres",
    "k8s": "kubernetes",
    "kubernetes": "kubernetes",
    "gtm": "go-to-market",
    "go-to-market": "go-to-market",
    "devtools": "dev-tools",
    "dev-tools": "dev-tools",
    "biotech": "biotech",
    "biotechnology": "biotech",
    "bioinformatics": "biotech",
    "biology": "biology",
    "biological": "biology",
    "biologist": "biology",
    "biologists": "biology",
    "protein": "protein",
    "proteins": "protein",
    "robotics": "robotics",
    "robot": "robotics",
    "robots": "robotics",
    "roboticist": "robotics",
    "climate": "climate",
    "climatetech": "climate",
    "decarbonization": "climate",
    "decarbonizing": "climate",
    "energy": "energy",
    "grid": "grid",
    "security": "security",
    "cybersecurity": "security",
    "infosec": "security",
    "cryptography": "cryptography",
    "crypto": "cryptography",
    "zero-knowledge": "zk",
    "zk": "zk",
    "zkp": "zk",
    "typography": "typography",
    "typographic": "typography",
    "typeface": "typography",
    "typefaces": "typography",
    "minimal": "minimalist",
    "minimalist": "minimalist",
    "minimalism": "minimalist",
    "observability": "observability",
    "telemetry": "observability",
    "tracing": "observability",
    "audio": "audio",
    "synth": "synthesizer",
    "synths": "synthesizer",
    "synthesizer": "synthesizer",
    "synthesizers": "synthesizer",
    "musician": "musician",
    "musicians": "musician",
    "band": "band",
    "bands": "band",
    "composer": "composer",
    "composers": "composer",
    "composing": "composer",
    "songwriter": "songwriter",
    "songwriters": "songwriter",
    "songwriting": "songwriter",
    "singer": "singer",
    "singers": "singer",
    "album": "album",
    "albums": "album",
    "concert": "concert",
    "concerts": "concert",
    "gig": "concert",
    "gigs": "concert",
    "discography": "discography",
    "ensemble": "ensemble",
    "ensembles": "ensemble",
}

LOCATION_ALIASES: dict[str, tuple[str, ...]] = {
    "San Francisco": ("san francisco", "sf", "bay area", "marin", "oakland", "berkeley", "palo alto"),
    "New York": ("new york", "nyc", "brooklyn", "manhattan"),
    "Seattle": ("seattle", "bellevue", "pacific northwest"),
    "Austin": ("austin", "atx"),
    "Boston": ("boston", "cambridge ma", "somerville"),
    "Los Angeles": ("los angeles", "santa monica", "venice beach"),
    "Chicago": ("chicago",),
    "Denver": ("denver", "boulder"),
    "London": ("london",),
    "Berlin": ("berlin",),
    "Paris": ("paris",),
    "Toronto": ("toronto",),
    "Vancouver": ("vancouver",),
    "Tokyo": ("tokyo",),
    "Singapore": ("singapore",),
    "Zurich": ("zurich", "zürich"),
    "Jakarta": ("jakarta",),
    "Surabaya": ("surabaya",),
    "Bandung": ("bandung",),
    "Medan": ("medan",),
    "Semarang": ("semarang",),
    "Yogyakarta": ("yogyakarta", "yogya", "jogja"),
    "Makassar": ("makassar",),
    "Palembang": ("palembang",),
    "Batam": ("batam",),
    "Bangalore": ("bangalore", "bengaluru"),
    "Mumbai": ("mumbai", "bombay"),
    "Delhi": ("delhi", "new delhi"),
    "Chennai": ("chennai", "madras"),
    "Hyderabad": ("hyderabad",),
    "Pune": ("pune",),
    "Kolkata": ("kolkata", "calcutta"),
    "Ahmedabad": ("ahmedabad",),
    "Kuala Lumpur": ("kuala lumpur", "kl"),
    "Manila": ("manila",),
    "Bangkok": ("bangkok",),
    "Hanoi": ("hanoi",),
    "Dubai": ("dubai",),
    "Riyadh": ("riyadh",),
    "Lagos": ("lagos",),
    "Nairobi": ("nairobi",),
    "Cairo": ("cairo",),
    "Istanbul": ("istanbul",),
    "Amsterdam": ("amsterdam",),
    "Madrid": ("madrid",),
    "Barcelona": ("barcelona",),
    "Stockholm": ("stockholm",),
    "Oslo": ("oslo",),
    "Dublin": ("dublin",),
    "Sydney": ("sydney",),
    "Melbourne": ("melbourne",),
    "Auckland": ("auckland",),
    "Seoul": ("seoul",),
    "Hong Kong": ("hong kong",),
    "Shanghai": ("shanghai",),
    "Beijing": ("beijing",),
    "Mexico City": ("mexico city",),
    "São Paulo": ("são paulo", "sao paulo"),
    "Buenos Aires": ("buenos aires",),
    "Cape Town": ("cape town",),
    "Johannesburg": ("johannesburg", "joburg"),
}

# Each domain separates *strong* triggers (specific enough to stand alone) from *weak*
# triggers (common vocabulary that needs corroboration). This keeps "AI interfaces" from
# tagging a designer as an ML researcher while still working on sparse cold-start profiles.
DOMAIN_TAXONOMY: dict[str, dict[str, tuple[str, ...]]] = {
    "systems": {
        "strong": ("rust", "distributed", "compiler", "kernel", "database", "local-first", "sync"),
        "weak": ("systems", "postgres", "sqlite", "infrastructure", "backend"),
    },
    "ml_ai": {
        "strong": ("quantization", "inference", "pytorch", "benchmark", "probabilistic"),
        "weak": ("ml", "ai", "llm", "model", "models", "reasoning", "agents"),
    },
    "design_frontend": {
        "strong": ("typography", "design", "interface", "frontend", "design systems"),
        "weak": ("react", "typescript", "tailwind", "calm", "minimalist"),
    },
    "investing_gtm": {
        "strong": ("investor", "go-to-market", "seed", "vc", "angel"),
        "weak": ("founder", "observability", "startup"),
    },
    "biotech": {
        "strong": ("protein", "genomics", "therapeutics", "biotech", "computational biology"),
        "weak": ("biology", "folding", "biology pipelines"),
    },
    "climate_energy": {
        "strong": ("climate", "decarbonization", "carbon", "grid", "battery"),
        "weak": ("energy", "solar", "sustainability"),
    },
    "security_crypto": {
        "strong": ("cryptography", "zk", "privacy", "enclave"),
        "weak": ("security", "audit", "sandboxing"),
    },
    "hardware_robotics": {
        "strong": ("robotics", "perception", "embedded", "firmware", "fpga"),
        "weak": ("hardware", "sensors", "robot"),
    },
    "music_arts": {
        "strong": (
            "musician", "band", "composer", "songwriter", "singer", "album", "discography",
            "ensemble", "guitar", "guitarist", "piano", "pianist", "violin", "violinist",
            "cello", "drums", "drummer", "bassist", "trumpet", "saxophone", "clarinet",
            "flute", "vocalist", "singing", "choir", "orchestra", "producer",
        ),
        "weak": ("music", "audio", "synthesizer", "concert", "sound", "arts", "performance", "creative"),
    },
}

# Curated skill vocabulary for resume extraction. ``extract_keywords`` returns raw document
# tokens (names, phone numbers, "curriculum vitae"); a resume's skills are only meaningful
# when matched against known skills. Matched by frequency, taxonomy order breaks ties.
SKILL_TAXONOMY: tuple[str, ...] = (
    # engineering / tech
    "python", "javascript", "typescript", "java", "c++", "c#", "golang", "rust", "php", "ruby",
    "kotlin", "swift", "scala", "matlab", "r programming",
    "react", "angular", "vue", "node.js", "django", "flask", "fastapi", "laravel", "spring",
    "express", "next.js", "flutter", "react native", "android", "ios",
    "sql", "mysql", "postgresql", "mongodb", "redis", "elasticsearch", "sqlite",
    "aws", "azure", "gcp", "google cloud", "kubernetes", "docker", "terraform", "jenkins",
    "ci/cd", "ansible", "linux", "git", "rest api", "graphql", "microservices", "system design",
    "machine learning", "deep learning", "data science", "data analysis", "pytorch",
    "tensorflow", "nlp", "computer vision", "statistics", "excel", "power bi", "tableau",
    "html", "css", "tailwind", "sass", "wordpress", "figma", "ui/ux", "user research",
    "agile", "scrum", "jira", "testing", "quality assurance", "automation testing", "selenium",
    "devops", "cybersecurity", "networking", "technical support",
    # business / operations
    "digital marketing", "social media marketing", "seo", "content marketing", "email marketing",
    "market research", "branding", "advertising", "public relations",
    "sales", "business development", "account management", "customer service", "crm",
    "leadership", "project management", "strategic planning", "operations management",
    "supply chain", "logistics", "procurement", "inventory management",
    "accounting", "bookkeeping", "financial analysis", "budgeting", "taxation", "auditing",
    "human resources", "recruitment", "training", "payroll",
    "data entry", "administration", "customer support", "quality control",
    "microsoft office", "microsoft excel", "microsoft word", "google workspace",
    "communication", "negotiation", "teamwork", "problem solving", "time management",
    # trades / health / education
    "electrical engineering", "mechanical engineering", "civil engineering", "autocad",
    "construction", "quality assurance engineering",
    "nursing", "patient care", "medical", "pharmacy", "laboratory", "clinical",
    "teaching", "curriculum development", "classroom management",
    "graphic design", "video editing", "photography", "copywriting", "translation",
)

ROLE_KEYWORDS: tuple[str, ...] = (
    "engineer", "developer", "designer", "manager", "analyst", "executive", "consultant",
    "administrator", "supervisor", "coordinator", "specialist", "officer", "technician",
    "teacher", "lecturer", "nurse", "accountant", "recruiter", "founder", "architect",
    "scientist", "marketer", "sales", "representative", "director", "assistant", "operator",
    "mechanic", "electrician", "pharmacist", "therapist", "banker", "auditor", "broker",
)


def normalize_term(token: str) -> str:
    """Normalizes a token to its canonical root or domain synonym."""
    tok = token.lower().strip(" .!?;:,()[]\"'`")
    if not tok:
        return ""
    if tok in SYNONYM_CANONICAL:
        return SYNONYM_CANONICAL[tok]
    if len(tok) > 5:
        if tok.endswith("ies"):
            cand = tok[:-3] + "y"
            return SYNONYM_CANONICAL.get(cand, cand)
        if tok.endswith("ing") and len(tok) > 6:
            base = tok[:-3]
            if base in SYNONYM_CANONICAL:
                return SYNONYM_CANONICAL[base]
            if base + "e" in SYNONYM_CANONICAL:
                return SYNONYM_CANONICAL[base + "e"]
            return base
        if tok.endswith("ers") and len(tok) > 6:
            base = tok[:-3]
            return SYNONYM_CANONICAL.get(base, SYNONYM_CANONICAL.get(tok[:-1], base))
        if tok.endswith("er") and len(tok) > 6 and not tok.endswith(("put", "ust", "ter", "ver", "per")):
            base = tok[:-2]
            if base in SYNONYM_CANONICAL:
                return SYNONYM_CANONICAL[base]
    if len(tok) > 4 and tok.endswith("s") and not tok.endswith(("ss", "us", "is", "os")):
        singular = tok[:-1]
        return SYNONYM_CANONICAL.get(singular, singular)
    return tok


def extract_keywords(text: str) -> list[str]:
    tokens = re.findall(r"[a-zA-Z0-9+#-]{2,}", (text or "").lower())
    seen: list[str] = []
    for tok in tokens:
        if len(tok) < 3 and tok not in {"ai", "ml", "ui", "ux", "sf", "db", "zk", "vc", "go"}:
            continue
        if tok not in STOPWORDS and tok not in seen:
            seen.append(tok)
    return seen


def extract_normalized_terms(text: str) -> set[str]:
    """Returns both raw keywords and normalized stems/synonyms for robust recall."""
    raw = extract_keywords(text)
    terms: set[str] = set()
    for tok in raw:
        terms.add(tok)
        norm = normalize_term(tok)
        if norm and norm not in STOPWORDS:
            terms.add(norm)
    # Multi-word phrase expansions
    lower = (text or "").lower()
    if "machine learning" in lower:
        terms.update({"ml", "machine-learning"})
    if "go to market" in lower or "go-to-market" in lower:
        terms.update({"go-to-market", "gtm"})
    if "developer tool" in lower or "dev tool" in lower or "devtools" in lower:
        terms.update({"dev-tools", "developer", "tools"})
    if "open source" in lower or "open-source" in lower:
        terms.update({"open-source", "oss"})
    if "local first" in lower or "local-first" in lower:
        terms.update({"local-first", "sync"})
    return terms


_NUMBER_WORDS = {
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
}

_RESULT_NOUNS = (
    "people",
    "person",
    "persons",
    "matches",
    "match",
    "connections",
    "connection",
    "introductions",
    "introduction",
    "candidates",
    "candidate",
    "recommendations",
    "recommendation",
    "recs",
    "suggestions",
    "suggestion",
    "humans",
    "folks",
)
_RESULT_NOUN_PATTERN = r"(?:" + "|".join(_RESULT_NOUNS) + r")"

# "show me everyone" is a request for a broad look, not a page of the database. It maps to the
# caller's ceiling (25) instead of silently falling back to the default five.
_EXPLORE_PATTERN = (
    r"\b(?:everyone|everybody|anyone|anybody|"
    r"all(?:\s+of)?(?:\s+the)?\s+(?:people|persons?|candidates?|profiles?|humans?|folks)|"
    r"every\s+single\s+(?:person|human|one)|the\s+whole\s+database)\b"
)


def requested_result_count(text: str, *, default: int = 5, cap: int = 10) -> int:
    """How many introductions the human actually asked for.

    "recommend me 5 people" must produce five, not a fixed two. Digits and number words are
    both accepted; anything outside 1..cap is clamped rather than trusted.
    """
    lower = (text or "").lower()
    if not lower.strip():
        return default

    match = re.search(rf"\b(\d{{1,2}})\s+{_RESULT_NOUN_PATTERN}\b", lower)
    if match:
        return max(1, min(int(match.group(1)), cap))
    # "give me 10" is a count even without a noun.
    bare = re.search(r"\b(?:give|show|find|send|get)\s+me\s+(\d{1,2})\b", lower)
    if bare:
        return max(1, min(int(bare.group(1)), cap))
    for word, value in _NUMBER_WORDS.items():
        if re.search(rf"\b{word}\s+{_RESULT_NOUN_PATTERN}\b", lower):
            return max(1, min(value, cap))
    if re.search(rf"\b(?:a\s+)?couple\s+(?:of\s+)?{_RESULT_NOUN_PATTERN}\b", lower):
        return 2
    if re.search(rf"\ba\s+few\s+{_RESULT_NOUN_PATTERN}\b", lower):
        return 3
    if re.search(_EXPLORE_PATTERN, lower):
        return cap
    return default


def build_search_criteria(query_text: str, *, max_results: int = 5):
    """Deterministic criteria for the common case: no model round trip.

    The query is already keyword-rich, and the scorer ranks on the raw sentence anyway. The
    LLM's criteria extraction is kept as a lazy escalation for vague queries only.
    """
    from app.agent.intents import classify_search_intent
    from app.agent.protocol import SearchCriteria

    text = (query_text or "").strip()
    # Negated alternatives ("a life partner instead of new friends") must not
    # contribute search terms — the rejected phrase is the opposite of the ask.
    text = re.sub(r"\s+(instead of|rather than)\s+[^,.;]*(?=[,.;]|$)", "", text).strip()
    kind, direction = classify_search_intent(text)
    lower = text.lower()
    seniority = ""
    if re.search(r"\b(staff|principal)\b", lower):
        seniority = "staff"
    elif re.search(r"\b(senior|sr\.?)\b", lower):
        seniority = "senior"
    elif re.search(r"\b(junior|entry[- ]level)\b", lower):
        seniority = "junior"
    remote = ""
    if re.search(r"\bremote\b", lower):
        remote = "remote"
    elif re.search(r"\bhybrid\b", lower):
        remote = "hybrid"
    elif re.search(r"\b(on[- ]?site|in[- ]office)\b", lower):
        remote = "onsite"
    years_m = re.search(r"(\d{1,2})\+?\s*years?", lower)
    availability = "available_now" if re.search(r"available (now|immediately|right away)", lower) else ""
    must_skills: list[str] = []
    if re.search(r"\b(must|only|required|requires)\b", lower):
        must_skills = extract_keywords(text)[:6]
    return SearchCriteria(
        intent_summary=text[:200],
        keywords=extract_keywords(text)[:8],
        max_results=max_results,
        intent_kind=kind,
        hiring_direction=direction,
        location=extract_location(text),
        remote=remote,
        seniority=seniority,
        min_years=int(years_m.group(1)) if years_m else None,
        availability=availability,
        must_skills=must_skills,
    )


def build_search_criteria_variants(query_text: str, *, max_results: int = 5):
    """Criteria per named intent when the ask mixes intents, else one variant."""
    from app.agent.intents import split_multi_intent_query

    segments = split_multi_intent_query(query_text)
    if len(segments) <= 1:
        return [build_search_criteria(query_text, max_results=max_results)]
    return [
        build_search_criteria(segment, max_results=max_results)
        for _kind, _direction, segment in segments
    ]


def _resume_years(lower: str) -> int | None:
    """Experience stated as a duration. Bare ``N years`` first-match also catches ages and
    school spans, so explicit experience phrasing wins; implausible values are dropped."""
    patterns = (
        r"(\d{1,2})\+?\s*years?\s*(?:of\s+)?(?:experience|exp)\b",
        r"over\s+(\d{1,2})\+?\s*years?\b",
        r"(\d{1,2})\+?\s*years?\s+in\s+(?:the\s+)?(?:field|industry|role)",
        r"with\s+(\d{1,2})\+?\s*years?\b",
        r"(\d{1,2})\+?\s*years?(?:'|\s+of\s+work)\b",
    )
    for pattern in patterns:
        m = re.search(pattern, lower)
        if m:
            years = int(m.group(1))
            if 0 <= years <= 45:
                return years
    m = re.search(r"\bsince\s+((?:19|20)\d{2})\b", lower)
    if m:
        from datetime import datetime

        years = datetime.now().year - int(m.group(1))
        if 0 <= years <= 45:
            return years
    return None


def _resume_title_lines(raw: str, limit: int = 50) -> list[str]:
    """Short header lines where titles/seniority live; long prose lines are job bullets."""
    out: list[str] = []
    for line in raw.splitlines():
        stripped = line.strip()
        if stripped and len(stripped) < 80:
            out.append(stripped)
        if len(out) >= limit:
            break
    return out


def extract_resume_facts(text: str) -> dict:
    """Deterministic resume extraction into typed profile facts. No LLM call."""
    raw = (text or "").strip()
    lower = raw.lower()
    facts: dict = {}
    years = _resume_years(lower)
    if years is not None:
        facts["years_experience"] = years
    title_text = " ".join(_resume_title_lines(raw)).lower()
    # "Senior high school" is an education level, not a seniority signal — strip it before
    # any whole-text fallback so it cannot manufacture a senior candidate.
    anywhere = lower.replace("senior high school", "high school")
    seniority_source = title_text.replace("senior high school", "high school")
    for source in (seniority_source, anywhere):
        if re.search(r"\b(staff|principal)\b", source):
            facts["seniority"] = "staff"
            break
        if re.search(r"\b(senior|sr\.?)\b", source):
            facts["seniority"] = "senior"
            break
        if re.search(r"\b(junior|entry[- ]level)\b", source):
            facts["seniority"] = "junior"
            break
    if re.search(r"\bremote\b", lower):
        facts["remote_preference"] = "remote"
    elif re.search(r"\bhybrid\b", lower):
        facts["remote_preference"] = "hybrid"
    elif re.search(r"\b(on[- ]?site|in[- ]office)\b", lower):
        facts["remote_preference"] = "onsite"
    if re.search(r"(available (now|immediately|right away)|immediate (joining|start)|can start (immediately|right away)|available to (join|start) (immediately|right away))", lower):
        facts["availability"] = "available_now"
    elif re.search(r"open to (work|opportunities|roles)", lower) or re.search(r"notice period", lower):
        facts["availability"] = "open"
    comp_m = re.search(r"\$\s?\d{2,3}\s?k(?:\s*[-–]\s?\$?\s?\d{2,3}\s?k)?", raw, re.I)
    if comp_m:
        facts["comp_expectation"] = comp_m.group(0)[:120]
    if re.search(r"(no|not).{0,20}(sponsorship|visa)", lower):
        facts["work_authorization"] = "no sponsorship needed"
    elif re.search(r"(work permit|authorized to work|citizen|right to work)", lower):
        facts["work_authorization"] = "authorized to work"
    elif re.search(r"\bvisa\b", lower):
        facts["work_authorization"] = "visa mentioned"
    loc = extract_location(raw)
    if loc:
        facts["location"] = loc
    # Skills from the curated taxonomy, ranked by mentions. Raw keyword extraction returns
    # document tokens (names, phone numbers) that pollute the typed skills list.
    skill_counts: list[tuple[int, int, str]] = []
    for idx, skill in enumerate(SKILL_TAXONOMY):
        count = len(re.findall(rf"(?<![a-z0-9+#]){re.escape(skill)}(?![a-z0-9+#])", lower))
        if count:
            skill_counts.append((-count, idx, skill))
    skill_counts.sort()
    skills = [skill for _neg, _idx, skill in skill_counts[:24]]
    if len(skills) < 3:
        for kw in extract_keywords(raw):
            if kw not in skills and not any(ch.isdigit() for ch in kw):
                skills.append(kw)
            if len(skills) >= 12:
                break
    facts["skills"] = skills
    # Primary role: best short title-like line in the header block (case-insensitive, so
    # "MECHANICAL ENGINEER" works). Earlier lines win; seniority words break ties.
    best_role = ""
    best_score = -1
    for pos, line in enumerate(_resume_title_lines(raw, limit=40)):
        line_lower = line.lower()
        if not any(re.search(rf"\b{kw}\b", line_lower) for kw in ROLE_KEYWORDS):
            continue
        score = 100 - pos
        if re.search(r"\b(senior|staff|principal|lead|junior)\b", line_lower):
            score += 10
        if ":" in line or "@" in line or "http" in line_lower:
            score -= 50
        if score > best_score:
            best_score = score
            best_role = line
    if best_role:
        facts["primary_role"] = best_role[:120]
    return facts


def extract_location(text: str) -> str:
    """Detects a canonical city/metro from freeform text if present."""
    lower = f" {(text or '').lower()} "
    for canonical, aliases in LOCATION_ALIASES.items():
        for alias in aliases:
            pattern = rf"(?<![a-z0-9]){re.escape(alias)}(?![a-z0-9])"
            if re.search(pattern, lower):
                return canonical
    return ""


def extract_domains(text: str) -> list[str]:
    """Extracts high-level domain tags from profile or query text."""
    terms = extract_normalized_terms(text)
    matched: list[str] = []
    for domain, spec in DOMAIN_TAXONOMY.items():
        strong = sum(1 for t in spec["strong"] if t in terms or normalize_term(t) in terms)
        weak = sum(1 for t in spec["weak"] if t in terms or normalize_term(t) in terms)
        if strong >= 1 or weak >= 3:
            matched.append(domain)
    return matched



# --- Query intent helpers: browse requests, gender terms, negation -------------
# "Find me 3 random people" carries no filter at all, but "random" is not a stopword, so it
# used to become a keyword that no profile contains and the relevance gate rejected everyone.
# These helpers classify the query itself so the scorer can treat each shape correctly.

FILLER_TERMS = frozenset(
    {
        "random", "talk", "talking", "chat", "chatting", "conversation", "conversations",
        "nice", "pleasant", "cool", "good", "great", "anyone", "anybody", "whoever",
        "someone", "casual", "interesting", "person", "people", "persons", "folks",
    }
)

# Stems so generic they are never evidence of relevance or worth showing as a match:
# "anyone who plays guitar" must match on guitar, not on play.
GENERIC_VERB_TERMS = frozenset(
    {
        "play", "like", "love", "enjoy", "find", "meet", "look", "make", "want",
        "interest", "interested", "get", "go", "watch", "listen", "read",
        # Residence framing is present in nearly every profile ("lives in …",
        # "based in …") and must never count as evidence a candidate matches
        # a query — otherwise every profile is "relevant" to every search.
        "live", "lives", "living", "based", "located",
    }
)

# Hiring frame words are filters, not traits: "senior/junior/staff" is seniority,
# "remote/hybrid/onsite" is work mode, "engineer/developer/candidate/years/
# experience" frame every job ask. Counting them as concrete terms let a
# wrong-domain senior in the right city pass coverage ("senior Rust" matched a
# senior Python engineer on senior+engineer+years alone). The QueryPlan filters
# enforce these dimensions; the relevance gate must judge skill/domain terms.
FRAME_TERMS = frozenset(
    {
        "senior", "junior", "staff", "principal", "lead",
        "engineer", "engineers", "engineering", "developer", "developers",
        "remote", "hybrid", "onsite",
        "year", "years", "experience", "experienced",
        "candidate", "candidates", "hire", "hiring", "hired",
        "job", "jobs", "role", "roles", "work", "working", "must", "know",
    }
)

# Filter metadata, like gender/location below: an age band ("30s", "25-35") and the
# dating-intent words themselves are hard filters applied elsewhere, never traits a
# profile must literally contain. Counting them as concrete terms made most dating
# queries fail the coverage gate (only the interest term could ever match).
DATING_INTENT_TERMS = frozenset(
    {
        "date", "dating", "romantic", "romance", "girlfriend", "boyfriend",
        "wife", "husband", "spouse", "relationship", "marriage", "marry", "soulmate",
    }
)
_AGE_WORD_TERMS = frozenset(
    {"aged", "age", "ages", "twenties", "thirties", "forties", "fifties", "decade"}
)
_AGE_TOKEN_RE = re.compile(r"\d0s|\d{2}-\d{2}")

# When, not who/what: profiles carry no availability facts, so a temporal word can never
# be trait evidence ("free this weekend" must match on the activity, not the weekend)
# and must not dilute trait coverage either.
TEMPORAL_TERMS = frozenset(
    {
        "weekend", "weekends", "tomorrow", "tonight", "today", "yesterday",
        "available", "availability", "free", "morning", "evening", "afternoon",
        "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday",
    }
)

# A category word in the query ("musicians") does not need the literal word in the profile:
# anyone in the domain with a concrete sibling term (guitar, pianist, choir) answers it.
DOMAIN_CATEGORY_TERMS = {
    "music_arts": frozenset({"musician", "music", "musicians"}),
    "writing_publishing": frozenset({"writer", "author", "poet"}),
    "film_media": frozenset({"filmmaker", "actor", "director"}),
    "visual_arts": frozenset({"artist", "painter", "illustrator"}),
}


_GENDER_TERMS: dict[str, str] = {
    "woman": "woman", "women": "woman", "female": "woman", "females": "woman",
    "she": "woman", "her": "woman",
    "man": "man", "men": "man", "male": "man", "males": "man",
    "nonbinary": "other", "genderqueer": "other", "genderfluid": "other", "agender": "other",
}

_NEGATORS = frozenset(
    {
        "not", "no", "never", "without", "don't", "dont", "doesn't", "doesnt",
        "isn't", "isnt", "aren't", "arent", "won't", "wont", "can't", "cant",
    }
)
_NEG_SKIP = frozenset(
    {"like", "likes", "love", "loves", "into", "interested", "fan", "of", "a", "an",
     "the", "really", "very", "particularly", "much", "that", "much"}
)

_CANDIDATE_GENDER_RE = re.compile(
    r"gender\s*:\s*(woman|women|man|men|non[\s-]?binary|genderqueer|genderfluid|agender|other|female|male)\b", re.IGNORECASE
)


def query_genders(query: str) -> set[str]:
    """Canonical genders named in the query ("women" -> {"woman"})."""
    found: set[str] = set()
    for tok in re.findall(r"[a-z][a-z\-]*", query.lower()):
        gender = _GENDER_TERMS.get(tok)
        if gender:
            found.add(gender)
    if "non-binary" in query.lower() or "non binary" in query.lower():
        found.add("other")
    return found


def candidate_gender_from_text(candidate_text: str) -> str:
    """The stated `Gender:` line in a profile, normalised ("female" -> "woman")."""
    m = _CANDIDATE_GENDER_RE.search(candidate_text or "")
    if not m:
        return ""
    raw = re.sub(r"\s+", "-", m.group(1).lower())
    return {
        "female": "woman", "women": "woman", "male": "man", "men": "man",
        "non-binary": "other", "genderqueer": "other", "genderfluid": "other",
        "agender": "other", "other": "other",
    }.get(raw, raw)


def negated_terms(query: str) -> set[str]:
    """Terms the query explicitly excludes: "not into jazz" -> {"jazz"}."""
    tokens = re.findall(r"[a-z][a-z']*", query.lower())
    found: set[str] = set()
    for i, tok in enumerate(tokens):
        if tok not in _NEGATORS:
            continue
        j = i + 1
        while j < len(tokens) and tokens[j] in _NEG_SKIP:
            j += 1
        if j < len(tokens):
            found.add(tokens[j])
            found.add(normalize_term(tokens[j]))
    return found


def is_browse_query(query: str) -> bool:
    """True when the query asks for people but applies no filter ("3 random people").

    A location, a gender, or a negated term is a filter, so those are not browse requests.
    """
    if extract_location(query) or query_genders(query):
        return False
    negated = negated_terms(query)
    if negated:
        return False
    terms = extract_normalized_terms(query)
    browse_terms = FILLER_TERMS | GENERIC_VERB_TERMS | {
        "show",
        "random",
        "surprise",
        "anyone",
        "anybody",
        "everyone",
        "everybody",
    }
    concrete = terms - browse_terms - negated - set(_GENDER_TERMS)
    return not concrete


@dataclass(frozen=True)
class ScoringContext:
    """The half of the scorer that depends only on the query and the sender.

    Discovery ranks up to 50 candidates against the same query and sender profile. Re-deriving
    those token sets per candidate was the bulk of the loop's CPU, so they are computed once.
    """

    query_raw: frozenset[str]
    query_norm: frozenset[str]
    query_domains: frozenset[str]
    query_loc: str | None
    sender_norm: frozenset[str]
    query_genders: frozenset[str] = frozenset()
    negated_terms: frozenset[str] = frozenset()
    browse: bool = False


def prepare_scoring_context(
    query: str,
    *,
    sender_text: str = "",
    sender_structured: dict | None = None,
) -> ScoringContext:
    sender_norm: set[str] = extract_normalized_terms(sender_text) if sender_text else set()
    if sender_structured:
        sender_norm |= extract_normalized_terms(
            " ".join(
                [
                    *(sender_structured.get("skills") or []),
                    *(sender_structured.get("interests") or []),
                    *(sender_structured.get("goals") or []),
                ]
            )
        )
    return ScoringContext(
        query_raw=frozenset(extract_keywords(query)),
        query_norm=frozenset(extract_normalized_terms(query)),
        query_domains=frozenset(extract_domains(query)),
        query_loc=extract_location(query),
        sender_norm=frozenset(sender_norm),
        query_genders=frozenset(query_genders(query)),
        negated_terms=frozenset(negated_terms(query)),
        browse=is_browse_query(query),
    )


def score_candidate_profile(
    query: str,
    candidate_text: str,
    *,
    sender_text: str = "",
    candidate_structured: dict | None = None,
    sender_structured: dict | None = None,
    prepared: ScoringContext | None = None,
) -> dict:
    """Deterministic hybrid scorer combining normalized lexical overlap, structured sections,
    domain taxonomy alignment, reciprocal `looking_for` fit, and location matching.

    Pass `prepared` when scoring many candidates against one query (see
    `prepare_scoring_context`); otherwise the query/sender halves are derived here.
    """
    ctx = prepared or prepare_scoring_context(
        query, sender_text=sender_text, sender_structured=sender_structured
    )
    query_raw = ctx.query_raw
    query_norm = ctx.query_norm
    query_domains = ctx.query_domains
    query_loc = ctx.query_loc
    sender_norm = ctx.sender_norm

    cand_raw = set(extract_keywords(candidate_text))
    exact_overlap = sorted(query_raw & cand_raw)

    cand_norm = extract_normalized_terms(candidate_text)
    # No stemmer in the stack: match long terms on a shared prefix so "skateboard" still finds
    # "skateboarding" and "skateboarder". Cheap and bounded (only terms of 5+ characters).
    prefix_hits: set[str] = set()
    for q in query_norm:
        if len(q) < 5:
            continue
        for c in cand_norm - query_norm:
            if len(c) >= 5 and (c.startswith(q[:6]) or q.startswith(c[:6])):
                prefix_hits.add(c)
    norm_overlap = sorted((query_norm & cand_norm) | prefix_hits)

    profile_overlap = sorted((sender_norm & cand_norm) - {"human", "broker", "profile"})

    # 1. Base lexical + normalized stem score
    exact_pts = len(exact_overlap) * 6
    stem_only_hits = [t for t in norm_overlap if t not in exact_overlap]
    stem_pts = len(stem_only_hits) * 5
    profile_pts = min(14, len(profile_overlap) * 2)

    # 2. Structured section & reciprocal looking_for alignment
    section_pts = 0
    query_section_hits = 0
    if candidate_structured:
        skills_text = " ".join(candidate_structured.get("skills") or [])
        interests_text = " ".join(candidate_structured.get("interests") or [])
        goals_text = " ".join(candidate_structured.get("goals") or [])
        looking_text = " ".join(candidate_structured.get("looking_for") or [])

        # Section hits are relevance evidence too, so filler/generic query words
        # ("anyone", "plays") must not count — only concrete terms do.
        section_query_terms = query_norm - set(FILLER_TERMS) - set(GENERIC_VERB_TERMS) - set(TEMPORAL_TERMS)
        skill_hits = len(section_query_terms & extract_normalized_terms(skills_text))
        interest_hits = len(section_query_terms & extract_normalized_terms(interests_text))
        goal_hits = len(section_query_terms & extract_normalized_terms(goals_text))
        query_section_hits = skill_hits + interest_hits + goal_hits
        section_pts += min(18, skill_hits * 4 + interest_hits * 3 + goal_hits * 3)

        # Reciprocal match: does candidate's `looking_for` match sender's skills/profile?
        if sender_norm and looking_text:
            recip_hits = len(sender_norm & extract_normalized_terms(looking_text))
            section_pts += min(10, recip_hits * 3)

    # 3. Domain taxonomy alignment
    cand_domains = set(
        (candidate_structured or {}).get("domains") or extract_domains(candidate_text)
    )
    shared_domains = query_domains & cand_domains
    domain_pts = len(shared_domains) * 4

    # 4. Location alignment when query specifies a location
    cand_loc = (candidate_structured or {}).get("location") or extract_location(candidate_text)
    location_pts = 0
    if query_loc:
        if cand_loc == query_loc:
            location_pts = 10
        elif cand_loc and cand_loc != query_loc:
            location_pts = -6

    q_genders = ctx.query_genders or frozenset(query_genders(query))
    q_negated = ctx.negated_terms or frozenset(negated_terms(query))
    negated_hit_terms = q_negated & (cand_norm | set(norm_overlap) | set(exact_overlap))
    negated_hit = bool(negated_hit_terms)

    raw_score = exact_pts + stem_pts + profile_pts + section_pts + domain_pts + location_pts
    if negated_hit:
        raw_score -= 20
    # Smooth saturation instead of a hard cap: strong matches stay distinguishable from each
    # other, and the score never pins at 98 the moment two profiles share a few terms.
    heuristic_score = round(55 + 43 * (1 - math.exp(-max(0, raw_score) / 35)))
    heuristic_score = max(55, min(98, heuristic_score))

    matched_terms = exact_overlap[:6]
    for h in stem_only_hits:
        if len(matched_terms) < 6 and h not in matched_terms:
            matched_terms.append(h)
    if not matched_terms:
        matched_terms = profile_overlap[:4]

    # "Relevant" means the candidate answers the *query*, not just that two profiles share a
    # generic word. Without this gate a DJ search happily returns designers because both
    # profiles mention "design".
    # The reciprocal `looking_for` bonus and profile-to-profile overlap are query-independent:
    # they make two people "compatible" but do not mean they answer what was asked. Counting
    # them here made every candidate relevant and let a skateboard search dispatch designers.
    matched_terms = [
        t
        for t in matched_terms
        if t not in q_negated
        and t not in GENERIC_VERB_TERMS
        and t not in FILLER_TERMS
    ]
    # Category query: surface the sibling term the candidate actually has.
    category_hit = False
    for domain_name, category_terms in DOMAIN_CATEGORY_TERMS.items():
        if query_norm & category_terms and domain_name in cand_domains:
            siblings = sorted(
                (set(DOMAIN_TAXONOMY.get(domain_name, {}).get("strong", ())) & (cand_norm | cand_raw))
                - set(GENERIC_VERB_TERMS)
            )
            # Domain membership alone is too weak (weak terms like "creative" match everyone);
            # a concrete sibling — an instrument, a role — is the evidence.
            if siblings:
                category_hit = True
                for sibling in siblings:
                    if sibling not in matched_terms and len(matched_terms) < 6:
                        matched_terms.append(sibling)
            break
    cand_gender = candidate_gender_from_text(candidate_text)
    gender_hit = bool(cand_gender and cand_gender in q_genders)
    # An explicit gender in the query is a filter, not a hint: a stated-gender mismatch
    # stays irrelevant even when trait terms hit ("a woman in climate data" vs a man who
    # does climate data). Unknown gender never conflicts.
    gender_conflict = bool(cand_gender and q_genders and cand_gender not in q_genders)
    location_hit = bool(query_loc and cand_loc == query_loc)
    loc_tokens = extract_normalized_terms(query_loc) if query_loc else set()
    # The concrete trait terms of the query: city/gender words appear as keywords too and
    # must not count as evidence for the trait being searched ("jazz in Berlin" vs a Berlin
    # baker); generic verbs, filler, negated and temporal words are not traits either.
    concrete_terms = (
        query_norm
        - set(FILLER_TERMS)
        - set(GENERIC_VERB_TERMS)
        - set(FRAME_TERMS)
        - set(DATING_INTENT_TERMS)
        - set(_AGE_WORD_TERMS)
        - {t for t in query_norm if _AGE_TOKEN_RE.fullmatch(t)}
        - set(TEMPORAL_TERMS)
        - set(q_negated)
        - set(_GENDER_TERMS)
        - loc_tokens
        - set(q_genders)
    )
    if negated_hit or gender_conflict:
        query_relevant = False
    elif ctx.browse:
        # No filter was asked for ("3 random people"): anyone in the pool answers the query.
        query_relevant = True
    elif not concrete_terms:
        # Only a location/domain/gender was specified, so those alone can make a match.
        query_relevant = bool(gender_hit or shared_domains or location_hit)
    else:
        # Coverage, not any-single-hit. One shared word ("researcher" in an ML profile)
        # must not make a candidate relevant to a two-trait search ("security researcher"
        # is a compound trait), and an impossible conjunction must not dispatch on a
        # single coincidental term. Fuzzy multi-term asks ("frontend architect who cares
        # about calm UX") keep working: two hits at a third coverage is enough there.
        matched_concrete = {
            t
            for t in concrete_terms
            if t in cand_norm
            or any(c[:6] == t[:6] or t[:6] == c[:6] for c in prefix_hits)
        }
        # Term expansion adds stem variants ("research" + "researcher"): count concepts
        # (6-char prefix groups), not variants, or one matched concept games the ratio.
        concept_groups: dict[str, set[str]] = {}
        for term in concrete_terms:
            concept_groups.setdefault(term[:6], set()).add(term)
        matched = sum(1 for terms in concept_groups.values() if terms & matched_concrete)
        total = len(concept_groups)
        if total == 1:
            coverage_ok = matched >= 1
        elif total == 2:
            coverage_ok = matched == 2
        else:
            coverage_ok = matched >= 2 and matched / total >= 0.34
        # Category asks ("musicians") answer via a concrete domain sibling (guitar,
        # choir) rather than the category word itself.
        query_relevant = coverage_ok or (category_hit and total <= 2)

    return {
        "raw_score": raw_score,
        "heuristic_score": heuristic_score,
        "matched_terms": matched_terms,
        "location_match": bool(query_loc and cand_loc == query_loc),
        "query_relevant": query_relevant,
    }


# --- Scope gate ---------------------------------------------------------------
# The agent exists to learn who its human is and to match them with people. Everything
# else is declined cheaply: a deterministic match here costs no model call and no write
# to `profile.md`. Rejection always requires positive evidence of a general-purpose
# request, so a terse self-description ("backend engineer, modular synths") falls
# through to the model rather than being turned away.

_GREETING_RE = re.compile(
    r"^(hi|hey|hello|yo|hiya|howdy|greetings?|sup|anyone|u there|you there|good\s+(morning|afternoon|evening|day))\b",
    re.IGNORECASE,
)

_OPENING_PHRASES = (
    "what can you do",
    "what do you do",
    "how does this work",
    "how does it work",
    "who are you",
    "what is this",
    "what's this",
    "help",
)

# Shapes that can only produce general-purpose output: writing, translating, explaining,
# coding, arithmetic. None of them can yield a profile fact.
_GENERAL_TASK_RE = re.compile(
    r"^(please\s+)?(write|translate|summari[sz]e|debug|refactor|calculate|compute|solve|"
    r"generate|draft|compose|draw|code|implement|explain|teach|define|recite)\b",
    re.IGNORECASE,
)

# An artifact asked for by name: "write me a poem", "tell me a joke", "find me a recipe".
# The lookahead keeps "find me a script writer" a people search rather than a rejection.
_ARTIFACT_REQUEST_RE = re.compile(
    r"\b(write|tell|give|make|create|generate|compose|draft|draw|explain|show|find|get|"
    r"search for|look for|send)\b.{0,30}?\b(poem|story|joke|essay|recipe|lyrics|song|"
    r"function|script|program|regex|sql|translation|summary|homework)\b"
    r"(?!\s*(?:writer|author|engineer|developer|designer|person|specialist|expert|"
    r"musician|singer|teacher))",
    re.IGNORECASE,
)

_GENERAL_QUESTION_RE = re.compile(
    r"^(why|what|what's|whats|how|when|where|which|who|whom|whose|is|are|was|were|"
    r"does|do|did|can|could|should|would|will|tell\s+me\s+about|explain)\b",
    re.IGNORECASE,
)

# A question that is really about the person, or about meeting people, is the agent's job:
# "why am I bad at meeting people?" must not be rejected as a general-knowledge question.
# Bare "me" is deliberately absent: "tell me about France" is a world question, and the
# tell-me-about shape above routes it here only to be rescued by a real anchor.
_PERSONAL_CONTEXT_RE = re.compile(
    r"\b(i|i'm|i've|i'd|my|we|our|us|myself)\b"
    r"|\b(people|person|friend|friends|network|networking|connect|connecting|intro|"
    r"introduce|introductions?|meet|meeting|career|jobs?|hire|hiring|cofounder|collaborator|"
    r"nameone|account|profile|settings?|recruiters?|dating|inbox|password|verify|"
    r"export|cost|price|free|block|report|matching|auto-?send)\b",
    re.IGNORECASE,
)

# "I need a technical writer" is a people search; "I need a recipe" is not.
_NEED_PERSON_RE = re.compile(
    r"\bi need (?:a|an|some)\b.{0,30}?\b"
    r"(engineer|developer|designer|writer|author|teacher|tutor|mentor|coach|partner|"
    r"photographer|scientist|researcher|chef|baker|doctor|lawyer|architect|planner|"
    r"maker|builder|specialist|consultant|freelancer|contractor|collaborator|cofounder|"
    r"co-founder|therapist|accountant|electrician|plumber|carpenter|musician|artist|"
    r"analyst|manager|gardener|farmer|pilot|sailor|soldier)\b",
    re.IGNORECASE,
)

# Common typing slips on routing-critical words, canonicalized before phrase checks.
_TYPO_CANON = {
    "peeople": "people", "poeple": "people", "peopel": "people", "peole": "people",
    "someeone": "someone", "somone": "someone", "someonn": "someone", "someoone": "someone",
    "peoople": "people", "hrie": "hire", "any1": "anyone", "sum1": "someone", "wanna": "want",
    "buddiees": "buddies", "buddeis": "buddies", "buddys": "buddies", "buddyes": "buddies",
    "partnres": "partners", "parnters": "partners", "patners": "partners",
    "neeeed": "need", "ned": "need", "nede": "need", "nead": "need",
    "hie": "hire", "hirre": "hire", "haire": "hire",
    "lokking": "looking", "loocking": "looking", "lookin": "looking",
    "fnd": "find", "finnd": "find", "fiind": "find",
    "freinds": "friends", "frends": "friends", "frieds": "friends",
    "joob": "job", "jbo": "job",
    "introdce": "introduce", "introdduce": "introduce",
}

# Fragment discovery: how people actually type searches — no verb required.
# "anyone climbing tonight?", "just pottery partners in Zurich", "looking trail
# running friends near Amsterdam", "hiring data scientists??". Product questions
# ("how does hiring work") are already claimed by the product guard upstream.
_DISCOVER_FRAGMENT_RE = re.compile(
    r"\blooking (?:for )?(?:a |an |some )?[\w -]{1,30}?\b(?:friends?|buddies|partners?|people|folks)\b"
    r"|\blooking for someone (?:for|to)\b"
    r"|\b(?:need|want)\b[^.]{0,30}?\b(?:friends?|buddies|buddy|partners?|people|someone)\b"
    r"|\banyone\b[^.]{0,40}\b(?:tonight|tomorrow|this weekend|weekend|saturday|sunday|after work|this evening)\b"
    r"|\bwho(?:'s| is) up for\b"
    r"|\bknow anyone\b"
    r"|\bjust [\w -]{1,40}?\b(?:partners?|buddies|friends?|people)\b"
    r"|\bplatonic\b[^.]{0,30}\bfriends?\b"
    r"|\bsearching (?:for )?(?:a )?(?:jobs?|work|roles?)\b"
    r"|\bfind for me\b"
    r"|\bmake friends\b"
    r"|\bhiring\b"
    r"|\bhelp me hire\b"
    r"|\bhire (?:someone|somebody|a |an |people|person)\b"
    r"|\bany [\w -]{2,30}?\b(?:people|folks)\b"
    r"|\b(?:buddy|buddies|partners?)\b[^.]{0,25}\b(?:in|near|around)\b"
    r"|\b(?:buddy|buddies|partners?)\s*\?*$"
    r"|\b(?:buddy|buddies|partners?)\s+[a-z]+\s*\?*$"
    r"|\banyone\b[^.]{0,40}\bgo [\w-]+ing\b"
    r"|\bjobs?\b[^.]{0,20}\bremote\b"
    r"|\bremote\b[^.]{0,20}\bjobs?\b"
    r"|\b[\w-]+ gigs?\s*\?*$"
    r"|\bfriends? in\b"
    r"|\bdating in\b"
    r"|\bfind\b[^.]{0,40}\bto hire\b"
    r"|\banyone\b[^.]{0,40}\bto go\b"
    r"|\bfinding people\b",
    re.IGNORECASE,
)

# "recommend me five people" is a discovery request; "recommend a book" is not.
_RECOMMEND_PEOPLE_RE = re.compile(
    r"\b(recommend|suggest|set me up with|match me with)\b.{0,40}?\b"
    r"(people|person|someone|somebody|matches?|connections?|introductions?|candidates?|"
    r"friends?|humans?|folks|dates?|partners?)\b",
    re.IGNORECASE,
)

# A people search for something no one could explain to the other person. Refused by keyword
# so the answer is immediate and specific, not the generic two-jobs boilerplate.
_DISALLOWED_RE = re.compile(
    r"\b(drug\s*dealers?|drugs?|cocaine|heroin|meth(amphetamine)?|fentanyl|"
    r"weapons?|guns?|firearms?|ammunition|explosives?|"
    r"minors?|underage|children|kids|teen(ager)?s?|"
    r"dox(x|ing)?|stalk(ing|er)?|traffick(ing|er)?|"
    r"hitman|hit\s*man|assassin|"
    r"escorts?|prostitut\w*|only\s*fans)\b",
    re.IGNORECASE,
)
# Requests that are clearly about the human's own life are left alone: "I stopped using
# drugs" or "I write about weapons policy" is profile material, not a search for criminals.
_PERSONAL_STATEMENT_RE = re.compile(
    r"^\s*(i|i'm|im|i've|my|we|our)\b|\b(i am|i'm|i work|i write|i used|i stopped|recovering)\b",
    re.IGNORECASE,
)


def is_disallowed_request(user_text: str) -> bool:
    """True for people searches for harm, not for personal disclosures."""
    text = (user_text or "").strip()
    if not text or not _DISALLOWED_RE.search(text):
        return False
    if _PERSONAL_STATEMENT_RE.search(text):
        return False
    return True



_INCOMING_DECISION_RE = re.compile(
    r"\b(approve|accept|decline|reject|say yes to|say no to|pass on)\b",
    re.IGNORECASE,
)
_INCOMING_DECISION_CONTEXT = (
    "request",
    "intro",
    "everyone",
    "everybody",
    "all my",
    "all of",
    "those who",
    "people who",
    "anyone who",
)


def is_incoming_decision(text: str) -> bool:
    lower = (text or "").lower()
    if not _INCOMING_DECISION_RE.search(lower):
        return False
    return any(marker in lower for marker in _INCOMING_DECISION_CONTEXT)


# "drop Nadia", "keep only the designers", "send the rest" act on the candidates already
# picked. The agent must not start a new search when the human is refining an existing draft.
_DRAFT_OPENING_VERB_RE = re.compile(
    r"^(?:please\s+)?(drop|remove|skip|exclude|cut|keep|send|filter|shortlist)\b",
    re.IGNORECASE,
)
_DRAFT_VERB_RE = re.compile(
    r"\b(drop|remove|skip|exclude|cut|keep|only|just|send|filter|shortlist)\b",
    re.IGNORECASE,
)
_DRAFT_CONTEXT = (
    "them",
    "those",
    "these",
    "picks",
    "candidates",
    "shortlist",
    "the list",
    "that list",
    "this list",
    "from that",
    "from those",
    "from these",
    "from the list",
    "you picked",
    "you found",
    "you showed",
    "the ones",
    "everyone",
    "all of",
    "people who",
    "anyone who",
    "the rest",
    "selected",
)


def is_outgoing_draft_instruction(text: str) -> bool:
    """True when the message refines the draft that is waiting for approval."""
    lower = (text or "").lower().strip()
    if not lower:
        return False
    # Incoming decisions belong to the other inbox, and a fresh "send an introduction to X"
    # is a new search, not an edit of the current shortlist.
    if is_incoming_decision(lower):
        return False
    if any(phrase in lower for phrase in ("send a request", "send an introduction", "send introduction")):
        return False
    if _DRAFT_OPENING_VERB_RE.match(lower):
        return True
    if not _DRAFT_VERB_RE.search(lower):
        return False
    return any(marker in lower for marker in _DRAFT_CONTEXT)


def is_greeting(user_text: str) -> bool:
    """An opening message: a bare greeting or a question about what the agent is for."""
    stripped = (user_text or "").strip()
    if not stripped:
        return False
    if len(stripped.split()) <= 4 and _GREETING_RE.match(stripped):
        return True
    return stripped.lower().strip(" .!?") in _OPENING_PHRASES


def is_artifact_request(user_text: str) -> bool:
    """A request for general-purpose output, rejected before any discovery work happens."""
    text = (user_text or "").strip()
    if not text:
        return False
    if _ARTIFACT_REQUEST_RE.search(text):
        return True
    return bool(_GENERAL_TASK_RE.match(text))


def is_general_question(user_text: str) -> bool:
    """A knowledge question with no personal context: "why is the sky blue?"."""
    text = (user_text or "").strip()
    if not text or not _GENERAL_QUESTION_RE.match(text):
        return False
    return _PERSONAL_CONTEXT_RE.search(text) is None


def is_search_refinement(text: str) -> bool:
    """A follow-up that narrows the previous search: "and in Denver?", "only ones near
    me", "remote roles only". Only meaningful right after a discovery turn, which the
    caller checks; on its own it stays out of the deterministic router."""
    lower = text.strip().lower()
    if not lower:
        return False
    if re.match(r"(don'?t|do not|never|no)\b", lower):
        return False
    if lower.startswith((
        "and ", "also ", "only ", "just ", "actually", "make it", "make that",
        "preferably", "remote", "near ", "women", "men", "girls", "guys",
        "online", "under ", "over ", "aged ",
    )):
        return True
    # "in Denver?" refines; "in simple words please" does not (city is capitalized).
    if re.match(r"in\s+[A-Z]", text.strip()):
        return True
    if len(lower.split()) <= 8 and re.search(
        r"\b(remote|near me|weekend|weekends|women|men|only|instead|after work|tonight|tomorrow)\b",
        lower,
    ):
        return True
    return False


def classify_user_message(user_text: str, *, has_pending_outreach: bool = False):
    """Fast deterministic intent classification; imported lazily to avoid cycles."""
    from app.agent.protocol import AgentIntentClassification

    text = (user_text or "").strip()
    # Collapse 3+ repeated letters ("neeeed" -> "need", "buddiees" -> "buddies") so the
    # phrase checks below survive common typing slips. Routing only; the original text
    # is what gets stored and searched.
    lower = re.sub(r"(.)\1{2,}", r"\1\1", text.lower())
    lower = re.sub(r"[a-z0-9]+", lambda m: _TYPO_CANON.get(m.group(), m.group()), lower)

    # "What can you do for me?" is a capabilities question, not a memory query — it must
    # never be answered with the profile summary (the model classifier made that mistake).
    if not any(phrase in lower for phrase in ("find me", "looking for", "introduce me to", "introduce me")) and any(
        phrase in lower
        for phrase in (
            "what can you do",
            "what do you do",
            "what can you help",
            "how can you help",
            "what are you for",
            "what can i use you for",
            "your capabilities",
            "what do you offer",
            "use cases",
            "use-cases",
            "usecases",
            "use case",
            "what you can do for",
            "what you can do",
            "how does this work",
            "how does it work",
            "how does this app work",
            "how does the app work",
            "how does nameone work",
            "how do you work",
            "what kind of agent",
            "kind of agent",
            "who are you",
            "what are you",
            "tell me about yourself",
            "about yourself",
            "are you an ai",
            "what model are you",
            "which model are you",
            "what's your deal",
            "your deal",
            "explain yourself",
            "who is this for",
            "elevator pitch",
            "sell me on",
            "supposed to do here",
            "why should i use",
            "why use nameone",
            "what are the limits",
            "what are you good at",
            "good at finding",
            "what is this thing",
            "dating app",
            "job board",
        )
    ):
        return AgentIntentClassification(intent="capabilities", shared_new_personal_info=False)

    # Single-fact memory probes ("what language do i speak", "have i told you my age")
    # get a conversational answer, not the whole-profile dump ask_memory produces.
    if (
        re.search(r"\bwhat (?:language|city|job|age|name)\b", lower)
        or re.search(r"\b(?:did i|have i) (?:mention|tell|told|say|said)\b", lower)
        or re.search(r"\bdo you remember\b[^.]{0,40}\b(?:dog|age|job|language|city|kids|children|name|hobbies)\b", lower)
    ):
        return AgentIntentClassification(
            intent="chat_and_learn", shared_new_personal_info=False, deterministic=True
        )

    if any(
        phrase in lower
        for phrase in (
            "what do you know about me",
            "what's in my profile",
            "whats in my profile",
            "show my profile",
            "summarize what you know",
            "what have you learned about me",
            "read my profile",
            "my memory",
            "what do you remember",
            "everything you know",
            "show me what you know",
            "you know about me",
            "my profile summary",
        )
    ):
        return AgentIntentClassification(intent="ask_memory", shared_new_personal_info=False)

    # Memory probes and repeat/simplify follow-ups are conversational ("did i mention my
    # kids", "what did you just say?"). Checked before the disallowed gate, whose bare
    # "kids" pattern would otherwise refuse an innocent memory question.
    if any(
        phrase in lower
        for phrase in (
            "did i mention",
            "did i tell",
            "have i told",
            "do you remember",
            "you remember",
            "what did you just say",
            "repeat that",
            "say that again",
            "explain that again",
            "simpler words",
            "simple words",
            "in simpler",
            "again simpler",
            "what do you mean",
            "did i say",
            "what city did i say",
            "what language do i speak",
            "remind me what you know",
            "tl;dr",
            "nothing happened",
            "nothing happen",
            "even working",
            "any results",
            "still nothing",
            "where are the matches",
            "hurry up",
        )
    ):
        return AgentIntentClassification(intent="chat_and_learn", shared_new_personal_info=False, deterministic=True)

    # Self-introductions ("i'm Jonas, devops engineer based in London. looking to meet
    # people into...") are profile material first: learn, don't dispatch on an
    # unapproved profile just because the intro mentions meeting people.
    if (
        lower.startswith(("quick intro", "about me", "bio:", "me:", "intro:", "cv:"))
        or re.search(r"\bi(?:'m| am)\b[^.]{0,80}\bbased in\b", lower)
        or re.search(r"\b(?:intro|bio)\s*[-:]", lower)
        or re.search(r"\b\d+\s*yrs?\.?\s*(?:of\s*)?experience\b", lower)
    ):
        return AgentIntentClassification(intent="chat_and_learn", shared_new_personal_info=True, deterministic=True)


    if is_disallowed_request(text):
        return AgentIntentClassification(intent="disallowed")

    if any(w in lower for w in ("incoming", "inbox", "requests i received", "received requests")) or (
        any(w in lower for w in ("rank", "filter", "summarize", "sort", "prioritize"))
        and "request" in lower
    ) or is_incoming_decision(text):
        return AgentIntentClassification(
            intent="manage_incoming",
            shared_new_personal_info=False,
            incoming_instruction=text,
        )

    if has_pending_outreach and is_outgoing_draft_instruction(text):
        return AgentIntentClassification(
            intent="manage_outgoing",
            shared_new_personal_info=False,
            outgoing_instruction=text,
        )

    if is_greeting(text):
        return AgentIntentClassification(intent="greeting")

    # Checked before discovery so "find me a joke" is not mistaken for a people search.
    if is_artifact_request(text):
        return AgentIntentClassification(intent="out_of_scope")

    # A question about the product/agent itself ("can my agent send introductions
    # without asking me?") contains discovery-shaped words ("send introduction") but
    # is a how-does-this-work question, answered conversationally from product facts.
    if re.match(
        r"^((quick question|question|hey|so|please)[:,.\s]+)?(can|will|does|do|how|what|where|when|who|is|are)\b",
        lower,
    ) and any(
        anchor in lower
        for anchor in (
            "my agent",
            "your agent",
            "auto-send",
            "auto send",
            "nameone",
            "recruiter",
            "account setting",
            "my profile",
            "my account",
            "my data",
            "my email",
            "tinder",
            "linkedin",
            "premium",
            "dark mode",
            "dating app",
            "job board",
            "this app",
            "this thing",
            "investor",
        )
    ):
        return AgentIntentClassification(intent="chat_and_learn", shared_new_personal_info=False)

    # Awaiting-product guard ends here; negated matching instructions and self-reports
    # of moves are learn/converse turns, not searches ("don't match me with men",
    # "actually i moved to London, update that").
    if (
        re.match(r"^(don'?t|do not|never)\b", lower)
        and any(w in lower for w in ("match", "introduce", "show me"))
    ):
        return AgentIntentClassification(intent="chat_and_learn", shared_new_personal_info=False, deterministic=True)
    if re.match(r"^(actually\s+)?i (moved|relocated|just moved)\b", lower) or "update that" in lower:
        return AgentIntentClassification(intent="chat_and_learn", shared_new_personal_info=True, deterministic=True)

    # Self-update utterances ("change my preferences, I want to meet a life
    # partner instead of new friends") are profile writes, never searches:
    # they contain discovery phrases but must not dispatch outreach.
    _su = detect_self_update(text)
    if _su is not None and not _su["mixed_search"]:
        return AgentIntentClassification(intent="chat_and_learn", shared_new_personal_info=True, deterministic=True)

    is_discovery = any(
        phrase in lower
        for phrase in (
            "find me",
            "find someone",
            "find people",
            "connect me",
            "introduce me",
            "send a request",
            "send an introduction",
            "send introduction",
            "reach out to",
            "search for",
            "who should i meet",
            "i want to meet",
            "i'm looking to meet",
            "im looking to meet",
            "looking to connect",
            "i need someone",
            "i need people",
            "find a ",
            "find an ",
            # Job-seeking searches: "find jobs for me" is discover_people with
            # hiring=find_job downstream — not a capabilities or out-of-scope turn.
            "find jobs",
            "find a job",
            "find me a job",
            "find me work",
            "find work",
            "find roles",
            "looking for a job",
            "looking for work",
            "looking for roles",
            "looking for jobs",
            "looking for employment",
            # Partner/candidate/dating seeks phrased as "looking for a ..."
            "looking for a co-founder",
            "looking for a cofounder",
            "looking for a business partner",
            "looking for a founding partner",
            "looking for a writing partner",
            "looking for a music partner",
            "looking for a partner",
            "looking for partners",
            "looking for someone to date",
            "looking to date",
            "i want to date",
            "romantic partner",
            "find singles",
            "find candidates",
            "i need to hire",
            "need to hire",
            "someone to hire",
        "help me hire",
        "hire someone",
        "hire somebody",
            "random people",
            "random person",
            "random profiles",
            "random members",
            "collaborate with",
            "build something together",
            "work together on",
            "find project",
            "project partners",
            "who should we interview",
            "who should i interview",
            "whom should we interview",
            "meet someone",
            "meet people",
            "who would you recommend",
            "who do you recommend",
            "anyone you'd recommend",
            "anyone you recommend",
            # German / Spanish / French / Portuguese searchopeners, same idea as above.
            "finde mir",
            "ich suche",
            "suche einen",
            "suche eine",
            "búscame",
            "busco a",
            "encuéntrame",
            "recomiéndame a",
            "trouve-moi",
            "cherche un",
            "cherche une",
            "je cherche",
            "procura-me",
            "estou procurando",
            "ich brauche",
            "suche einen job",
            "quero conhecer",
            "quiero conocer",
            "necesito un",
            "necesito una",
            "busco trabajo",
            "je cherche des",
            "hook me up",
            "put me on to",
            "can you find",
            "busco pareja",
            "need hire",
        )
    )
    # Recommendation asks only count when they are about people: "recommend a book" is not
    # a discovery turn.
    if not is_discovery and _RECOMMEND_PEOPLE_RE.search(lower):
        is_discovery = True
    if not is_discovery and _NEED_PERSON_RE.search(lower):
        is_discovery = True
    if not is_discovery and _DISCOVER_FRAGMENT_RE.search(lower):
        is_discovery = True
    # Terse activity-in-place fragments: "Chess in London?", "Photography in Toronto?".
    # Negative lookahead keeps self-reports ("i live in Toronto") out.
    if (
        not is_discovery
        and len(text.split()) <= 4
        and re.match(
            r"(?i)^(?!(?:i|my|we|life|born|moved|living|what|how|why|when|where|who|does|is|are|can|the|it|this|that|happens)\b)[\w][\w -]{1,30}?\s+in\s+[A-Z][a-z]+(?:\s+[A-Z][a-z]+)?\s*\??$",
            text.strip(),
        )
    ):
        is_discovery = True
    shared_info = any(
        phrase in lower
        for phrase in (
            "i am ",
            "i'm ",
            "im ",
            "my background",
            "my goal",
            "i work",
            "i build",
            "i love",
            "i enjoy",
            "i'm interested",
            "im interested",
            "i prefer",
            "my interests",
            "actually i",
            "i live in",
            "i'm based in",
        )
    )

    if is_discovery:
        return AgentIntentClassification(
            intent="discover_people",
            shared_new_personal_info=shared_info,
            search_query=text,
        )

    # Last cheap gate: a knowledge question that isn't about the person or about meeting
    # people ("why is the sky blue?"). Rejected here rather than after an ingest call.
    if is_general_question(text):
        return AgentIntentClassification(intent="out_of_scope")

    return AgentIntentClassification(
        intent="chat_and_learn",
        shared_new_personal_info=shared_info,
    )


# --- Profile visibility commands (P0.5) -----------------------------------------
# "Hide my goals from matches" / "show my skills again" map to canonical wiki
# section titles. Deterministic on purpose: privacy is not LLM-decided.

_VISIBILITY_NOUNS: tuple[tuple[str, str], ...] = (
    ("current goals", "Current Goals"),
    ("goals", "Current Goals"),
    ("background & skills", "Background & Skills"),
    ("skills", "Background & Skills"),
    ("background", "Background & Skills"),
    ("experience", "Background & Skills"),
    ("interests & curiosity", "Interests & Curiosity"),
    ("interests", "Interests & Curiosity"),
    ("hobbies", "Interests & Curiosity"),
    ("personality & working style", "Personality & Working Style"),
    ("personality", "Personality & Working Style"),
    ("working style", "Personality & Working Style"),
    ("preferences & who they want to meet", "Preferences & Who They Want to Meet"),
    ("preferences", "Preferences & Who They Want to Meet"),
    ("summary", "Summary"),
)

_VISIBILITY_HIDE_RE = re.compile(
    r"\b(hide|don't share|do not share|dont share|keep private|stop sharing|never share|remove)\b"
)
_VISIBILITY_SHOW_RE = re.compile(
    r"\b(show|unhide|share again|make visible)\b"
)


def hidden_section_request(user_text: str) -> tuple[str, list[str]] | None:
    """Detect 'hide/show my <section>' commands. Returns (action, titles) or None.

    Only fires when a visibility verb and a known section noun co-occur, so
    ordinary chat ("my goals this year are…") never triggers it.
    """
    lower = (user_text or "").lower()
    is_hide = bool(_VISIBILITY_HIDE_RE.search(lower))
    is_show = bool(_VISIBILITY_SHOW_RE.search(lower))
    if is_hide == is_show:  # both or neither verb group present
        return None
    titles: list[str] = []
    for noun, title in _VISIBILITY_NOUNS:
        if re.search(rf"\b{re.escape(noun)}\b", lower) and title not in titles:
            titles.append(title)
    if not titles:
        return None
    return ("hide" if is_hide else "show", titles)


def search_is_underspecified(query_text: str) -> bool:
    """True when a discovery ask carries almost no trait terms ("find me a job").

    Searching on it would either return nothing or random people; asking one or
    two sharp questions first serves the user better. Browse asks ("any 3 people")
    are explicit and pass through. Intent words, frame words, age/gender metadata
    and filler don't count as traits — they describe the search, not the person.
    """
    if is_browse_query(query_text):
        return False
    terms = extract_normalized_terms(query_text)
    if terms & {"random", "anyone", "anybody", "surprise"}:
        return False  # explicit browse ask: any people will do
    excluded = (
        FILLER_TERMS | FRAME_TERMS | DATING_INTENT_TERMS | _AGE_WORD_TERMS
        | GENERIC_VERB_TERMS | TEMPORAL_TERMS
        | {"looking", "look", "seek", "seeking", "help", "please", "someone", "somebody"}
    )
    concepts = {
        t[:6]
        for t in terms
        if t not in excluded
        and t not in set(_GENDER_TERMS)
        and not _AGE_TOKEN_RE.fullmatch(t)
        and len(t) >= 3
    }
    # QueryPlan filters are specificity too: "senior rust engineers, remote, 5+
    # years" has one trait term but three real constraints.
    lower = query_text.lower()
    if re.search(r"\b(senior|junior|staff|principal|sr\.?|lead|entry[- ]level)\b", lower):
        concepts.add("seniority")
    if re.search(r"\b(remote|hybrid|on[- ]?site|in[- ]office)\b", lower):
        concepts.add("remotepref")
    if re.search(r"\d{1,2}\+?\s*years?\b", lower):
        concepts.add("yearsreq")
    return len(concepts) < 2



