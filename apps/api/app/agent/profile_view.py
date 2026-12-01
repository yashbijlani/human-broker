"""Client-safe projection of the internal profile wiki.

Users see a structured summary of what their agent knows; the raw Markdown, log and
structured store stay server-side. The same projection is snapshotted onto outgoing
requests so a recipient sees what was shared at send time.
"""

from dataclasses import dataclass


@dataclass
class ProfileSection:
    title: str
    items: list[str]


def build_profile_summary(
    markdown: str,
    hidden_sections: list[str] | None,
    display_name: str,
    headline: str = "",
    *,
    max_sections: int = 8,
    max_items: int = 8,
    max_item_len: int = 240,
) -> dict:
    hidden = {heading.strip().lower() for heading in (hidden_sections or []) if heading.strip()}
    sections: list[ProfileSection] = []
    current: ProfileSection | None = None

    for raw_line in (markdown or "").splitlines():
        line = raw_line.strip()
        if line.startswith("## "):
            title = line[3:].strip()
            if title.lower() in hidden:
                current = None
                continue
            current = ProfileSection(title=title, items=[])
            sections.append(current)
        elif line.startswith("# ") or line.startswith("> "):
            continue
        elif current is not None and line.startswith(("- ", "* ")):
            item = line[2:].strip()
            if not item or item.startswith("_") or len(current.items) >= max_items:
                continue
            current.items.append(item[:max_item_len])

    sections = [section for section in sections if section.items][:max_sections]
    summary_section = next((s for s in sections if s.title.lower() == "summary"), None)
    summary = ""
    if summary_section:
        summary = " ".join(summary_section.items)[:400]

    return {
        "display_name": display_name,
        "headline": headline or "",
        "summary": summary,
        "sections": [{"title": s.title, "items": s.items} for s in sections],
    }
