from datetime import datetime, timezone
import json
import logging
from pathlib import Path
import re
from typing import TYPE_CHECKING
from uuid import UUID

from app.agent.protocol import ProfileStructuredData, WikiSynthesisResult
from app.agent.storage import DiskWikiStorage, NoopWikiStorage, WikiStorage
from app.ai.provider import ChatMessage
from app.core.config import get_settings

logger = logging.getLogger(__name__)

if TYPE_CHECKING:
    from app.ai.gateway import AIGateway

WIKI_SCHEMA_DOCUMENT = """# LLM Wiki Schema for Human Broker (`profile.md`)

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
- **Canonical Markdown Sections**:
  - `# <Display Name>`
  - `> <Concise 1-line headline>`
  - `## Summary`
  - `## Background & Skills`
  - `## Interests & Curiosity`
  - `## Current Goals`
  - `## Personality & Working Style`
  - `## Preferences & Who They Want to Meet`
"""


def build_initial_profile_markdown(
    display_name: str,
    headline: str = "",
    summary: str = "",
    structured: ProfileStructuredData | None = None,
) -> str:
    data = structured or ProfileStructuredData()
    hl = headline or f"Member on Human Broker represented by {display_name.split()[0].lower()}-agent"
    summ = (
        summary
        or f"{display_name} is building their personal knowledge profile through conversations with their agent."
    )

    def _bullets(items: list[str], placeholder: str) -> str:
        if not items:
            return f"- _{placeholder}_"
        return "\n".join(f"- {item}" for item in items)

    return (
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
        f"{_bullets(data.looking_for or data.preferences, 'Describe the kinds of people and conversations you value.')}\n"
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
        else:
            self.backend = DiskWikiStorage(settings.wiki_storage_dir, WIKI_SCHEMA_DOCUMENT)

    def user_dir(self, user_id: UUID | str) -> Path:
        try:
            return self.backend.user_dir(user_id)
        except OSError:
            logger.warning("wiki_mirror_unavailable", extra={"user_id": str(user_id)})
            return Path(".")

    def sync_to_disk(
        self,
        user_id: UUID | str,
        profile_markdown: str,
        wiki_log: str,
    ) -> None:
        try:
            self.backend.sync(user_id, profile_markdown, wiki_log)
        except OSError:
            logger.warning("wiki_mirror_sync_failed", extra={"user_id": str(user_id)})

    def append_raw_message(self, user_id: UUID | str, role: str, content: str) -> None:
        try:
            self.backend.append_raw(user_id, role, content)
        except OSError:
            logger.warning("wiki_mirror_append_failed", extra={"user_id": str(user_id)})


def deterministic_profile_ingest(
    display_name: str,
    current_markdown: str,
    current_structured: dict,
    user_message: str,
) -> WikiSynthesisResult:
    """Deterministic fallback / fast synthesizer that cleanly integrates new user facts into profile.md without duplicates."""
    data = ProfileStructuredData.model_validate(current_structured or {})
    cleaned = user_message.strip()

    # Extract clauses and categorize them cleanly without duplication
    clauses = [
        c.strip(" .")
        for c in re.split(r"(?<=[.!?])\s+|\s*;\s*", cleaned)
        if len(c.strip()) > 3
    ]

    added_notes: list[str] = []

    def _add_unique(target: list[str], item: str, replace_prefix: str | None = None) -> bool:
        cleaned_item = item.strip(" .!?;,")
        norm = cleaned_item.lower()
        if not norm:
            return False
        # Remove placeholder items
        target[:] = [x for x in target if not x.startswith("_")]
        if replace_prefix:
            target[:] = [x for x in target if not x.lower().startswith(replace_prefix.lower())]
        if any(
            norm == existing.lower().strip(" .!?;,")
            or norm in existing.lower().strip(" .!?;,")
            for existing in target
        ):
            return False
        target.append(cleaned_item)
        return True

    for clause in clauses:
        lower = clause.lower()
        # Handle explicit corrections ("actually I live in...", "correction: ...", "I no longer...")
        if any(w in lower for w in ("actually", "correction", "instead of", "no longer", "switched to", "moved to")):
            if "moved to" in lower or "live in" in lower or "based in" in lower:
                data.skills = [s for s in data.skills if "based in" not in s.lower() and "live in" not in s.lower()]
            if _add_unique(data.skills if ("work" in lower or "build" in lower or "engineer" in lower or "design" in lower or "based in" in lower or "live in" in lower) else data.preferences, clause):
                added_notes.append(f"Corrected: {clause[:60]}")
            continue

        if any(w in lower for w in ("looking to meet", "want to meet", "looking for", "connect with", "hoping to meet", "prefer people")):
            if _add_unique(data.looking_for, clause):
                added_notes.append("Updated connection preferences")
        if any(w in lower for w in ("goal", "working on", "building", "launching", "exploring", "trying to", "currently")):
            if _add_unique(data.goals, clause):
                added_notes.append("Updated current goals")
        if any(w in lower for w in ("interested in", "love", "obsessed with", "curious about", "enjoy", "hobby", "fascinated by", "into ")):
            if _add_unique(data.interests, clause):
                added_notes.append("Updated interests")
        if any(w in lower for w in ("i am a", "i'm a", "background in", "experience in", "years", "engineer", "designer", "researcher", "founder", "developer", "rust", "python", "typescript", "react", "ml", "ai", "based in", "live in")):
            if _add_unique(data.skills, clause):
                added_notes.append("Updated background & skills")
        if any(w in lower for w in ("personality", "introvert", "extrovert", "style", "prefer deep", "async", "direct", "thoughtful", "calm", "value")):
            if _add_unique(data.personality, clause):
                added_notes.append("Updated personality & working style")

    # If the user shared general self-description that didn't hit a specific keyword bucket, store in interests or skills
    if not added_notes and any(w in cleaned.lower() for w in ("i ", "my ", "i'm ", "im ")):
        if _add_unique(data.interests, cleaned):
            added_notes.append("Integrated new personal note")

    if not added_notes:
        return WikiSynthesisResult(
            should_update=False,
            change_summary="No new personal facts to ingest",
            headline="",
            updated_profile_markdown=current_markdown,
            structured_data=data,
        )

    headline_parts = []
    if data.skills:
        headline_parts.append(data.skills[0][:90])
    elif data.goals:
        headline_parts.append(data.goals[0][:90])
    headline = headline_parts[0] if headline_parts else f"{display_name} — Human Broker Profile"

    summary_sentences = []
    if data.skills:
        summary_sentences.append(data.skills[0].rstrip(".") + ".")
    if data.goals:
        summary_sentences.append(data.goals[0].rstrip(".") + ".")
    if data.interests:
        summary_sentences.append("Interested in " + "; ".join(i[:60] for i in data.interests[:2]).rstrip(".") + ".")
    summary = " ".join(summary_sentences) or f"{display_name}'s evolving knowledge profile maintained by their personal agent."

    new_md = build_initial_profile_markdown(
        display_name=display_name,
        headline=headline,
        summary=summary,
        structured=data,
    )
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


async def ingest_turn_into_wiki(
    gateway: "AIGateway",
    display_name: str,
    current_markdown: str,
    current_structured: dict,
    user_message: str,
    recent_history: list[dict],
) -> WikiSynthesisResult:
    """Uses the LLM (with deterministic fallback) to maintain and update the user's `profile.md` knowledge base."""
    history_snippet = "\n".join(
        f"{m['role'].upper()}: {m['content']}" for m in recent_history[-6:]
    )
    messages = [
        ChatMessage(
            role="system",
            content=(
                WIKI_SCHEMA_DOCUMENT
                + "\n\nYou are the user's personal AI agent on Human Broker maintaining their `profile.md` knowledge base. "
                "Read the current `profile.md`, recent conversation context, and the latest user message. "
                "1. If the user shared new facts, background, skills, interests, goals, personality traits, "
                "connection preferences, or corrected an earlier fact, set `should_update=true` and produce "
                "the complete, updated, deduplicated `updated_profile_markdown` and `structured_data`. "
                "Never repeat duplicate facts and always overwrite contradicted/outdated facts.\n"
                "2. Also write a warm, concise conversational reply (2-3 sentences) in `agent_reply` responding directly to the user."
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
        result = await gateway.structured_output(messages, WikiSynthesisResult)
        if result.should_update and not result.updated_profile_markdown.strip().startswith("#"):
            result.updated_profile_markdown = build_initial_profile_markdown(
                display_name=display_name,
                headline=result.headline,
                structured=result.structured_data,
            )
        return result
    except Exception:
        return deterministic_profile_ingest(
            display_name=display_name,
            current_markdown=current_markdown,
            current_structured=current_structured,
            user_message=user_message,
        )
