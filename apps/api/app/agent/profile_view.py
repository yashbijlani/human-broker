"""Client-safe projection of the internal profile wiki.

Users see a structured summary of what their agent knows; the raw Markdown, log and
structured store stay server-side. The same projection is snapshotted onto outgoing
requests so a recipient sees what was shared at send time.
"""

import re
from dataclasses import dataclass


@dataclass
class ProfileSection:
    title: str
    items: list[str]


def _clip(text: str, limit: int) -> str:
    """Trim on a word boundary so previews never end mid-word."""
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    cut = text[: limit - 1].rsplit(" ", 1)[0].rstrip(" ,.;:-")
    return f"{cut}…" if cut else text[:limit]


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
    hidden = {heading.strip().lower() for heading in (hidden_sections or []) if heading.strip()}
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
            current.items.append(_clip(item, max_item_len))
        elif current.title.lower() == "summary" and not line.startswith("_"):
            # The Summary section of the wiki is prose, not bullets. The Gender line is
            # metadata for filtering, not something to read in a shared summary.
            if not re.match(r"(?i)^gender\s*:", line):
                summary_parts.append(line)

    sections = [section for section in sections if section.items][:max_sections]
    summary = _clip(" ".join(summary_parts), max_summary_len)

    return {
        "display_name": display_name,
        "headline": _clip(headline or "", 240),
        "summary": summary,
        "sections": [{"title": s.title, "items": s.items} for s in sections],
    }
