"""Resume file upload (Option A): preview extracts facts without saving; confirm saves."""

import io
import uuid
import zipfile
from datetime import date, datetime, timezone

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select

from app.api.deps import provision_user_records
from app.core.database import SessionLocal, engine as db_engine
from app.core.security import create_token
from app.main import app
from app.models.entities import Profile, User

RESUME_TEXT = (
    "Senior Rust engineer\n"
    "Berlin\n"
    "6+ years of experience building backend services with Rust, Kubernetes, and Terraform. "
    "Available immediately. No sponsorship needed. Salary expectation $120k.\n"
)


async def _provision(db, name: str) -> User:
    user = await provision_user_records(
        db, f"upload-{uuid.uuid4().hex[:10]}@test.local", name, password_hash="x"
    )
    user.email_verified_at = datetime.now(timezone.utc)
    user.date_of_birth = date(1992, 3, 1)
    user.adult_attested_at = datetime.now(timezone.utc)
    await db.flush()
    return user


async def _cleanup(db, user_ids: list[uuid.UUID]) -> None:
    await db.execute(delete(Profile).where(Profile.user_id.in_(user_ids)))
    for uid in user_ids:
        user = await db.get(User, uid)
        if user:
            await db.delete(user)
    await db.commit()


def _headers(user: User) -> dict:
    return {"Authorization": f"Bearer {create_token(user.id, email=user.email)}"}


def _docx_bytes(text: str) -> bytes:
    paras = "".join(
        f"<w:p><w:r><w:t>{line}</w:t></w:r></w:p>" for line in text.splitlines()
    )
    xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body>{paras}</w:body></w:document>"
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("word/document.xml", xml)
    return buf.getvalue()


@pytest.mark.asyncio
async def test_txt_upload_preview_does_not_save():
    await db_engine.dispose()
    async with SessionLocal() as db:
        user = await _provision(db, "Uploader")
        ids = [user.id]
        try:
            await db.commit()
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                r = await client.post(
                    "/api/profile/import-resume-file",
                    files={"file": ("resume.txt", RESUME_TEXT.encode(), "text/plain")},
                    headers=_headers(user),
                )
                assert r.status_code == 200, r.text
                facts = r.json()["facts"]
                assert facts["seniority"] == "senior"
                assert facts["location"] == "Berlin"
                assert "rust" in facts["skills"]
                assert facts["years_experience"] >= 6

                # Nothing persisted by the preview.
                uid = user.id
                db.expire_all()
                profile = await db.scalar(select(Profile).where(Profile.user_id == uid))
                assert profile is not None
                assert profile.seniority is None
        finally:
            await _cleanup(db, ids)


@pytest.mark.asyncio
async def test_docx_upload_preview():
    await db_engine.dispose()
    async with SessionLocal() as db:
        user = await _provision(db, "Docx Uploader")
        ids = [user.id]
        try:
            await db.commit()
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                r = await client.post(
                    "/api/profile/import-resume-file",
                    files={
                        "file": (
                            "resume.docx",
                            _docx_bytes(RESUME_TEXT),
                            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                        )
                    },
                    headers=_headers(user),
                )
                assert r.status_code == 200, r.text
                facts = r.json()["facts"]
                assert facts["seniority"] == "senior"
                assert "rust" in facts["skills"]
        finally:
            await _cleanup(db, ids)


@pytest.mark.asyncio
async def test_confirm_saves_facts_and_rejects_bad_enums():
    await db_engine.dispose()
    async with SessionLocal() as db:
        user = await _provision(db, "Confirmer")
        ids = [user.id]
        try:
            await db.commit()
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                r = await client.post(
                    "/api/profile/import-resume/confirm",
                    json={
                        "seniority": "senior",
                        "remote_preference": "remote",
                        "availability": "available_now",
                        "years_experience": 6,
                        "primary_role": "Senior Rust engineer",
                        "skills": ["Rust", "Kubernetes"],
                        "location": "Berlin",
                    },
                    headers=_headers(user),
                )
                assert r.status_code == 200, r.text
                typed = r.json()["typed"]
                assert typed["seniority"] == "senior"
                assert typed["years_experience"] == 6

                uid = user.id
                headers = _headers(user)
                db.expire_all()
                profile = await db.scalar(select(Profile).where(Profile.user_id == uid))
                assert profile is not None
                assert profile.seniority == "senior"
                assert "Rust" in (profile.structured_data or {}).get("skills", [])

                # Unknown enum values are dropped, never stored.
                r = await client.post(
                    "/api/profile/import-resume/confirm",
                    json={"seniority": "wizard", "remote_preference": "moon"},
                    headers=headers,
                )
                assert r.status_code == 200, r.text
                assert r.json()["typed"]["seniority"] == "senior"
        finally:
            await _cleanup(db, ids)


