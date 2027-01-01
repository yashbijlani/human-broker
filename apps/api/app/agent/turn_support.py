"""Pure turn-support helpers shared by the engine.

Streaming emitters, deterministic reply copy, grounded reason/evidence formatting and
safe prompt compaction live here so engine.py stays focused on orchestration.
"""

import re

from app.agent.safety import sanitize_untrusted
from app.models.entities import Profile

# The ranking call used to send both full profiles: ~26k characters for a ten-person ask, which
# is why a flash model needed eight seconds. A compact structured view carries the matching
# signal at a fraction of the tokens.
CANDIDATE_FIELD_CHARS = 90

OUT_OF_SCOPE_REPLY = (
    "I'm your agent for two things: getting to know you, and finding people worth your time. "
    "General questions and tasks aren't part of that, so I'll leave them aside.\n\n"
    "Tell me something about yourself — what you work on, what you care about, who you'd like "
    "to meet — and I'll put it to work."
)

DISALLOWED_REPLY = (
    "I won't help find people for that. I only arrange introductions you could explain "
    "to the other person."
)

GREETING_REPLY = (
    "Hello. I keep a private profile of what matters about you, and I use it to find people "
    "whose agents I can approach for an introduction — with your approval on every one.\n\n"
    "Start wherever is easiest: what you're working on, what you're good at, or who you'd "
    "like to meet."
)

CAPABILITIES_REPLY = (
    "Here's what I can do for you:\n\n"
    "- **Learn about you** — tell me who you are; I keep a private profile and use it for "
    "matching. You approve exactly what other agents see.\n"
    "- **Find people** — friends and peers, sparring or activity partners, collaborators, "
    "and co-founders or business partners, matched on fit rather than just similarity.\n"
    "- **Hiring, both ways** — find candidates whose experience fits a role, or find a job "
    "that fits you. Opt in under Account.\n"
    "- **Dating introductions** — matched on the preferences and dealbreakers you state. "
    "Opt in under Account.\n"
    "- **Manage your inbox** — ask me to rank, filter or summarize incoming requests by "
    "what matters to you, and I re-order them.\n"
    "- **Broker introductions** — I draft every outreach and nothing is sent until you "
    "approve it. Once both sides accept, you two talk directly.\n\n"
    "Start with something about yourself — or just tell me who you'd like to meet."
)


async def emit_stage(on_stage, stage: str) -> None:
    """Progress for the streaming UI. A broken listener must never break the turn."""
    if on_stage is None:
        return
    try:
        await on_stage(stage)
    except Exception:
        return


async def emit_token(on_token, fragment: str) -> None:
    """A streamed reply fragment. Same contract as emit_stage: never break the turn."""
    if on_token is None or not fragment:
        return
    try:
        await on_token(fragment)
    except Exception:
        return


def trim_sentences(text: str, max_sentences: int = 2) -> str:
    """Deterministic brevity: cap a model-written summary at N sentences in code,
    not by hoping the prompt's 'be brief' instruction held."""
    parts = [
        part.strip()
        for part in re.split(r"(?<=[.!?])\s+", (text or "").strip())
        if part.strip()
    ]
    return " ".join(parts[:max_sentences]) if parts else (text or "")


def short_reason(cand: dict) -> str:
    """One grounded sentence: confirmed location, then the concrete terms that matched."""
    from app.agent.text import GENERIC_VERB_TERMS, extract_location, normalize_term

    confirmation = extract_location(cand.get("profile_markdown", ""))
    seen: set[str] = set()
    terms: list[str] = []
    for term in cand.get("matched_terms") or []:
        key = normalize_term(term)
        if not key or key in seen or key in GENERIC_VERB_TERMS:
            continue
        seen.add(key)
        terms.append(term.strip())
    if confirmation and terms:
        return f"Based in {confirmation}; also mentions {', '.join(terms[:3])}."
    if confirmation:
        return f"Based in {confirmation}."
    if terms:
        return f"Mentions {', '.join(terms[:3])}."
    return "Profile overlaps with what you asked for."


def evidence_lines(markdown: str, matched_terms) -> list[str]:
    """Verbatim lines from the redacted profile that contain a matched term."""
    out: list[str] = []
    seen: set[str] = set()
    lines: list[str] = []
    for raw in (markdown or "").splitlines():
        line = raw.strip()
        if not line or line.startswith(("#", ">")):
            continue
        content = line.lstrip("-*• ").strip()
        lowered = content.lower()
        # Template scaffolding is never evidence about the person.
        if lowered.startswith(("_share your", "_tell your", "_describe")):
            continue
        if content.startswith("_") and content.endswith("_") and len(content) > 1:
            continue
        if "is building their personal knowledge profile" in lowered:
            continue
        lines.append(content)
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


