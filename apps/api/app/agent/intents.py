"""Search-intent taxonomy: classification, rubrics, hard filters, consent gates.

One generic similarity rubric served every search. Peer matching (friends, musicians,
sparring partners) is symmetric and similarity is right there; hiring is asymmetric
(evidence vs requirements), co-founding needs complementarity, dating needs stated
preferences as filters. This module classifies the *search* (deterministically, no model
call), supplies the per-kind prompt blocks, and enforces the deterministic gates:
consent opt-ins, dating gender/age hard filters. The LLM still judges soft fit.
"""

import re
from datetime import date
from typing import Literal

IntentKind = Literal["peer", "dating", "hiring", "cofounder", "collaboration"]
HiringDirection = Literal["find_candidate", "find_job", ""]

INTENT_KINDS: frozenset[str] = frozenset(
    {"peer", "dating", "hiring", "cofounder", "collaboration"}
)

_DATING_RE = re.compile(
    r"\b(date|dating|romantic|girlfriend|boyfriend|wife|husband|spouse|"
    r"relationship|marriage|marry|in love|love life|soulmate)\b"
)
_FIND_JOB_RE = re.compile(
    r"\b(looking for (a |an )?(jobs?|work|roles?)|want (a |an )?(jobs?|work)|"
    r"job seek\w*|unemployed|open to work|need (a |an )?jobs?|"
    r"find (me )?(a |an )?jobs?|find jobs|get (a |an )?job|career change|"
    r"my resume|my cv)\b"
)
_HIRING_RE = re.compile(
    r"\b(hire|hiring|hired|recruit\w*|candidate|candidates|vacancy|"
    r"salary|interview|job description|job posting|open role|open position)\b"
)
_COFOUNDER_RE = re.compile(
    r"\b(co-?founder|cofounder|cofounding|co-founding|startup partner|"
    r"founding partner|business partner to (build|start|launch))\b"
)
_COLLAB_RE = re.compile(
    r"\b(collaborat\w*|band ?member|jam (partner|buddy|session)|"
    r"sparring partner|training partner|gym partner|project partner|"
    r"build (something |a project )?together|work together on|"
    r"writing partner|music partner)\b"
)


def normalize_kind(value: object) -> IntentKind:
    return value if isinstance(value, str) and value in INTENT_KINDS else "peer"  # type: ignore[return-value]


def normalize_direction(value: object) -> HiringDirection:
    return value if value in ("find_candidate", "find_job") else ""  # type: ignore[return-value]


def classify_search_intent(text: str) -> tuple[IntentKind, HiringDirection]:
    """Deterministic kind + hiring direction for a free-text search ask."""
    lower = (text or "").lower()
    if _DATING_RE.search(lower):
        return "dating", ""
    if _FIND_JOB_RE.search(lower):
        return "hiring", "find_job"
    if _HIRING_RE.search(lower):
        return "hiring", "find_candidate"
    if _COFOUNDER_RE.search(lower):
        return "cofounder", ""
    if _COLLAB_RE.search(lower):
        return "collaboration", ""
    return "peer", ""


_PEER_SIGNAL_RE = re.compile(
    r"\b(friends?|friendship|companions?|buddy|buddies|mentors?|mentee|investors?|"
    r"network\w*|community|hobb(?:y|ies)|activity partners?|people to (?:meet|hang)|"
    r"meet people|social)\b",
    re.IGNORECASE,
)
_MULTI_SPLIT_RE = re.compile(
    r"\s*(?:,|;|&|\band\b|\bplus\b|\balso\b|\bor\b)\s*",
    re.IGNORECASE,
)


