"""Local resume-file text extraction for upload import.

Deterministic and offline: PDF text layer via pypdf, DOCX via bounded zip
reads, plain text decoded directly. No LLM calls and no network — the
extracted text is fed to extract_resume_facts (agent/text.py) and then
discarded; only the extracted facts are ever stored. Scanned/image PDFs have
no text layer and fail loudly.

Uploads are untrusted input, so the parser is defensive: type is verified
by magic bytes (not the filename alone), DOCX entries are count/size/ratio
bounded and extracted with regex instead of an XML parser (no entity
expansion surface), PDFs are page-capped, and plain text with binary
/control content is rejected. The file itself is never stored, executed,
or served back.
"""

import html
import io
import re
import zipfile
from pathlib import PurePath

RESUME_FILE_MAX_BYTES = 3 * 1024 * 1024
RESUME_TEXT_MAX_CHARS = 100_000
_SUPPORTED_EXTENSIONS = {".pdf", ".docx", ".txt", ".md"}
_MAX_PDF_PAGES = 20
_MAX_PDF_TOTAL_PAGES = 100
_MAX_DOCX_ENTRIES = 200
_MAX_DOCX_XML_BYTES = 5 * 1024 * 1024
_MAX_DOCX_RATIO = 100

_BINARY_PREFIXES = (b"MZ", b"\x7fELF", b"PK\x03\x04", b"%PDF-")
_WT_RE = re.compile(r"<w:t[^>]*>(.*?)</w:t>", re.DOTALL)
_PARA_END_RE = re.compile(r"</w:p\s*>")
_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


class ResumeFileError(ValueError):
    """The uploaded file could not be read as resume text."""


def _check_magic(ext: str, data: bytes) -> None:
    if ext == ".pdf":
        if not data.startswith(b"%PDF-"):
            raise ResumeFileError("That file doesn't look like a PDF.")
    elif ext == ".docx":
        if not data.startswith(b"PK\x03\x04"):
            raise ResumeFileError("That file doesn't look like a DOCX document.")
    else:  # .txt / .md
        if data.startswith(_BINARY_PREFIXES):
            raise ResumeFileError("That file doesn't look like plain text.")


def _extract_docx(data: bytes) -> str:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            names = zf.namelist()
            if len(names) > _MAX_DOCX_ENTRIES:
                raise ResumeFileError("That .docx file has too many entries.")
            if "word/document.xml" not in names:
                raise ResumeFileError("That .docx file looks corrupted.")
            info = zf.getinfo("word/document.xml")
            if info.file_size > _MAX_DOCX_XML_BYTES:
                raise ResumeFileError("That .docx file is too large inside.")
            if info.compress_size > 0 and info.file_size / info.compress_size > _MAX_DOCX_RATIO:
                raise ResumeFileError("That .docx file is suspiciously compressed.")
            with zf.open(info) as fh:
                xml_bytes = fh.read(_MAX_DOCX_XML_BYTES + 1)
    except ResumeFileError:
        raise
    except (zipfile.BadZipFile, KeyError, RuntimeError) as exc:
        raise ResumeFileError("That .docx file looks corrupted.") from exc
    if len(xml_bytes) > _MAX_DOCX_XML_BYTES:
        raise ResumeFileError("That .docx file is too large inside.")
    xml = xml_bytes.decode("utf-8", errors="ignore")
    paras: list[str] = []
    for chunk in _PARA_END_RE.split(xml):
        texts = [html.unescape(t) for t in _WT_RE.findall(chunk)]
        joined = "".join(texts).strip()
        if joined:
            paras.append(joined)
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
        if len(reader.pages) > _MAX_PDF_TOTAL_PAGES:
            raise ResumeFileError("That PDF has too many pages.")
        pages = [page.extract_text() or "" for page in reader.pages[:_MAX_PDF_PAGES]]
    except ResumeFileError:
        raise
    except Exception as exc:
        raise ResumeFileError("That PDF could not be read.") from exc
    return "\n".join(pages)


def _extract_plain(data: bytes) -> str:
    if b"\x00" in data[:512]:
        text = data.decode("utf-16", errors="ignore")
    else:
        text = data.decode("utf-8", errors="ignore")
    if text:
        controls = len(_CONTROL_RE.findall(text))
        if controls / len(text) > 0.01:
            raise ResumeFileError("That file doesn't look like readable text.")
    return text


def extract_resume_text(filename: str, data: bytes) -> str:
    """Best-effort plain text from an uploaded resume file (bounded)."""
    ext = PurePath(filename or "").suffix.lower()
    if ext not in _SUPPORTED_EXTENSIONS:
        raise ResumeFileError("Please upload a PDF, DOCX, or TXT resume.")
    if not data:
        raise ResumeFileError("That file is empty.")
    _check_magic(ext, data)
    if ext == ".pdf":
        text = _extract_pdf(data)
    elif ext == ".docx":
        text = _extract_docx(data)
    else:
        text = _extract_plain(data)
    return text.strip()[:RESUME_TEXT_MAX_CHARS]