def compact_items(values, limit: int, item_chars: int = CANDIDATE_FIELD_CHARS) -> list[str]:
    out: list[str] = []
    for value in (values or [])[:limit]:
        text = str(value).strip()
        if text:
            out.append(text[:item_chars])
    return out


def profile_summary_snippet(markdown: str, limit: int = 240) -> str:
    """The prose summary only — enough for nuance, not the whole document."""
    match = re.search(r"^##\s+Summary\s*$", markdown or "", re.MULTILINE)
    text = markdown[match.end() :] if match else (markdown or "")
    following = re.search(r"^##\s+", text, re.MULTILINE)
    if following:
        text = text[: following.start()]
    return " ".join(text.split())[:limit]


def profile_gender(markdown: str) -> str:
    """A stated gender from `profile.md`; blank when the person never said."""
    match = re.search(
        r"^\s*gender\s*:\s*(woman|man|non[\s-]?binary|genderqueer|genderfluid|agender|female|male|other)\b",
        markdown or "",
        re.IGNORECASE | re.MULTILINE,
    )
    if not match:
        return ""
    raw = re.sub(r"\s+", "-", re.sub(r"non[\s-]?binary", "non-binary", match.group(1).lower()))
    return {
        "female": "woman", "male": "man", "non-binary": "other",
        "genderqueer": "other", "genderfluid": "other", "agender": "other",
    }.get(raw, raw)


def compact_sender(profile: Profile) -> dict:
    """The matching signal from the sender's profile, without the prose.

    The full Markdown is read by humans and by the wiki; ranking only needs the typed fields.
    """
    data = profile.structured_data or {}
    return {
        "headline": (profile.headline or "")[:200],
        "summary": profile_summary_snippet(profile.profile_markdown, 300),
        "location": str(data.get("location") or "")[:80],
        "gender": profile_gender(profile.profile_markdown),
        "interests": compact_items(data.get("interests"), 4),
        "skills": compact_items(data.get("skills"), 4),
        "goals": compact_items(data.get("goals"), 3),
        "personality": compact_items(data.get("personality"), 3),
        "preferences": compact_items(data.get("preferences"), 2),
        "looking_for": compact_items(data.get("looking_for"), 3),
    }


def compact_candidate(candidate: dict) -> dict:
    data = candidate.get("structured") or {}
    return {
        "user_id": candidate["user_id"],
        "display_name": sanitize_untrusted(candidate["display_name"], 80),
        "headline": sanitize_untrusted(candidate["headline"] or "", 160),
        "summary": sanitize_untrusted(candidate.get("profile_summary") or "", 240),
        "location": str(data.get("location") or "")[:80],
        "gender": candidate.get("gender") or "",
        "interests": [
            sanitize_untrusted(v, CANDIDATE_FIELD_CHARS)
            for v in compact_items(data.get("interests"), 4)
        ],
        "skills": [
            sanitize_untrusted(v, CANDIDATE_FIELD_CHARS)
            for v in compact_items(data.get("skills"), 4)
        ],
        "goals": [
            sanitize_untrusted(v, CANDIDATE_FIELD_CHARS)
            for v in compact_items(data.get("goals"), 2)
        ],
        "matched_terms": [
            sanitize_untrusted(v, 40) for v in (candidate.get("matched_terms") or [])[:5]
        ],
        "looking_for": [
            sanitize_untrusted(v, CANDIDATE_FIELD_CHARS)
            for v in compact_items(data.get("looking_for"), 2)
        ],
        "recipient_fit": candidate.get("recipient_fit"),
        "ranking_score": candidate.get("ranking_score"),
        "matched_intent_kind": candidate.get("matched_intent_kind"),
    }

# ---------------------------------------------------------- self-update utterances
# A chat turn that restates who the human wants to meet ("change my preferences,
# I want to meet a life partner instead of new friends") is a profile write, not
# a search. The engine rewrites the Preferences section deterministically from
# the extracted phrase instead of trusting the ingest model to preserve wording.

