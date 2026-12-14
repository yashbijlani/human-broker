"""Pluggable storage for the human-readable LLM Wiki mirror.

Postgres (`profiles.profile_markdown`) is the source of truth. This layer only maintains
a browsable copy on disk. Swapping in object storage — or disabling the mirror entirely
for a horizontally scaled deployment — is an implementation change, not an engine change.
"""

from datetime import datetime, timezone
import json
import logging
from pathlib import Path
from typing import Protocol
from uuid import UUID

logger = logging.getLogger(__name__)


class WikiStorage(Protocol):
    def user_dir(self, user_id: UUID | str) -> Path: ...

    def sync(self, user_id: UUID | str, profile_markdown: str, wiki_log: str) -> None: ...

    def append_raw(self, user_id: UUID | str, role: str, content: str) -> None: ...


class NoopWikiStorage:
    """Used when the wiki mirror is disabled (multi-instance deployments)."""

    def user_dir(self, _user_id: UUID | str) -> Path:
        return Path(".")

    def sync(self, _user_id: UUID | str, _profile_markdown: str, _wiki_log: str) -> None:
        return None

    def append_raw(self, _user_id: UUID | str, _role: str, _content: str) -> None:
        return None


class DiskWikiStorage:
    """Writes `<base>/<user_id>/{SCHEMA.md,profile.md,log.md,raw/conversations.jsonl}`."""

    def __init__(self, base_dir: str | Path, schema_document: str = ""):
        self.base_dir = Path(base_dir)
        self.schema_document = schema_document

    def user_dir(self, user_id: UUID | str) -> Path:
        path = self.base_dir / str(user_id)
        path.mkdir(parents=True, exist_ok=True)
        (path / "raw").mkdir(parents=True, exist_ok=True)
        return path

    def sync(self, user_id: UUID | str, profile_markdown: str, wiki_log: str) -> None:
        directory = self.user_dir(user_id)
        if self.schema_document:
            (directory / "SCHEMA.md").write_text(self.schema_document, encoding="utf-8")
        (directory / "profile.md").write_text(profile_markdown, encoding="utf-8")
        # The mirror log is capped the same way the DB log is: last 300 lines.
        log_lines = (wiki_log or "").splitlines()
        (directory / "log.md").write_text("\n".join(log_lines[-300:]), encoding="utf-8")

    def append_raw(self, user_id: UUID | str, role: str, content: str) -> None:
        directory = self.user_dir(user_id)
        record = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "role": role,
            "content": content,
        }
        raw_path = directory / "raw" / "conversations.jsonl"
        with raw_path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record) + "\n")
        # Rotate: a chatty account's raw log must not grow without bound on disk.
        try:
            if raw_path.stat().st_size > 2_000_000:
                lines = raw_path.read_text(encoding="utf-8").splitlines()
                raw_path.write_text("\n".join(lines[-500:]) + "\n", encoding="utf-8")
        except OSError:
            pass
