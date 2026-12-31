import builtins
import io
import json
import uuid
from types import SimpleNamespace

import pytest

from app.agent.storage import (
    DiskWikiStorage,
    NoopWikiStorage,
    S3WikiStorage,
    build_s3_client,
)
from app.agent.wiki import PersistentWikiStore
from app.services import avatar_store as avatar_store_module
from app.services.avatar_store import (
    DatabaseAvatarStore,
    S3AvatarStore,
    get_avatar_store,
)


class FakeS3Error(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.response = {"Error": {"Code": code}}


class FakeS3Client:
    def __init__(self):
        self.objects: dict[tuple[str, str], tuple[bytes, str]] = {}

    def put_object(self, Bucket, Key, Body, ContentType=None, **_kwargs):
        self.objects[(Bucket, Key)] = (bytes(Body), ContentType or "application/octet-stream")

    def get_object(self, Bucket, Key):
        try:
            data, content_type = self.objects[(Bucket, Key)]
        except KeyError:
            raise FakeS3Error("NoSuchKey")
        return {"Body": io.BytesIO(data), "ContentType": content_type}

    def delete_object(self, Bucket, Key):
        self.objects.pop((Bucket, Key), None)


class FakeDB:
    def __init__(self):
        self.executed = []

    async def execute(self, statement):
        self.executed.append(statement)


@pytest.mark.asyncio
async def test_s3_avatar_put_get_delete():
    fake = FakeS3Client()
    store = S3AvatarStore("bucket", "nameone", client=fake)
    db = FakeDB()
    user_id = uuid.uuid4()
    data = b"\x89PNG\r\n\x1a\nfake"

    await store.put(db, user_id, data, "image/png")
    key = ("bucket", f"nameone/avatars/{user_id}")
    assert fake.objects[key] == (data, "image/png")
    assert len(db.executed) == 1

    assert await store.get(db, user_id) == (data, "image/png")
    assert await store.get(db, uuid.uuid4()) is None

    await store.delete(db, user_id)
    assert key not in fake.objects
    assert await store.get(db, user_id) is None
    assert len(db.executed) == 2


def test_s3_wiki_sync_and_append():
    fake = FakeS3Client()
    store = S3WikiStorage("bucket", "nameone", "# schema", client=fake)
    user_id = uuid.uuid4()
    wiki_log = "\n".join(f"line {i}" for i in range(400))

    store.sync(user_id, "# Profile\n\n- Rust", wiki_log)
    base = f"nameone/{user_id}"
    assert fake.objects[("bucket", f"{base}/SCHEMA.md")][0] == b"# schema"
    assert fake.objects[("bucket", f"{base}/profile.md")][0] == b"# Profile\n\n- Rust"
    log_text = fake.objects[("bucket", f"{base}/log.md")][0].decode()
    assert log_text.splitlines() == [f"line {i}" for i in range(100, 400)]
    assert store.user_dir(user_id) == store.user_dir(user_id)

    store.append_raw(user_id, "user", "hello")
    store.append_raw(user_id, "assistant", "hi there")
    raw_lines = fake.objects[("bucket", f"{base}/raw/conversations.jsonl")][0].decode().splitlines()
    assert len(raw_lines) == 2
    records = [json.loads(line) for line in raw_lines]
    assert [(r["role"], r["content"]) for r in records] == [
        ("user", "hello"),
        ("assistant", "hi there"),
    ]


@pytest.mark.asyncio
async def test_s3_wiki_persistent_store_and_rotation():
    fake = FakeS3Client()
    store = S3WikiStorage("bucket", "nameone", client=fake)
    user_id = uuid.uuid4()
    raw_key = ("bucket", f"nameone/{user_id}/raw/conversations.jsonl")
    old_lines = [json.dumps({"role": "user", "content": "x" * 4000}) for _ in range(600)]
    fake.put_object(
        Bucket="bucket",
        Key=raw_key[1],
        Body=("\n".join(old_lines) + "\n").encode(),
    )
    assert len(fake.objects[raw_key][0]) > 2_000_000

    wrapped = PersistentWikiStore(backend=store)
    await wrapped.append_raw_message(user_id, "user", "latest")
    await wrapped.sync_to_disk(user_id, "# Profile", "log")

    raw_text = fake.objects[raw_key][0].decode()
    lines = raw_text.splitlines()
    assert len(lines) == 500
    assert json.loads(lines[-1])["content"] == "latest"
    assert fake.objects[("bucket", f"nameone/{user_id}/profile.md")][0] == b"# Profile"


def test_get_avatar_store_selects_backend_dynamically(monkeypatch):
    fake = FakeS3Client()
    monkeypatch.setattr(avatar_store_module, "_store", None)
    monkeypatch.setattr(avatar_store_module, "_store_key", None)
    monkeypatch.setattr(
        avatar_store_module,
        "get_settings",
        lambda: SimpleNamespace(avatar_storage_backend="database"),
    )
    assert isinstance(get_avatar_store(), DatabaseAvatarStore)

    s3_settings = SimpleNamespace(
        avatar_storage_backend="s3",
        s3_bucket="bucket",
        s3_region="us-east-1",
        s3_endpoint_url="",
        s3_prefix="nameone",
        s3_access_key_id="",
        s3_secret_access_key="",
    )
    monkeypatch.setattr(avatar_store_module, "get_settings", lambda: s3_settings)
    monkeypatch.setattr(avatar_store_module, "build_s3_client", lambda _settings: fake)
    store = get_avatar_store()
    assert isinstance(store, S3AvatarStore)
    assert get_avatar_store() is store


def test_wiki_factory_selects_backend(monkeypatch, tmp_path):
    import app.agent.wiki as wiki_module

    fake = FakeS3Client()
    base_settings = dict(
        s3_bucket="bucket",
        s3_region="us-east-1",
        s3_endpoint_url="",
        s3_prefix="nameone",
        s3_access_key_id="",
        s3_secret_access_key="",
        wiki_storage_dir=str(tmp_path),
    )
    monkeypatch.setattr(wiki_module, "build_s3_client", lambda _settings: fake)

    monkeypatch.setattr(
        wiki_module,
        "get_settings",
        lambda: SimpleNamespace(wiki_storage_backend="s3", **base_settings),
    )
    assert isinstance(PersistentWikiStore().backend, S3WikiStorage)

    monkeypatch.setattr(
        wiki_module,
        "get_settings",
        lambda: SimpleNamespace(wiki_storage_backend="none", **base_settings),
    )
    assert isinstance(PersistentWikiStore().backend, NoopWikiStorage)

    monkeypatch.setattr(
        wiki_module,
        "get_settings",
        lambda: SimpleNamespace(wiki_storage_backend="disk", **base_settings),
    )
    assert isinstance(PersistentWikiStore().backend, DiskWikiStorage)


def test_build_s3_client_reports_missing_boto3(monkeypatch):
    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "boto3":
            raise ImportError("no boto3")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    settings = SimpleNamespace(
        s3_region="us-east-1",
        s3_endpoint_url="",
        s3_access_key_id="",
        s3_secret_access_key="",
    )
    with pytest.raises(RuntimeError, match="boto3"):
        build_s3_client(settings)