_SELF_UPDATE_TRIGGERS = (
    r"\b(change|update|edit|fix|revise)\s+(my\s+)?(preferences?|profile)\b",
    r"\b(change|update)\s+what\s+i'?m\s+looking\s+for\b",
    r"\bfrom\s+now\s+on\b",
    r"\bi\s+(prefer|want|wanna|would\s+like)\s+to\s+(meet|date|find|connect\s+with)\b",
    r"\bi\s+prefer\b",
    r"\bstop\s+(showing|matching|sending)\s+me\b",
    r"\bupdate\s+that\b",
)

_DATING_WORDS = (
    "life partner", "partner", "dating", "relationship", "romantic",
    "girlfriend", "boyfriend", "spouse", "wife", "husband", "marry",
    "marriage", "soulmate", "to date",
)
_NON_DATING_WORDS = (
    "business", "coworker", "co-founder", "cofounder", "collaborator",
    "hiring", "job", "work partner", "writing partner", "music partner",
)


def _clean_desired(raw: str) -> str:
    obj = " ".join((raw or "").split()).strip(" .!?,;:")
    obj = re.sub(r"^(to\s+)?(meet|date|find|connect\s+with)\s+", "", obj, flags=re.I)
    return obj[:160]


def detect_self_update(text: str) -> dict | None:
    """Return {desired, bullet, is_dating, mixed_search} for explicit preference
    rewrites, else None. `mixed_search` means the same turn also asks to find
    people, so the engine learns first and may then search with the new prefs."""
    if not text or not text.strip():
        return None
    lower = " ".join(text.lower().split())
    if not any(re.search(pat, lower) for pat in _SELF_UPDATE_TRIGGERS):
        return None
    desired = ""
    verb = "meet"
    for pat, v in (
        (r"\bmeet\s+([^,.;]+?)(?:\s+instead\s+of\b|\s+rather\s+than\b|$)", "meet"),
        (r"\blooking\s+for\s+([^,.;]+?)(?:\s+instead\s+of\b|\s+rather\s+than\b|$)", "looking"),
        (r"\bdate\s+([^,.;]+?)(?:\s+instead\s+of\b|\s+rather\s+than\b|$)", "meet"),
        (r"\bconnect\s+with\s+([^,.;]+?)(?:\s+instead\s+of\b|\s+rather\s+than\b|$)", "meet"),
        (r"\bi\s+prefer\s+([^,.;]+?)(?:\s+instead\s+of\b|\s+rather\s+than\b|$)", "meet"),
        (r"\bfind(?: me)?\s+([^,.;]+?)(?:\s+instead of\b|\s+rather than\b|$)", "meet"),
        (r"\bstop\s+(?:showing|matching|sending)\s+me\s+([^,.;]+)$", "stop"),
    ):
        m = re.search(pat, lower)
        if m:
            verb = v
            desired = _clean_desired(m.group(1))
            break
    is_dating = bool(desired) and any(w in desired for w in _DATING_WORDS) and not any(
        w in desired for w in _NON_DATING_WORDS
    )
    if verb == "stop" and desired:
        bullet = f"Does not want to be shown {desired}."
    elif verb == "looking" and desired:
        bullet = f"Looking for {desired}."
    elif desired:
        bullet = f"Wants to meet {desired}."
    else:
        bullet = ""
    mixed_search = bool(
        re.search(r"\b(find\s+me|search\s+for|show\s+me)\b", lower)
    )
    return {
        "desired": desired,
        "bullet": bullet,
        "is_dating": is_dating,
        "mixed_search": mixed_search,
    }


def rewrite_preferences_section(markdown: str, bullet: str) -> tuple[str, bool]:
    """Replace the body of the 'Preferences & Who They Want to Meet' section with
    a single bullet. Appends the section when missing. Returns (markdown, changed)."""
    lines = (markdown or "").splitlines()
    head_idx = None
    for i, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("##") and "preferences" in stripped.lower():
            head_idx = i
            break
    if head_idx is None:
        new_md = (markdown or "").rstrip() + "\n\n## Preferences & Who They Want to Meet\n\n- " + bullet + "\n"
        return new_md, new_md != (markdown or "")
    end = len(lines)
    for j in range(head_idx + 1, len(lines)):
        if lines[j].strip().startswith("## "):
            end = j
            break
    new_lines = lines[: head_idx + 1] + ["", f"- {bullet}", ""] + lines[end:]
    new_md = "\n".join(new_lines)
    if not new_md.endswith("\n"):
        new_md += "\n"
    return new_md, new_md != (markdown or "")