def mentioned_intent_kinds(text: str) -> set[str]:
    """Every intent family named in a piece of free text (deterministic)."""
    lower = (text or "").lower()
    kinds: set[str] = set()
    if _DATING_RE.search(lower):
        kinds.add("dating")
    if _FIND_JOB_RE.search(lower) or _HIRING_RE.search(lower):
        kinds.add("hiring")
    if _COFOUNDER_RE.search(lower):
        kinds.add("cofounder")
    if _COLLAB_RE.search(lower):
        kinds.add("collaboration")
    if _PEER_SIGNAL_RE.search(lower):
        kinds.add("peer")
    return kinds


def split_multi_intent_query(text: str) -> list[tuple[IntentKind, HiringDirection, str]]:
    """Split a mixed ask ("friends, partners, investors") into per-intent subqueries.

    A normal sentence with one search ask stays a single variant (the full text is
    preserved). Segments only count when they independently name an intent or a
    clear peer target; filler conjunctions ("and remote") never split a query.
    """
    raw = (text or "").strip()
    if not raw:
        kind, direction = classify_search_intent(raw)
        return [(kind, direction, raw)]
    parts = [part.strip(" .,;") for part in _MULTI_SPLIT_RE.split(raw) if part.strip(" .,;")]
    signalled: list[tuple[IntentKind, HiringDirection, str]] = []
    for part in parts:
        kind, direction = classify_search_intent(part)
        if kind != "peer" or direction or _PEER_SIGNAL_RE.search(part):
            signalled.append((kind, direction, part))
    deduped: list[tuple[IntentKind, HiringDirection, str]] = []
    seen: set[tuple[str, str, str]] = set()
    for kind, direction, part in signalled:
        key = (kind, direction, part.lower())
        if key in seen:
            continue
        seen.add(key)
        deduped.append((kind, direction, part))
    if len(deduped) >= 2:
        return deduped
    kind, direction = classify_search_intent(raw)
    return [(kind, direction, raw)]


# --- Per-kind prompt blocks ---------------------------------------------------

SENDER_RUBRIC: dict[str, str] = {
    "peer": (
        "This is a peer connection: rank on shared interests, compatible working/social "
        "style, and genuine mutual interest in each other."
    ),
    "dating": (
        "This is a dating introduction. Rank on how well each candidate fits the stated "
        "dating preferences (who they are looking for, lifestyle fit, seriousness of "
        "intent where stated) — not on how similar they are to the sender. Respect every "
        "stated dealbreaker: a candidate who breaks one does not match."
    ),
    "hiring": (
        "This is a hiring search. Rank on evidence in the profile that the person can do "
        "the described work: concrete skills, tools, roles held, and outcomes. Seniority "
        "and domain match matter more than shared hobbies. Someone with no relevant "
        "evidence does not match, however personable."
    ),
    "cofounder": (
        "This is a co-founder search. Rank on COMPLEMENTARITY: candidates whose skills, "
        "domain and experience fill the gaps in the sender's profile (technical vs "
        "commercial, builder vs operator) while sharing values and commitment to building "
        "something. Penalize near-duplicates of the sender — two people with the same "
        "skillset are a weaker founding team than a complementary pair."
    ),
    "collaboration": (
        "This is a collaboration/project search. Rank on complementary craft skills and "
        "evidence they actually do the shared activity (play, train, build, write), plus "
        "compatible availability and location where stated."
    ),
}

RECIPIENT_RUBRIC: dict[str, str] = {
    "peer": (
        "Judge this as a peer introduction: shared interests, compatible style, and "
        "relevance to what your owner asked to find."
    ),
    "dating": (
        "Judge this as a DATING introduction. Score how well the sender fits your owner's "
        "stated dating preferences (attraction factors they named, lifestyle, intent "
        "serious vs casual, dealbreakers). Similarity of hobbies alone is not a good "
        "match; a stated dealbreaker blocks a high score. Note in the explanation how "
        "their intent aligns with your owner's."
    ),
    "hiring": (
        "Judge this as a HIRING introduction. Score how well the sender's evidence "
        "(skills, roles, outcomes in their shared profile) fits what your owner is "
        "hiring for — or, if your owner is the candidate, how well this opportunity "
        "fits their stated goals. Concrete evidence beats enthusiasm; score low when "
        "the profile shows no relevant capability."
    ),
    "cofounder": (
        "Judge this as a CO-FOUNDER introduction. Score complementarity: does this "
        "person bring what your owner lacks (skills, domain, operator experience) while "
        "sharing values and commitment? Penalize a near-duplicate of your owner — same "
        "skills, same background — even if you have a lot in common with them."
    ),
    "collaboration": (
        "Judge this as a COLLABORATION introduction. Score complementary craft skills, "
        "evidence they really do the shared activity, and compatible working style and "
        "availability."
    ),
}


