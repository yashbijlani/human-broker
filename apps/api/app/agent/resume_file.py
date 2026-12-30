"""Local resume-file text extraction for upload import.

Deterministic and offline: PDF text layer via pypdf, DOCX via zip/XML, plain
text decoded directly. No LLM calls and no network — the extracted text is
fed to extract_resume_facts (agent/text.py) and then discarded; only the
extracted facts are ever stored. Scanned/image PDFs have no text layer and
fail loudly so the client can fall back to paste.
"""

import io
import zipfile
from pathlib import PurePath
from xml.etree import ElementTree as ET

RESUME_FILE_MAX_BYTES = 3 * 1024 * 1024
RESUME_TEXT_MAX_CHARS = 100_000
_SUPPORTED_EXTENSIONS = {".pdf", ".docx", ".txt", ".md"}
_MAX_PDF_PAGES = 20


class ResumeFileError(ValueError):
    """The uploaded file could not be read as resume text."""


def _extract_docx(data: bytes) -> str:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            xml = zf.read("word/document.xml")
    except (zipfile.BadZipFile, KeyError) as exc:
        raise ResumeFileError("That .docx file looks corrupted.") from exc
    try:
        root = ET.fromstring(xml)
    except ET.ParseError as exc:
        raise ResumeFileError("That .docx file looks corrupted.") from exc
    paras: list[str] = []
    for p in root.iter():
        if p.tag.endswith("}p"):
            texts = [t.text for t in p.iter() if t.tag.endswith("}t") and t.text]
            if texts:
                paras.append("".join(texts))
    return "\n".join(paras)


def _extract_pdf(data: bytes) -> str:
    try:
        from pypdf import PdfReader
    except ImportError as exc:  # pragma: no cover - dependency is pinned
        raise ResumeFileError("PDF reading is unavailable on the server.") from exc
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise ResumeFileError("That PDF is password-protected.")
        pages = [page.extract_text() or "" for page in reader.pages[:_MAX_PDF_PAGES]]
    except ResumeFileError:
        raise
    except Exception as exc:
        raise ResumeFileError("That PDF could not be read.") from exc
    return "\n".join(pages)


def _extract_plain(data: bytes) -> str:
    if b"\x00" in data[:512]:
        return data.decode("utf-16", errors="ignore")
    return data.decode("utf-8", errors="ignore")


def extract_resume_text(filename: str, data: bytes) -> str:
    """Best-effort plain text from an uploaded resume file (bounded)."""
    ext = PurePath(filename or "").suffix.lower()
    if ext not in _SUPPORTED_EXTENSIONS:
        raise ResumeFileError("Please upload a PDF, DOCX, or TXT resume.")
    if ext == ".pdf":
        text = _extract_pdf(data)
    elif ext == ".docx":
        text = _extract_docx(data)
    else:
        text = _extract_plain(data)
    return text.strip()[:RESUME_TEXT_MAX_CHARS]
