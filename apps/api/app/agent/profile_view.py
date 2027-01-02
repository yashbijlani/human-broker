"""Client-safe projection of the internal profile wiki.

Users see a structured summary of what their agent knows; the raw Markdown, log and
structured store stay server-side. The same projection is snapshotted onto outgoing
requests so a recipient sees what was shared at send time.
"""

import re
from dataclasses import dataclass
from functools import lru_cache

from app.agent.text import candidate_gender_from_text, extract_location


@dataclass
class ProfileSection:
    title: str
    items: list[str]


_LOCATION_ITEM_RE = re.compile(r"^(based|lives|living|located|residing)\s+(in|near|around)\b", re.IGNORECASE)


def _clip(text: str, limit: int) -> str:
    """Trim on a word boundary so previews never end mid-word."""
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    cut = text[: limit - 1].rsplit(" ", 1)[0].rstrip(" ,.;:-")
    return f"{cut}…" if cut else text[:limit]


def profile_section_titles(markdown: str) -> list[str]:
    """Ordered `## ` section titles in the profile (titles only — the owner's own view)."""
    titles: list[str] = []
    seen: set[str] = set()
    for raw_line in (markdown or "").splitlines():
        line = raw_line.strip()
        if line.startswith("## "):
            title = line[3:].strip()
            key = title.lower()
            if title and key not in seen:
                seen.add(key)
                titles.append(title)
    return titles


@lru_cache(maxsize=512)
def _build_profile_summary_cached(
    markdown: str,
    hidden_sections: tuple[str, ...],
    display_name: str,
    headline: str,
    max_sections: int,
    max_items: int,
    max_item_len: int,
    max_summary_len: int,
) -> dict:
    hidden = {heading.strip().lower() for heading in hidden_sections if heading.strip()}
    sections: list[ProfileSection] = []
    current: ProfileSection | None = None
    summary_parts: list[str] = []

    for raw_line in (markdown or "").splitlines():
        line = raw_line.strip()
        if line.startswith("## "):
            title = line[3:].strip()
            if title.lower() in hidden:
                current = None
                continue
            current = ProfileSection(title=title, items=[])
            sections.append(current)
        elif not line or line.startswith(("# ", "> ")) or set(line) <= {"-", "=", "_", " "}:
            continue
        elif current is None:
            continue
        elif line.startswith(("- ", "* ")):
            item = line[2:].strip()
            if not item or item.startswith("_") or len(current.items) >= max_items:
                continue
            if current.title.lower() == "interests & curiosity" and _LOCATION_ITEM_RE.match(item):
                loc = item.strip(" .")
                sentence = loc if loc.lower().startswith(("based in", "lives in", "living in", "located in", "residing in")) else f"Based in {loc.removesuffix('.')}."
                if not sentence.endswith("."):
                    sentence += "."
                if sentence.lower() not in " ".join(summary_parts).lower():
                    summary_parts.append(sentence)
                continue
            current.items.append(_clip(item, max_item_len))
        elif current.title.lower() == "summary" and not line.startswith("_"):
            # The Summary section of the wiki is prose, not bullets. The Gender line is
            # metadata for filtering, not something to read in a shared summary.
            if not re.match(r"(?i)^gender\s*:", line):
                summary_parts.append(line)

    sections = [section for section in sections if section.items][:max_sections]
    summary = _clip(" ".join(summary_parts), max_summary_len)
    # Boilerplate from the initial profile carries no information; don't render it as fact.
    boilerplate = (
        "is building their personal knowledge profile through conversations with their agent."
    )
    if summary.lower().endswith(boilerplate):
        summary = summary[: -len(boilerplate)].rstrip()
        if summary.lower() in ("", display_name.lower()):
            summary = ""
    hl = _clip(headline or "", 240)
    _first_name = display_name.split()[0].lower() if display_name.split() else ""
    if hl.lower() in {
        f"{display_name.lower()} on nameone",
        f"member on nameone represented by {_first_name}-agent",
    }:
        hl = ""

    return {
        "display_name": display_name,
        "headline": hl,
        "summary": summary,
        "sections": [{"title": s.title, "items": s.items} for s in sections],
        # Discord-style header tags, from the stated profile facts only. Age/attestation
        # stays server-side: the 18+ gate is enforced, never displayed as a profile trait.
        "gender": candidate_gender_from_text(markdown or ""),
        "location": extract_location(markdown or "") or "",
    }


def build_profile_summary(
    markdown: str,
    hidden_sections: list[str] | None,
    display_name: str,
    headline: str = "",
    *,
    max_sections: int = 8,
    max_items: int = 8,
    max_item_len: int = 240,
    max_summary_len: int = 400,
) -> dict:
    """Memoized pure projection: same inputs (profile version/text) hit the CPU cache."""
    return _build_profile_summary_cached(
        markdown or "",
        tuple(sorted({h.strip() for h in (hidden_sections or []) if h and h.strip()})),
        display_name,
        headline,
        max_sections,
        max_items,
        max_item_len,
        max_summary_len,
    )

# Short, human labels for the "what are they here for" line. The shared summary is free text
# written for another agent, so this maps the stated wishes onto four plain categories instead
# of showing the prose.
_LOOKING_FOR_CATEGORIES: list[tuple[str, tuple[str, ...]]] = [
    ("dating", ("date", "dating", "romantic", "romance", "partner", "relationship", "girlfriend", "boyfriend", "spouse")),
    ("friends", ("friend", "social", "community", "hang out", "company", "companionship", "group", "neighbour", "neighbor")),
    ("work", ("work", "collaborat", "co-found", "cofound", "professional", "colleague", "hire", "startup", "industry", "career", "peer", "project")),
    ("learning", ("learn", "mentor", "advice", "teach", "guidance", "study", "feedback")),
]


def looking_for_labels(summary: dict | None, *, limit: int = 3) -> list[str]:
    """Maps a shared summary onto short intents like `["friends", "work"]`."""
    if not summary:
        return []
    texts = [str(summary.get("summary") or "")]
    for section in summary.get("sections") or []:
        if isinstance(section, dict):
            texts.extend(str(item) for item in section.get("items") or [])
    haystack = " ".join(texts).lower()
    labels = [
        label
        for label, needles in _LOOKING_FOR_CATEGORIES
        if any(needle in haystack for needle in needles)
    ]
    if not labels and haystack.strip():
        # The profile said *something* about who they want, it just did not use one of the
        # category words. "Conversation" is the honest generic.
        labels = ["conversation"]
    return labels[:limit]