def sender_rubric(kind: str) -> str:
    return SENDER_RUBRIC.get(normalize_kind(kind), SENDER_RUBRIC["peer"])


def recipient_rubric(kind: str) -> str:
    return RECIPIENT_RUBRIC.get(normalize_kind(kind), RECIPIENT_RUBRIC["peer"])


# --- Consent gates + hard filters --------------------------------------------


def _get(user: object, field: str, default: object = False) -> object:
    value = getattr(user, field, default)
    return default if value is None else value


def intent_allows_recipient(kind: str, direction: str, recipient: object) -> bool:
    """Consent gate: some kinds of introduction are opt-in on the receiving side.

    Find-job intros stay open (reaching out for work is ordinary application behaviour,
    and the recipient can decline). Dating and recruiter-to-candidate intros require the
    recipient to have opted in. Synthetic demo profiles are fictional opt-in population.
    """
    kind = normalize_kind(kind)
    if bool(_get(recipient, "is_synthetic", False)):
        return True
    if kind == "dating":
        return bool(_get(recipient, "dating_open", False))
    if kind == "hiring" and normalize_direction(direction) == "find_candidate":
        return bool(_get(recipient, "open_to_recruiter_contact", False))
    return True


def consent_recall_predicate(kind: str, direction: str, user_model):
    """SQL mirror of intent_allows_recipient for recall shaping.

    Returns a WHERE clause keeping only recipients who could pass the
    consent gate (opted-in flag, or synthetic population), or None for
    ungated intents. Recall-only: candidate_passes_hard_filters and the
    dispatch recheck in prepare_outreach remain authoritative.
    """
    from sqlalchemy import or_

    kind = normalize_kind(kind)
    if kind == "dating":
        return or_(user_model.dating_open.is_(True), user_model.is_synthetic.is_(True))
    if kind == "hiring" and normalize_direction(direction) == "find_candidate":
        return or_(
            user_model.open_to_recruiter_contact.is_(True),
            user_model.is_synthetic.is_(True),
        )
    return None


_DECADE_AGE_RE = re.compile(
    r"\bin (?:her|his|their|your) (20|30|40|50)s\b|\baged? (?:in )?(?:the )?(20|30|40|50)s\b"
)
_RANGE_AGE_RE = re.compile(
    r"\b(?:aged?|between|from)\s*(\d{2})\s*(?:-|to|and)\s*(\d{2})\b"
    r"|\b(\d{2})\s*(?:-|–|to)\s*(\d{2})\s*(?:years old|yo)\b"
)


def extract_age_range(text: str) -> tuple[int, int] | None:
    """Age band named in a dating query ("in her 30s", "aged 25-35"). None if unnamed."""
    lower = (text or "").lower()
    m = _DECADE_AGE_RE.search(lower)
    if m:
        decade = int(next(g for g in m.groups() if g))
        return decade, decade + 9
    m = _RANGE_AGE_RE.search(lower)
    if m:
        lo, hi = (int(g) for g in m.groups() if g)
        return (min(lo, hi), max(lo, hi)) if lo != hi else None
    return None


def age_on(dob: object, today: date | None = None) -> int | None:
    if dob is None:
        return None
    today = today or date.today()
    years = today.year - dob.year - ((today.month, today.day) < (dob.month, dob.day))
    return years


