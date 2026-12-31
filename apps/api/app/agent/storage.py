"""Pluggable storage for the human-readable LLM Wiki mirror.

Postgres (`profiles.profile_markdown`) is the source of truth. This layer only maintains
a browsable copy on disk. Swapping in object storage — or disabling the mirror entirely
for a horizontally scaled deployment — is an implementation change, not an engine change.
"""

from datetime import datetime, timezone
import json
import logging
from pathlib import Path
from typing import Any, Protocol
from uuid import UUID

logger = logging.getLogger(__name__)

RAW_ROTATE_BYTES = 2_000_000
RAW_KEEP_LINES = 500


def build_s3_client(settings: Any) -> Any:
    """Create a boto3 S3 client lazily; boto3 is optional unless S3 is selected."""
    try:
        import boto3
    except ImportError as exc:
        raise RuntimeError(
            "S3 object storage is selected but boto3 is not installed. "
            "Install boto3 or select the disk/database backend."
        ) from exc
    kwargs: dict[str, Any] = {"region_name": settings.s3_region}
    if settings.s3_endpoint_url:
        kwargs["endpoint_url"] = settings.s3_endpoint_url
    if settings.s3_access_key_id:
        kwargs["aws_access_key_id"] = settings.s3_access_key_id
    if settings.s3_secret_access_key:
        kwargs["aws_secret_access_key"] = settings.s3_secret_access_key
    return boto3.client("s3", **kwargs)


def is_missing_key_error(exc: Exception) -> bool:
    """Recognize S3 missing-object errors without importing botocore."""
    response = getattr(exc, "response", None)
    if not isinstance(response, dict):
        return False
    code = str((response.get("Error") or {}).get("Code", ""))
    if code in {"NoSuchKey", "404", "NotFound"}:
        return True
    metadata = response.get("ResponseMetadata") or {}
    return metadata.get("HTTPStatusCode") == 404


def read_s3_body(body: Any) -> bytes:
    if hasattr(body, "read"):
        return body.read()
    return b"".join(body)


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


class S3WikiStorage:
    """S3 mirror with the same layout and caps as `DiskWikiStorage`."""

    def __init__(
        self,
        bucket: str,
        prefix: str = "nameone",
        schema_document: str = "",
        *,
        client: Any | None = None,
    ):
        if not bucket:
            raise ValueError("S3 bucket is required when wiki storage backend is 's3'")
        if client is None:
            from app.core.config import get_settings

            client = build_s3_client(get_settings())
        self.bucket = bucket
        self.prefix = prefix.strip("/")
        self.schema_document = schema_document
        self.client = client

    def _key(self, user_id: UUID | str, *parts: str) -> str:
        pieces = [p for p in (self.prefix, str(user_id), *parts) if p]
        return "/".join(pieces)

    def _put_text(self, key: str, text: str) -> None:
        self.client.put_object(
            Bucket=self.bucket,
            Key=key,
            Body=text.encode("utf-8"),
            ContentType="text/plain; charset=utf-8",
        )

    def _get_text(self, key: str) -> str | None:
        try:
            response = self.client.get_object(Bucket=self.bucket, Key=key)
        except Exception as exc:
            if is_missing_key_error(exc):
                return None
            raise
        return read_s3_body(response["Body"]).decode("utf-8")

    def user_dir(self, _user_id: UUID | str) -> Path:
        return Path(".")

    def sync(self, user_id: UUID | str, profile_markdown: str, wiki_log: str) -> None:
        if self.schema_document:
            self._put_text(self._key(user_id, "SCHEMA.md"), self.schema_document)
        self._put_text(self._key(user_id, "profile.md"), profile_markdown)
        log_lines = (wiki_log or "").splitlines()
        self._put_text(self._key(user_id, "log.md"), "\n".join(log_lines[-300:]))

    def append_raw(self, user_id: UUID | str, role: str, content: str) -> None:
        record = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "role": role,
            "content": content,
        }
        key = self._key(user_id, "raw", "conversations.jsonl")
        existing = self._get_text(key) or ""
        text = existing + json.dumps(record) + "\n"
        if len(text.encode("utf-8")) > RAW_ROTATE_BYTES:
            lines = text.splitlines()
            text = "\n".join(lines[-RAW_KEEP_LINES:]) + "\n"
        self._put_text(key, text)