@pytest.mark.asyncio
async def test_upload_rejects_oversize_bad_ext_and_unauth():
    await db_engine.dispose()
    async with SessionLocal() as db:
        user = await _provision(db, "Rejecter")
        ids = [user.id]
        try:
            await db.commit()
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                big = b"x" * (3 * 1024 * 1024 + 1)
                r = await client.post(
                    "/api/profile/import-resume-file",
                    files={"file": ("resume.txt", big, "text/plain")},
                    headers=_headers(user),
                )
                assert r.status_code == 413, r.text

                r = await client.post(
                    "/api/profile/import-resume-file",
                    files={"file": ("resume.exe", b"MZ" + b"x" * 100, "application/octet-stream")},
                    headers=_headers(user),
                )
                assert r.status_code == 415, r.text

                r = await client.post(
                    "/api/profile/import-resume-file",
                    files={"file": ("resume.txt", RESUME_TEXT.encode(), "text/plain")},
                )
                assert r.status_code == 401, r.text
        finally:
            await _cleanup(db, ids)


@pytest.mark.asyncio
async def test_upload_rejects_mismatched_and_malicious_files():
    await db_engine.dispose()
    async with SessionLocal() as db:
        user = await _provision(db, "Malicious")
        ids = [user.id]
        try:
            await db.commit()
            transport = ASGITransport(app=app)
            async with AsyncClient(transport=transport, base_url="http://test") as client:
                # Renamed executable disguised as .txt (MZ magic) -> 422.
                r = await client.post(
                    "/api/profile/import-resume-file",
                    files={"file": ("resume.txt", b"MZ" + b"\x90" * 200, "text/plain")},
                    headers=_headers(user),
                )
                assert r.status_code == 422, r.text

                # Non-PDF bytes under a .pdf name -> 422.
                r = await client.post(
                    "/api/profile/import-resume-file",
                    files={"file": ("resume.pdf", b"not a pdf at all, just text", "application/pdf")},
                    headers=_headers(user),
                )
                assert r.status_code == 422, r.text

                # Zip-bomb DOCX: document.xml compresses >100x -> 422.
                buf = io.BytesIO()
                with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                    zf.writestr("word/document.xml", "<w:document><w:body>" + "A" * 200_000 + "</w:body></w:document>")
                r = await client.post(
                    "/api/profile/import-resume-file",
                    files={"file": ("resume.docx", buf.getvalue(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
                    headers=_headers(user),
                )
                assert r.status_code == 422, r.text

                # DOCTYPE/ENTITY payload: regex extraction ignores it, never 500.
                xml = (
                    '<?xml version="1.0"?><!DOCTYPE w:document [<!ENTITY xxe "boom">]>'
                    '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                    "<w:body><w:p><w:r><w:t>Senior Rust engineer</w:t></w:r></w:p>"
                    "<w:p><w:r><w:t>6+ years of experience with Rust in Berlin</w:t></w:r></w:p>"
                    "</w:body></w:document>"
                )
                buf = io.BytesIO()
                with zipfile.ZipFile(buf, "w") as zf:
                    zf.writestr("word/document.xml", xml)
                r = await client.post(
                    "/api/profile/import-resume-file",
                    files={"file": ("resume.docx", buf.getvalue(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
                    headers=_headers(user),
                )
                assert r.status_code == 200, r.text
                assert "boom" not in r.text
                assert r.json()["facts"]["seniority"] == "senior"
        finally:
            await _cleanup(db, ids)