def candidate_passes_hard_filters(
    kind: str,
    direction: str,
    query_text: str,
    recipient: object,
    candidate_gender: str = "",
    wanted_genders: frozenset[str] = frozenset(),
    sender_gender: str = "",
    sender_age: int | None = None,
    recipient_prefs_text: str = "",
) -> bool:
    """Deterministic pass/fail before scoring. Unknowns pass; known mismatches fail.

    Dating also enforces mutual preference: when the recipient's stated
    preferences name a gender or age band and the sender's are known and
    outside it, the intro would be declined on sight — filter it here.
    """
    if not intent_allows_recipient(kind, direction, recipient):
        return False
    if normalize_kind(kind) != "dating":
        return True
    dob = _get(recipient, "date_of_birth", None)
    age = age_on(dob)  # type: ignore[arg-type]
    if age is not None and age < 18:
        return False
    if wanted_genders and candidate_gender and candidate_gender not in wanted_genders:
        return False
    band = extract_age_range(query_text)
    if band and age is not None and not (band[0] <= age <= band[1]):
        return False
    if recipient_prefs_text:
        from app.agent.text import query_genders

        wanted = query_genders(recipient_prefs_text)
        if wanted and sender_gender and sender_gender not in wanted:
            return False
        prefs_band = extract_age_range(recipient_prefs_text)
        if prefs_band and sender_age is not None and not (prefs_band[0] <= sender_age <= prefs_band[1]):
            return False
    return True


def candidate_passes_query_filters(criteria: object, profile: object) -> bool:
    """QueryPlan hard filters against typed profile fields. Unknowns pass."""
    if criteria is None or profile is None:
        return True
    seniority = (getattr(criteria, "seniority", "") or "").strip().lower()
    cand_sen = (getattr(profile, "seniority", None) or "").strip().lower() if hasattr(profile, "seniority") else ""
    if seniority and cand_sen and cand_sen != seniority:
        # staff satisfies a senior ask and vice versa is a mismatch only downward
        if not (seniority == "senior" and cand_sen == "staff"):
            return False
    remote = (getattr(criteria, "remote", "") or "").strip().lower()
    cand_remote = (getattr(profile, "remote_preference", None) or "").strip().lower() if hasattr(profile, "remote_preference") else ""
    if remote and cand_remote and cand_remote not in (remote, "any"):
        return False
    min_years = getattr(criteria, "min_years", None)
    years = getattr(profile, "years_experience", None) if hasattr(profile, "years_experience") else None
    if min_years is not None and years is not None and years < min_years:
        return False
    availability = (getattr(criteria, "availability", "") or "").strip().lower()
    cand_avail = (getattr(profile, "availability", None) or "").strip().lower() if hasattr(profile, "availability") else ""
    if availability == "available_now" and cand_avail and cand_avail != "available_now":
        return False
    location = (getattr(criteria, "location", "") or "").strip().lower()
    if location:
        structured = getattr(profile, "structured_data", None) or {}
        haystack = " ".join([
            str(structured.get("location") or ""),
            str(getattr(profile, "headline", "") or ""),
            str(getattr(profile, "profile_markdown", "") or "")[:2000],
        ]).lower()
        if haystack.strip() and location not in haystack:
            return False
    must = getattr(criteria, "must_skills", None) or []
    if must:
        structured = getattr(profile, "structured_data", None) or {}
        skills = " ".join(str(s).lower() for s in (structured.get("skills") or []))
        haystack = (skills + " " + str(getattr(profile, "profile_markdown", "") or "")[:2000]).lower()
        if haystack.strip() and not any(str(m).lower()[:6] in haystack for m in must):
            return False
    return True


# --- Elicitation --------------------------------------------------------------

