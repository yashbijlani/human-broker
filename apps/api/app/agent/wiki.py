from datetime import datetime, timezone
import asyncio
import hashlib
import logging
from pathlib import Path
import re
from typing import TYPE_CHECKING, Literal
from uuid import UUID

from app.agent.protocol import (
    ProfileFact,
    ProfilePatchOperation,
    ProfileStructuredData,
    WikiPatchResult,
    WikiSynthesisResult,
)
from app.agent.storage import (
    DiskWikiStorage,
    NoopWikiStorage,
    S3WikiStorage,
    WikiStorage,
    build_s3_client,
)
from app.agent.text import extract_domains, extract_location
from app.ai.provider import ChatMessage
from app.core.config import get_settings

logger = logging.getLogger(__name__)

if TYPE_CHECKING:
    from app.ai.gateway import AIGateway

MAX_BULLETS_PER_SECTION = 8
MAX_PROFILE_CHARS = 5500

FactCategory = Literal[
    "skills",
    "interests",
    "goals",
    "personality",
    "preferences",
    "looking_for",
]

WIKI_SCHEMA_DOCUMENT = """# LLM Wiki Schema for NameOne (`profile.md`)

Adapted from Andrej Karpathy's LLM Wiki pattern (`llm-wiki.md`):
Instead of rediscovering who the user is from raw chat logs on every query, the personal agent incrementally builds and maintains a persistent, compounding Markdown artifact (`profile.md`).

## Three Layers
1. **Raw Sources (`agent_messages` / `raw/conversations.jsonl`)**: Immutable conversation history.
2. **The Wiki (`profile.md`)**: Single unified Markdown document representing the user's background, skills, interests, goals, personality, and connection preferences. This is the artifact shared with other agents (after user approval) when initiating introduction requests.
3. **The Log (`log.md`)**: Chronological append-only record of wiki operations (`ingest`, `query`, `lint`).

## Maintenance Rules (Ingest & Lint)
- **Extend and synthesize, never blindly append**: Integrate new facts into the appropriate section rather than tacking raw chat lines onto the bottom.
- **Deduplicate**: Never store duplicate bullets or repeat the same trait in multiple phrasings.
- **Resolve contradictions**: When the user updates or corrects a fact (e.g., changing city, shifting project focus, revising preferences), replace the superseded claim with the current truth.
- **Location is not an interest**: where the person is based/lives is a background fact — state it in the Summary (e.g. "Based in Jakarta, Indonesia.") and the structured location field. Never list location as a bullet under Interests & Curiosity.
- **Canonical Markdown Sections**:
  - `# <Display Name>`
  - `> <Concise 1-line headline>`
  - `## Summary` — end with a `Gender: woman` / `Gender: man` / `Gender: other` line when the person has stated it (use "other" for non-binary and any other identity). Never infer gender from a name; leave the line out when unknown.
  - `## Background & Skills`
  - `## Interests & Curiosity`
  - `## Current Goals`
  - `## Personality & Working Style`
  - `## Preferences & Who They Want to Meet`

## Budget and Priority
- Keep the whole document under 5,500 characters and each section to at most 8 bullets, one fact each.
- When you must cut to stay in budget, protect durable, connection-relevant facts first: the work they do and where they live, their values and dealbreakers, and who they want to meet.
- Shorten or drop anecdotes, one-off moods, and examples before those. Never invent a new section to make room.
"""

_PLACEHOLDER_PREFIXES = (
    "_share your",
    "_tell your",
    "_describe",
)

# Conversational framing words that carry no profile signal; stripped before comparing
# two bullets so "I love jazz piano" and "Jazz piano" count as the same fact.
_FRAMING_TERMS = {
    "love", "loves", "like", "likes", "enjoy", "enjoys", "prefer", "prefers",
    "interest", "interested", "passionate", "fan", "care", "cares", "value",
    "values", "want", "wants", "hope", "hoping", "looking", "currently", "also",
    "really", "very", "especially", "particularly", "deeply", "truly", "still",
    "new", "recently", "obsessed", "curious", "fascinated", "hobby", "hobbies",
}


def _content_terms(text: str) -> set[str]:
    from app.agent.text import extract_normalized_terms

    return extract_normalized_terms(text) - _FRAMING_TERMS

_CANONICAL_SECTION_MAP: dict[str, FactCategory] = {
    "background & skills": "skills",
    "skills": "skills",
    "background": "skills",
    "interests & curiosity": "interests",
    "interests": "interests",
    "current goals": "goals",
    "goals": "goals",
    "personality & working style": "personality",
    "personality": "personality",
    "preferences & who they want to meet": "looking_for",
    "who they want to meet": "looking_for",
    "preferences": "preferences",
}


def compute_fact_id(category: str, text: str) -> str:
    norm = re.sub(r"\s+", " ", text.strip().lower().strip(" .!?;,"))
    digest = hashlib.sha1(f"{category}:{norm}".encode()).hexdigest()[:10]
    return f"fact-{digest}"


def _is_placeholder_bullet(text: str) -> bool:
    cleaned = text.strip()
    if cleaned.startswith("_") and cleaned.endswith("_"):
        return True
    return any(cleaned.lower().startswith(p) for p in _PLACEHOLDER_PREFIXES)


_BOILERPLATE_SUMMARY = "is building their personal knowledge profile"