_JOB_SEEK_HINT = re.compile(
    r"\b(looking for (a |an )?(jobs?|work|roles?)|want (a |an )?(jobs?|work)|"
    r"unemployed|open to work|career change|new job|job hunt\w*)\b"
)
_DATING_HINT = _DATING_RE
_COFOUNDER_HINT = _COFOUNDER_RE


def missing_profile_facts(profile: object) -> list[str]:
    """Structured facts the agent still lacks, in the order worth asking about."""
    data = getattr(profile, "structured_data", None) or {}
    markdown = getattr(profile, "profile_markdown", "") or ""
    missing: list[str] = []
    if not str(data.get("location") or "").strip():
        missing.append("location")
    if not data.get("skills"):
        missing.append("skills")
    if not data.get("looking_for"):
        missing.append("looking_for")
    if not data.get("interests") and not markdown.strip():
        missing.append("interests")
    return missing


def elicitation_question(user: object, profile: object, user_text: str, recent_assistant_texts=()) -> str:
    """One natural follow-up for a still-missing fact, keyed to what the human hinted at.

    Phrasing rotates by profile version so the same opener does not repeat
    verbatim on every turn, and a fact already asked about in recent assistant
    messages is not re-asked until the human answers it.
    """
    missing = missing_profile_facts(profile)
    if not missing:
        return ""
    text = (user_text or "").lower()
    version = int(getattr(profile, "version", 0) or 0)

    candidates: list[tuple[str, tuple[str, ...]]] = []
    if "location" in missing and _JOB_SEEK_HINT.search(text):
        candidates.append(("location", (
            "Quick one so I search well — where are you based, and roughly what kind of role are you aiming for?",
            "Where are you based, and roughly what kind of role are you aiming for? That helps me search better.",
            "To search well — where are you based, and what kind of role are you aiming for?",
            "Where are you based, and what work are you hoping to find?",
        )))
    if "looking_for" in missing and _DATING_HINT.search(text):
        candidates.append(("looking_for", (
            "Quick one so I search well — are you hoping for something serious, casual dating, or just meeting people?",
            "Are you hoping for something serious, casual dating, or just meeting people?",
            "What are you in the mood for — something serious, casual dating, or just meeting people?",
            "For dating, are you hoping for something serious, casual dating, or just meeting people?",
        )))
    if "skills" in missing and (_JOB_SEEK_HINT.search(text) or _COFOUNDER_HINT.search(text)):
        candidates.append(("skills", (
            "Quick one so I search well — what's your strongest skill or the work you're known for?",
            "What's your strongest skill, or the work you're known for?",
            "If someone asked what you do best, what would you say — your strongest skill or signature work?",
            "Your strongest skill would really help me search — what are you known for?",
        )))
    if "location" in missing and _DATING_HINT.search(text):
        candidates.append(("location", (
            "Quick one so I search well — where are you based? Distance matters a lot for this.",
            "Where are you based? For dating, distance matters a lot.",
            "Quick check — where are you based? Nearby matches will rank higher.",
            "Where are you based? It changes who shows up for dating searches.",
        )))
    if "location" in missing:
        candidates.append(("location", (
            "Quick one so I search well — where are you based?",
            "Where are you based?",
            "Quick check — where are you based?",
            "Where are you based? It helps me prioritize nearby people.",
        )))
    if "looking_for" in missing:
        candidates.append(("looking_for", (
            "Quick one so I search well — who are you hoping to meet?",
            "Who are you hoping to meet?",
            "What kind of people are you hoping to meet?",
            "Who would you like me to look for?",
        )))

    asked_markers = {
        "location": ("where are you based", "where are you located", "what city", "where do you live"),
        "skills": ("strongest skill", "known for", "do best"),
        "looking_for": ("hoping to meet", "serious, casual", "kind of people are you hoping"),
    }
    recent = " ".join(recent_assistant_texts or ()).lower()
    for fact, variants in candidates:
        if recent and any(marker in recent for marker in asked_markers.get(fact, ())):
            continue
        return variants[version % len(variants)]
    return ""