def profile_is_complete(profile) -> bool:
    """Discoverability = the owner actually told their agent something.

    Blank profiles carry only the init template: placeholder bullets, the
    boilerplate summary, and the default headline. Anything real — a typed
    fact, a custom headline, or one genuine prose/bullet line — counts.
    """
    data = getattr(profile, "structured_data", None) or {}
    if isinstance(data, dict):
        for key in ("skills", "interests", "goals", "looking_for", "personality", "preferences"):
            values = data.get(key)
            if isinstance(values, list) and any(str(v).strip() for v in values):
                return True
        if str(data.get("location") or "").strip():
            return True

    headline = str(getattr(profile, "headline", "") or "").strip()
    if headline and "on nameone" not in headline.lower():
        return True

    for raw in str(getattr(profile, "profile_markdown", "") or "").splitlines():
        line = raw.strip()
        if not line or line.startswith(("#", ">")):
            continue
        if line.startswith(("-", "*", "•")):
            item = line.lstrip("-*• ").strip()
            if item and not _is_placeholder_bullet(item):
                return True
            continue
        if line.startswith("_") and line.endswith("_"):
            continue
        if _BOILERPLATE_SUMMARY in line.lower():
            continue
        return True
    return False


def profile_completeness_predicate():
    """Coarse SQL pre-filter (OR): never excludes a complete profile.

    The blank template fails every arm: empty structured_data, default
    headline, ~650 chars of placeholders. Python's profile_is_complete()
    stays authoritative in the scoring loop.
    """
    from sqlalchemy import func, or_, cast, String

    from app.models.entities import Profile

    return or_(
        func.length(cast(Profile.structured_data, String)) > 2,
        Profile.headline.not_like("%on NameOne%"),
        func.length(Profile.profile_markdown) > 650,
        Profile.profile_markdown.not_like("%Share your background%"),
    )


def _profile_bullets(markdown: str) -> set[str]:
    """Normalized bullet lines, excluding placeholder prompts."""
    bullets: set[str] = set()
    for line in (markdown or "").splitlines():
        stripped = line.strip()
        if not stripped.startswith(("-", "*", "•")):
            continue
        item = stripped.lstrip("-*• ").strip()
        if not item or _is_placeholder_bullet(item):
            continue
        bullets.add(" ".join(item.lower().split()))
    return bullets


def _profile_prose(markdown: str) -> str:
    """Everything that is not a bullet: display name, headline, and summary prose."""
    lines = [
        line.strip()
        for line in (markdown or "").splitlines()
        if line.strip() and not line.strip().startswith(("-", "*", "•", "#"))
    ]
    return " ".join(" ".join(lines).lower().split())


def profile_gained_facts(current_markdown: str, updated_markdown: str) -> bool:
    """True when an ingest result actually adds or rewrites profile content.

    A model that returns `should_update=true` while handing back the same document is
    discarded: an off-topic turn must never bump the profile version or rewrite the
    artifact other agents read. This is the last of the scope gates, and the only one
    that protects what recipients eventually see.
    """
    if not (updated_markdown or "").strip():
        return False
    if (updated_markdown or "").strip() == (current_markdown or "").strip():
        return False
    if _profile_bullets(updated_markdown) - _profile_bullets(current_markdown):
        return True
    return _profile_prose(updated_markdown) != _profile_prose(current_markdown)


_LOCATION_FACT_RE = re.compile(
    r"^(based|lives|living|located|residing)\s+(in|near|around)\b", re.IGNORECASE
)


def _is_location_fact(text: str) -> bool:
    return bool(_LOCATION_FACT_RE.match((text or "").strip(" .")))


def _append_summary_sentence(markdown: str, sentence: str) -> str:
    lines = markdown.splitlines()
    start = next(
        (i for i, l in enumerate(lines) if l.strip().lower() == "## summary"), None
    )
    if start is None:
        base = markdown.rstrip()
        return (base + f"\n\n## Summary\n{sentence}\n") if base else f"## Summary\n{sentence}\n"
    end = next(
        (j for j in range(start + 1, len(lines)) if lines[j].strip().startswith("## ")),
        len(lines),
    )
    last = end - 1
    while last > start and not lines[last].strip():
        last -= 1
    if last == start:
        lines.insert(start + 1, sentence)
    else:
        sep = "" if lines[last].rstrip().endswith((".", "!", "?")) else "."
        lines[last] = lines[last].rstrip() + sep + " " + sentence
    return "\n".join(lines) + "\n"


def repair_location_facts(markdown: str, data):
    """Move location statements out of Interests & Curiosity into Summary.

    The schema has no location section, so ingest models sometimes park
    "Based in X" under Interests. Location belongs in the Summary prose
    (and the derived structured `location` field), never as an interest.
    """
    moved: list[str] = []
    kept: list[str] = []
    for item in list(getattr(data, "interests", []) or []):
        if _is_location_fact(item):
            loc = item.strip(" .")
            if loc:
                moved.append(loc)
        else:
            kept.append(item)
    if hasattr(data, "interests"):
        data.interests = kept

    out: list[str] = []
    section = ""
    for line in (markdown or "").splitlines():
        stripped = line.strip()
        if stripped.startswith("## "):
            section = stripped[3:].strip().lower()
        if section == "interests & curiosity" and stripped.startswith(("- ", "* ")):
            if _is_location_fact(stripped[2:].strip()):
                continue
        out.append(line)

    md = "\n".join(out)
    for loc in moved:
        sentence = loc if loc.lower().startswith(("based in", "lives in", "living in", "located in", "residing in")) else f"Based in {loc.removesuffix('.')}."
        if not sentence.endswith("."):
            sentence += "."
        if sentence.lower() in md.lower():
            continue
        md = _append_summary_sentence(md, sentence)
    if not md.endswith("\n"):
        md += "\n"
    return md, data


def parse_profile_markdown(
    markdown: str,
) -> tuple[str, str, ProfileStructuredData, dict[str, list[str]]]:
    """Parses an existing `profile.md` into (headline, summary, structured_data, extra_sections)
    so fallback synthesis and manual user edits never lose existing content.
    """
    headline = ""
    summary_lines: list[str] = []
    structured = ProfileStructuredData()
    extra_sections: dict[str, list[str]] = {}

    current_section: str | None = None
    for raw_line in (markdown or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("# "):
            current_section = None
            continue
        if line.startswith("> ") and not headline and current_section is None:
            headline = line[2:].strip()
            continue
        if line.startswith("## "):
            current_section = line[3:].strip()
            continue

        if current_section is None:
            continue

        sec_lower = current_section.lower()
        if sec_lower == "summary":
            if not line.startswith("- "):
                summary_lines.append(line)
            else:
                bullet = line[2:].strip()
                if not _is_placeholder_bullet(bullet):
                    summary_lines.append(bullet)
            continue

        category = _CANONICAL_SECTION_MAP.get(sec_lower)
        if category is not None:
            bullet = line[2:].strip() if line.startswith("- ") else line
            if bullet and not _is_placeholder_bullet(bullet):
                if category == "interests" and _is_location_fact(bullet):
                    continue
                target = getattr(structured, category)
                if bullet not in target:
                    target.append(bullet)
        else:
            extra_sections.setdefault(current_section, []).append(raw_line)

    summary = " ".join(summary_lines).strip()
    if headline.lower().startswith("member on human broker represented by"):
        headline = ""
    if summary.endswith("is building their personal knowledge profile through conversations with their agent."):
        summary = ""

    return headline, summary, structured, extra_sections


def hydrate_structured_from_markdown(
    current_markdown: str,
    current_structured: dict | ProfileStructuredData | None,
) -> tuple[str, str, ProfileStructuredData, dict[str, list[str]]]:
    """Combines `current_structured` and `current_markdown` without data loss."""
    base = (
        current_structured.model_copy(deep=True)
        if isinstance(current_structured, ProfileStructuredData)
        else ProfileStructuredData.model_validate(current_structured or {})
    )
    md_headline, md_summary, md_structured, extra_sections = parse_profile_markdown(
        current_markdown
    )

    for cat in ("skills", "interests", "goals", "personality", "preferences", "looking_for"):
        existing_list: list[str] = getattr(base, cat)
        existing_list[:] = [x for x in existing_list if not _is_placeholder_bullet(x)]
        for item in getattr(md_structured, cat):
            norm = item.strip(" .!?;,").lower()
            if norm and not any(
                norm == e.strip(" .!?;,").lower() for e in existing_list
            ):
                existing_list.append(item)

    # `preferences` has no dedicated Markdown section: fold it into the single rendered
    # "Preferences & Who They Want to Meet" section so the round-trip is lossless.
    for item in list(base.preferences):
        norm = item.strip(" .!?;,").lower()
        if norm and not any(norm == x.strip(" .!?;,").lower() for x in base.looking_for):
            base.looking_for.append(item)
    base.preferences = []

    # Ensure every active bullet is represented in the fact ledger
    sync_fact_ledger(base, source_message_id=None)
    derive_typed_fields(base, current_markdown, md_headline, md_summary)
    return md_headline, md_summary, base, extra_sections


def _self_description_text(
    data: ProfileStructuredData,
    headline: str = "",
    summary: str = "",
) -> str:
    """Text describing the person themselves (not who they want to meet).

    `looking_for`/`preferences` describe the counterpart, so including them would tag a
    designer who wants to meet systems engineers as a systems engineer.
    """
    return " ".join(
        [
            headline,
            summary,
            *data.skills,
            *data.interests,
            *data.personality,
        ]
    )


def derive_typed_fields(
    data: ProfileStructuredData,
    context_text: str,
    headline: str = "",
    summary: str = "",
) -> None:
    """Derives `location` and `domains` so the typed matching index always reflects what the
    user actually approved. Location considers the whole document; domains only self-description.
    """
    if not context_text.strip():
        data.location = ""
        data.domains = []
        return
    data.location = extract_location(context_text)
    data.domains = extract_domains(_self_description_text(data, headline, summary))


def sync_fact_ledger(
    data: ProfileStructuredData,
    source_message_id: str | None = None,
) -> None:
    """Synchronizes the active lists on `ProfileStructuredData` with `data.facts` ledger.

    Facts that leave a list (superseded corrections or budget compaction) are retained in the
    ledger with `status="superseded"` so history is never silently destroyed.
    """
    by_id: dict[str, ProfileFact] = {f.id: f for f in data.facts}
    active_ids: set[str] = set()

    categories: tuple[FactCategory, ...] = (
        "skills",
        "interests",
        "goals",
        "personality",
        "preferences",
        "looking_for",
    )
    for cat in categories:
        items: list[str] = getattr(data, cat)
        # Register every bullet first, including ones that will be compacted away, so the
        # overflow has a ledger entry to point at.
        for text in items:
            if _is_placeholder_bullet(text):
                continue
            fid = compute_fact_id(cat, text)
            existing = by_id.get(fid)
            if existing is None:
                fact = ProfileFact(
                    id=fid,
                    category=cat,
                    text=text,
                    source_message_ids=[source_message_id] if source_message_id else [],
                    confidence=1.0,
                    status="active",
                )
                data.facts.append(fact)
                by_id[fid] = fact
            else:
                existing.status = "active"
                existing.superseded_by = None
                if source_message_id and source_message_id not in existing.source_message_ids:
                    existing.source_message_ids.append(source_message_id)

        # Enforce the per-section bullet cap. Overflow is *not* destroyed: the bullets leave
        # the rendered document but stay in the ledger as superseded history.
        if len(items) > MAX_BULLETS_PER_SECTION:
            overflow = items[:-MAX_BULLETS_PER_SECTION]
            items[:] = items[-MAX_BULLETS_PER_SECTION:]
            for text in overflow:
                fact = by_id.get(compute_fact_id(cat, text))
                if fact is not None:
                    fact.status = "superseded"
                    fact.superseded_by = None

        for text in items:
            if not _is_placeholder_bullet(text):
                active_ids.add(compute_fact_id(cat, text))

    # Refresh derived typed fields (location & domains) from active facts
    combined_active_text = " ".join(
        text
        for cat in categories
        for text in getattr(data, cat)
    )
    detected_loc = extract_location(combined_active_text)
    data.location = detected_loc
    data.domains = extract_domains(combined_active_text)


def build_initial_profile_markdown(
    display_name: str,
    headline: str = "",
    summary: str = "",
    structured: ProfileStructuredData | None = None,
    extra_sections: dict[str, list[str]] | None = None,
) -> str:
    data = structured or ProfileStructuredData()
    hl = headline or f"Member on NameOne represented by {display_name.split()[0].lower()}-agent"
    summ = (
        summary
        or f"{display_name} is building their personal knowledge profile through conversations with their agent."
    )

    def _bullets(items: list[str], placeholder: str) -> str:
        clean = [
            item
            for item in items[-MAX_BULLETS_PER_SECTION:]
            if item.strip() and not _is_placeholder_bullet(item)
        ]
        if not clean:
            return f"- _{placeholder}_"
        return "\n".join(f"- {item}" for item in clean)

    looking_or_prefs: list[str] = []
    for item in [*data.looking_for, *data.preferences]:
        norm = item.strip(" .!?;,").lower()
        if norm and not any(norm == x.strip(" .!?;,").lower() for x in looking_or_prefs):
            looking_or_prefs.append(item)

    md = (
        f"# {display_name}\n"
        f"> {hl}\n\n"
        f"## Summary\n"
        f"{summ}\n\n"
        f"## Background & Skills\n"
        f"{_bullets(data.skills, 'Share your background, craft, or domain expertise in chat.')}\n\n"
        f"## Interests & Curiosity\n"
        f"{_bullets(data.interests, 'Share topics, hobbies, or ideas you care about.')}\n\n"
        f"## Current Goals\n"
        f"{_bullets(data.goals, 'Tell your agent what you are currently working toward.')}\n\n"
        f"## Personality & Working Style\n"
        f"{_bullets(data.personality, 'Describe how you collaborate, communicate, and think.')}\n\n"
        f"## Preferences & Who They Want to Meet\n"
        f"{_bullets(looking_or_prefs, 'Describe the kinds of people and conversations you value.')}\n"
    )

    if extra_sections:
        for sec_title, lines in extra_sections.items():
            if lines:
                md += f"\n## {sec_title}\n" + "\n".join(lines) + "\n"

    # Compaction safety: if rendered markdown still exceeds MAX_PROFILE_CHARS, trim oldest bullets
    if len(md) > MAX_PROFILE_CHARS:
        trimmed = data.model_copy(deep=True)
        for cat in ("interests", "personality", "preferences", "skills", "goals", "looking_for"):
            lst = getattr(trimmed, cat)
            lst[:] = [item[:300] for item in lst][-4:]
        md = build_initial_profile_markdown(
            display_name=display_name,
            headline=hl,
            summary=summ[:300],
            structured=trimmed,
            extra_sections=None,
        )
    # Linear truncation is a last resort: keep the document valid Markdown rather than cut a
    # bullet in half, but never let it exceed the budget the rest of the system assumes.
    if len(md) > MAX_PROFILE_CHARS:
        md = md[:MAX_PROFILE_CHARS].rsplit("\n", 1)[0]
    return md


def apply_profile_budget(
    markdown: str,
    *,
    display_name: str,
    structured: ProfileStructuredData,
    extra_sections: dict[str, list[str]] | None = None,
) -> str:
    """Enforces MAX_PROFILE_CHARS on model output.

    The prompt asks for a budget, but a provider can ignore it. The 5,500-character ceiling is
    load-bearing (it is what other agents receive and what the UI previews), so it is enforced
    here instead of trusted: over-budget documents are rebuilt from the typed fields, which are
    already capped at 8 bullets per section, keeping the highest-signal lines.
    """
    md = (markdown or "").strip()
    if len(md) <= MAX_PROFILE_CHARS:
        return md
    hl, summ, _, extras = parse_profile_markdown(md)
    return build_initial_profile_markdown(
        display_name=display_name,
        headline=hl,
        summary=summ[:500],
        structured=structured,
        extra_sections=extra_sections or extras,
    )


def format_log_entry(operation: str, detail: str) -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    return f"## [{stamp}] {operation} | {detail}\n"


class PersistentWikiStore:
    """Facade over the configured wiki mirror backend.

    Postgres holds the authoritative `profile.md`; mirror writes are best-effort so a
    full or read-only volume degrades the browsable copy instead of failing a request.
    """

    def __init__(self, backend: WikiStorage | None = None):
        settings = get_settings()
        if backend is not None:
            self.backend: WikiStorage = backend
        elif settings.wiki_storage_backend == "none":
            self.backend = NoopWikiStorage()
        elif settings.wiki_storage_backend == "s3":
            self.backend = S3WikiStorage(
                settings.s3_bucket,
                settings.s3_prefix,
                WIKI_SCHEMA_DOCUMENT,
                client=build_s3_client(settings),
            )
        else:
            self.backend = DiskWikiStorage(settings.wiki_storage_dir, WIKI_SCHEMA_DOCUMENT)

    def user_dir(self, user_id: UUID | str) -> Path:
        try:
            return self.backend.user_dir(user_id)
        except Exception:
            logger.warning("wiki_mirror_unavailable", extra={"user_id": str(user_id)})
            return Path(".")

    async def sync_to_disk(
        self,
        user_id: UUID | str,
        profile_markdown: str,
        wiki_log: str,
    ) -> None:
        try:
            await asyncio.to_thread(self.backend.sync, user_id, profile_markdown, wiki_log)
        except Exception:
            logger.warning("wiki_mirror_sync_failed", extra={"user_id": str(user_id)})

    async def append_raw_message(self, user_id: UUID | str, role: str, content: str) -> None:
        try:
            await asyncio.to_thread(self.backend.append_raw, user_id, role, content)
        except Exception:
            logger.warning("wiki_mirror_append_failed", extra={"user_id": str(user_id)})


WIKI_LOG_MAX_LINES = 300
FACT_SUPERSEDED_PER_CATEGORY = 25
FACT_SOURCE_IDS_MAX = 50


def trim_wiki_log(log: str, max_lines: int = WIKI_LOG_MAX_LINES) -> str:
    """Keep the newest log lines. The log is append-only; without a cap the profile row
    grows forever and is rewritten to disk in full on every turn."""
    lines = (log or "").splitlines()
    if len(lines) <= max_lines:
        return log or ""
    return "\n".join(lines[-max_lines:])


def _cap_fact_ledger(facts: list) -> list:
    """Bound the ledger: newest superseded facts per category, capped provenance."""
    kept: list = []
    superseded_by_category: dict[str, int] = {}
    for fact in reversed(facts):
        if len(fact.source_message_ids) > FACT_SOURCE_IDS_MAX:
            fact.source_message_ids = fact.source_message_ids[-FACT_SOURCE_IDS_MAX:]
        if fact.status == "superseded":
            count = superseded_by_category.get(fact.category, 0)
            if count >= FACT_SUPERSEDED_PER_CATEGORY:
                continue
            superseded_by_category[fact.category] = count + 1
        kept.append(fact)
    kept.reverse()
    return kept


def _attach_provenance(
    data: ProfileStructuredData,
    category: FactCategory,
    text: str,
    source_message_id: str,
) -> None:
    fid = compute_fact_id(category, text)
    for fact in data.facts:
        if fact.id == fid:
            if source_message_id not in fact.source_message_ids:
                fact.source_message_ids.append(source_message_id)
            return
    # The ledger may not contain the fact yet (e.g. first ingest from raw Markdown).
    data.facts.append(
        ProfileFact(
            id=fid,
            category=category,
            text=text,
            source_message_ids=[source_message_id],
            status="active",
        )
    )


def _mark_superseded_facts(
    data: ProfileStructuredData,
    category: FactCategory,
    removed_texts: list[str],
    replacement_text: str,
) -> None:
    if not removed_texts:
        return
    new_id = compute_fact_id(category, replacement_text)
    removed_ids = {compute_fact_id(category, old) for old in removed_texts}
    for fact in data.facts:
        if fact.id in removed_ids or fact.text in removed_texts:
            fact.status = "superseded"
            fact.superseded_by = new_id


def deterministic_profile_ingest(
    display_name: str,
    current_markdown: str,
    current_structured: dict | None,
    user_message: str,
    source_message_id: str | None = None,
) -> WikiSynthesisResult:
    """Non-lossy deterministic synthesizer that parses and preserves existing `profile.md`
    sections while integrating new facts, recording provenance (`source_message_ids`),
    and marking contradicted facts as `superseded` in the fact ledger.
    """
    existing_headline, existing_summary, data, extra_sections = (
        hydrate_structured_from_markdown(current_markdown, current_structured)
    )
    cleaned = user_message.strip()

    # Extract clauses and categorize them cleanly without duplication
    clauses = [
        c.strip(" .")
        for c in re.split(r"(?<=[.!?])\s+|\s*;\s*", cleaned)
        if len(c.strip()) > 3
    ]

    added_notes: list[str] = []

    def _add_unique(
        category: FactCategory,
        item: str,
        replace_predicate=None,
    ) -> bool:
        target: list[str] = getattr(data, category)
        cleaned_item = item.strip(" .!?;,")
        if not cleaned_item:
            return False
        target[:] = [x for x in target if not _is_placeholder_bullet(x)]

        removed: list[str] = []
        if replace_predicate is not None:
            kept: list[str] = []
            for existing in target:
                if replace_predicate(existing):
                    removed.append(existing)
                else:
                    kept.append(existing)
            target[:] = kept

        new_terms = _content_terms(cleaned_item)
        # Cross-category dedupe: the clause buckets below are independent `if`s, so one
        # clause can match several categories ("I build modular synths" → skills AND
        # interests). A fact already stored under any heading must not be stored again
        # under another — the summary would show the same sentence twice.
        if new_terms:
            for other in (
                "skills",
                "interests",
                "goals",
                "personality",
                "preferences",
                "looking_for",
            ):
                if other == category:
                    continue
                for existing in getattr(data, other):
                    ex_terms = _content_terms(existing)
                    if ex_terms and (new_terms <= ex_terms or ex_terms <= new_terms):
                        if source_message_id:
                            _attach_provenance(data, other, existing, source_message_id)
                        return False

        for existing in list(target):
            ex_terms = _content_terms(existing)
            if not new_terms or not ex_terms:
                if cleaned_item.lower() == existing.lower().strip(" .!?;,"):
                    if source_message_id:
                        _attach_provenance(data, category, existing, source_message_id)
                    return False
                continue

            if ex_terms < new_terms:
                # The new clause is strictly more specific: supersede the narrower fact.
                removed.append(existing)
                continue

            overlap = len(new_terms & ex_terms) / len(new_terms | ex_terms)
            if new_terms <= ex_terms or overlap >= 0.8:
                # Same fact restated (possibly with framing words): keep one copy, add provenance.
                if source_message_id:
                    _attach_provenance(data, category, existing, source_message_id)
                return False

        if removed:
            target[:] = [x for x in target if x not in removed]
            _mark_superseded_facts(data, category, removed, cleaned_item)

        target.append(cleaned_item)
        return True

    for clause in clauses:
        lower = clause.lower()
        # Handle explicit corrections ("actually I live in...", "correction: ...", "I no longer...")
        if any(
            w in lower
            for w in (
                "actually",
                "correction",
                "instead of",
                "no longer",
                "switched to",
                "moved to",
            )
        ):
            is_location_change = any(
                w in lower for w in ("moved to", "live in", "based in", "relocated to")
            )
            new_loc = extract_location(clause)
            is_skill_or_work = any(
                w in lower
                for w in (
                    "work",
                    "build",
                    "engineer",
                    "design",
                    "research",
                    "based in",
                    "live in",
                    "moved to",
                    "relocated to",
                    "compiler",
                    "rust",
                    "python",
                )
            )
            target_cat: FactCategory = "skills" if is_skill_or_work else "preferences"

            def _should_replace(
                existing: str,
                _loc_change: bool = is_location_change,
                _new_loc: str = new_loc,
            ) -> bool:
                ex_l = existing.lower()
                if _loc_change or _new_loc:
                    return bool(
                        "based in" in ex_l
                        or "live in" in ex_l
                        or "moved to" in ex_l
                        or extract_location(existing)
                    )
                return False

            if _add_unique(target_cat, clause, replace_predicate=_should_replace):
                if new_loc:
                    data.location = new_loc
                added_notes.append(f"Corrected: {clause[:60]}")
            continue

        if any(
            w in lower
            for w in (
                "looking to meet",
                "want to meet",
                "looking for",
                "connect with",
                "hoping to meet",
                "prefer people",
            )
        ):
            if _add_unique("looking_for", clause):
                added_notes.append("Updated connection preferences")
        if any(
            w in lower
            for w in (
                "goal",
                "working on",
                "building",
                "launching",
                "exploring",
                "trying to",
                "currently",
            )
        ):
            if _add_unique("goals", clause):
                added_notes.append("Updated current goals")
        if any(
            w in lower
            for w in (
                "interested in",
                "love",
                "obsessed with",
                "curious about",
                "enjoy",
                "hobby",
                "fascinated by",
                "into ",
            )
        ):
            if _add_unique("interests", clause):
                added_notes.append("Updated interests")
        if any(
            w in lower
            for w in (
                "i am a",
                "i'm a",
                "im a",
                "background in",
                "experience in",
                "years",
                "engineer",
                "designer",
                "researcher",
                "founder",
                "developer",
                "investor",
                "biologist",
                "architect",
                "rust",
                "python",
                "typescript",
                "react",
                "ml",
                "ai",
                "based in",
                "live in",
            )
        ):
            if _add_unique("skills", clause):
                added_notes.append("Updated background & skills")
        if any(
            w in lower
            for w in (
                "personality",
                "introvert",
                "extrovert",
                "style",
                "prefer deep",
                "async",
                "direct",
                "thoughtful",
                "calm",
                "value",
            )
        ):
            if _add_unique("personality", clause):
                added_notes.append("Updated personality & working style")

    # If the user shared general self-description that didn't hit a specific keyword bucket, store in interests
    if not added_notes and any(w in cleaned.lower() for w in ("i ", "my ", "i'm ", "im ")):
        if _add_unique("interests", cleaned):
            added_notes.append("Integrated new personal note")

    sync_fact_ledger(data, source_message_id=source_message_id)

    if not added_notes:
        return WikiSynthesisResult(
            should_update=False,
            change_summary="No new personal facts to ingest",
            headline=existing_headline,
            updated_profile_markdown=current_markdown,
            structured_data=data,
        )

    # Preserve custom headline/summary unless they were empty or contradicted by a correction
    is_correction = any(n.startswith("Corrected:") for n in added_notes)
    if existing_headline and not is_correction:
        headline = existing_headline
    else:
        headline_parts = []
        if data.skills:
            headline_parts.append(data.skills[-1][:90] if is_correction else data.skills[0][:90])
        elif data.goals:
            headline_parts.append(data.goals[0][:90])
        headline = headline_parts[0] if headline_parts else f"{display_name} — NameOne Profile"

    if existing_summary and not is_correction:
        summary = existing_summary
    else:
        summary_sentences = []
        if data.skills:
            summary_sentences.append(data.skills[-1 if is_correction else 0].rstrip(".") + ".")
        if data.goals:
            summary_sentences.append(data.goals[0].rstrip(".") + ".")
        if data.interests:
            summary_sentences.append(
                "Interested in " + "; ".join(i[:60] for i in data.interests[:2]).rstrip(".") + "."
            )
        summary = (
            " ".join(summary_sentences)
            or f"{display_name}'s evolving knowledge profile maintained by their personal agent."
        )

    new_md = build_initial_profile_markdown(
        display_name=display_name,
        headline=headline,
        summary=summary,
        structured=data,
        extra_sections=extra_sections,
    )
    derive_typed_fields(data, new_md, headline, summary)
    summary_label = ", ".join(dict.fromkeys(added_notes))[:100]
    return WikiSynthesisResult(
        should_update=True,
        change_summary=summary_label,
        headline=headline[:220],
        updated_profile_markdown=new_md,
        structured_data=data,
        agent_reply=(
            f"I've integrated that into your `profile.md` knowledge base ({summary_label}). "
            "Whenever you'd like me to search for compatible people and reach out to their agents, just tell me who you want to meet."
        ),
    )


def _patch_norm(text: str) -> str:
    return text.strip(" .!?;,").lower()


def apply_profile_patch(
    operations: list[ProfilePatchOperation],
    structured: ProfileStructuredData,
) -> ProfileStructuredData:
    """Applies bullet operations to a copy of the prior structured profile."""
    data = structured.model_copy(deep=True)
    for operation in operations:
        items: list[str] = getattr(data, operation.section)
        text = operation.text.strip()[:300]
        match = _patch_norm(operation.match)
        if operation.op == "add":
            if text and not any(_patch_norm(x) == _patch_norm(text) for x in items):
                items.append(text)
        elif operation.op == "replace":
            index = next(
                (
                    i
                    for i, item in enumerate(items)
                    if match and (match in _patch_norm(item) or _patch_norm(item) in match)
                ),
                None,
            )
            if index is None:
                if text and not any(_patch_norm(x) == _patch_norm(text) for x in items):
                    items.append(text)
            elif text:
                items[index] = text
        elif operation.op == "remove" and match:
            items[:] = [x for x in items if match not in _patch_norm(x)]
    return data


async def _try_patch_ingest(
    gateway: "AIGateway",
    *,
    display_name: str,
    current_markdown: str,
    prior_headline: str,
    prior_summary: str,
    prior_structured: ProfileStructuredData,
    extra_sections: dict[str, list[str]],
    history_snippet: str,
    user_message: str,
) -> WikiSynthesisResult | None:
    """First ingest attempt: a few bullet ops instead of a whole-document rewrite.

    Returns None when the turn needs the full synthesis path (structural rewrite, or an
    update the model could not express as operations); the caller then runs that path.
    """
    messages = [
        ChatMessage(
            role="system",
            content=(
                "You maintain a person's `profile.md` on NameOne. Sections: skills, interests, "
                "goals, personality, looking_for. Given the current document and the latest "
                "message, return a small patch: `operations` (at most 8) that add, replace, or "
                "remove bullets. For replace/remove, `match` is a short fragment of the existing "
                "bullet; `text` is the new bullet (under 240 characters, a fact, not prose). "
                "Set `summary` only when the summary prose itself must change, and keep any "
                "`Gender: …` line already in the summary; record a newly stated gender that way, "
                "never guess it. Set `headline` only when it is wrong or the user stated a new one. "
                "If the user shared no new personal facts, `should_update=false` and no operations. "
                "Set `needs_full_rewrite=true` only when the change is structural (reorganizing "
                "sections, rewriting the summary wholesale). `agent_reply`: one or two sentences, "
                "address them as `you`, never third person or by name. When they just shared facts about themselves, acknowledge what you learned and close warmly (e.g. say you will keep an eye out and let them know when someone good turns up) — do not end with another question asking for more profile details."
            ),
        ),
        ChatMessage(
            role="user",
            content=(
                f"Current `profile.md`:\n```markdown\n{current_markdown}\n```\n\n"
                f"Recent Conversation:\n{history_snippet}\n\n"
                f"Latest User Message:\n{user_message}"
            ),
        ),
    ]
    try:
        patch = await gateway.structured_output(messages, WikiPatchResult)
    except Exception:
        return None
    if patch.needs_full_rewrite:
        return None
    if patch.should_update and not patch.operations and patch.summary is None and patch.headline is None:
        return None
    patched = apply_profile_patch(patch.operations, prior_structured)
    markdown = build_initial_profile_markdown(
        display_name=display_name,
        headline=patch.headline or prior_headline,
        summary=patch.summary if patch.summary is not None else prior_summary,
        structured=patched,
        extra_sections=extra_sections,
    )
    return WikiSynthesisResult(
        should_update=patch.should_update,
        change_summary=patch.change_summary or "Updated profile knowledge base",
        headline=patch.headline or prior_headline,
        updated_profile_markdown=markdown,
        structured_data=patched,
        agent_reply=patch.agent_reply,
    )


async def _ingest_turn_into_wiki_inner(
    gateway: "AIGateway",
    display_name: str,
    current_markdown: str,
    current_structured: dict | None,
    user_message: str,
    recent_history: list[dict],
    source_message_id: str | None = None,
) -> WikiSynthesisResult:
    """Uses the LLM (with non-lossy deterministic fallback) to maintain and update the user's
    `profile.md` knowledge base while preserving the structured fact ledger and provenance.
    """
    prior_headline, prior_summary, prior_structured, extra_sections = (
        hydrate_structured_from_markdown(current_markdown, current_structured)
    )
    history_snippet = "\n".join(
        f"{m['role'].upper()}: {m['content']}" for m in recent_history[-6:]
    )
    messages = [
        ChatMessage(
            role="system",
            content=(
                WIKI_SCHEMA_DOCUMENT
                + "\n\nYou are the user's personal AI agent on NameOne maintaining their `profile.md` knowledge base. "
                "Read the current `profile.md`, recent conversation context, and the latest user message. "
                "1. If the user shared new facts, background, skills, interests, goals, personality traits, "
                "connection preferences, or corrected an earlier fact, set `should_update=true` and produce "
                "the complete, updated, deduplicated `updated_profile_markdown` and `structured_data`. "
                "Never repeat duplicate facts, never drop existing unrelated facts, and always overwrite contradicted/outdated facts.\n"
                "Record a stated gender as a `Gender: …` line at the end of the Summary; never guess it. "
                "2. Also write a warm, concise conversational reply (1-2 sentences) in `agent_reply` responding directly to the user. "
                "Address them as `you`; never describe them in the third person or by name. The `profile.md` "
                "is written about them for other agents — do not mirror its voice. When they just shared facts about themselves, acknowledge what you learned and close warmly (e.g. say you will keep an eye out and let them know when someone good turns up) — do not end with another question asking for more profile details."
            ),
        ),
        ChatMessage(
            role="user",
            content=(
                f"User Display Name: {display_name}\n\n"
                f"Current `profile.md`:\n```markdown\n{current_markdown}\n```\n\n"
                f"Recent Conversation:\n{history_snippet}\n\n"
                f"Latest User Message:\n{user_message}"
            ),
        ),
    ]
    try:
        result = await _try_patch_ingest(
            gateway,
            display_name=display_name,
            current_markdown=current_markdown,
            prior_headline=prior_headline,
            prior_summary=prior_summary,
            prior_structured=prior_structured,
            extra_sections=extra_sections,
            history_snippet=history_snippet,
            user_message=user_message,
        )
        if result is None:
            result = await gateway.structured_output(messages, WikiSynthesisResult)
        if result.should_update and not profile_gained_facts(
            current_markdown, result.updated_profile_markdown
        ):
            # The model claimed an update but returned the same document — the usual shape
            # of an off-topic turn. Discard it instead of bumping the version or the ledger.
            result.should_update = False
            result.change_summary = "No new personal facts to ingest"
        if result.should_update:
            if not result.updated_profile_markdown.strip().startswith("#"):
                result.updated_profile_markdown = build_initial_profile_markdown(
                    display_name=display_name,
                    headline=result.headline,
                    structured=result.structured_data,
                    extra_sections=extra_sections,
                )
            # Carry forward prior fact ledger history and reconcile with the updated markdown.
            # Model-supplied facts are discarded: the ledger is derived deterministically so it
            # cannot be fabricated or malformed by the provider.
            result.structured_data.facts = []
            _, _, merged_data, _ = hydrate_structured_from_markdown(
                result.updated_profile_markdown,
                result.structured_data,
            )
            budgeted = apply_profile_budget(
                result.updated_profile_markdown,
                display_name=display_name,
                structured=merged_data,
                extra_sections=extra_sections,
            )
            if budgeted != result.updated_profile_markdown:
                result.updated_profile_markdown = budgeted
                _, _, merged_data, _ = hydrate_structured_from_markdown(
                    budgeted, merged_data
                )
            # Preserve prior superseded facts and existing source_message_ids from prior_structured
            prior_facts = [f for f in prior_structured.facts if f.id and f.text]
            prior_by_id = {f.id: f for f in prior_facts}
            for f in merged_data.facts:
                if f.id in prior_by_id:
                    for mid in prior_by_id[f.id].source_message_ids:
                        if mid not in f.source_message_ids:
                            f.source_message_ids.append(mid)
            for old_f in prior_facts:
                if old_f.id not in {f.id for f in merged_data.facts}:
                    old_copy = old_f.model_copy(deep=True)
                    old_copy.status = "superseded"
                    merged_data.facts.append(old_copy)
            merged_data.facts = _cap_fact_ledger(merged_data.facts)
            sync_fact_ledger(merged_data, source_message_id=source_message_id)
            md_headline, md_summary, _, _ = parse_profile_markdown(
                result.updated_profile_markdown
            )
            derive_typed_fields(
                merged_data, result.updated_profile_markdown, md_headline, md_summary
            )
            result.structured_data = merged_data
        return result
    except Exception:
        return deterministic_profile_ingest(
            display_name=display_name,
            current_markdown=current_markdown,
            current_structured=prior_structured.model_dump(),
            user_message=user_message,
            source_message_id=source_message_id,
        )


async def ingest_turn_into_wiki(
    gateway,
    display_name,
    current_markdown,
    current_structured,
    user_message,
    recent_history,
    source_message_id=None,
):
    """Ingest wrapper: after either ingest path, repair location placement."""
    result = await _ingest_turn_into_wiki_inner(
        gateway,
        display_name,
        current_markdown,
        current_structured,
        user_message,
        recent_history,
        source_message_id,
    )
    if result.should_update and result.updated_profile_markdown:
        repaired_md, repaired_data = repair_location_facts(
            result.updated_profile_markdown, result.structured_data
        )
        result.updated_profile_markdown = repaired_md
        result.structured_data = repaired_data
    return result
