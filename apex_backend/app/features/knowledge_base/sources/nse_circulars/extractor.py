"""
Circular file → parts (main document + annexures) → text/table blocks.

Parsing reuses ``libs.file_parsers`` (``parse_pdf`` for PDF text + pdfplumber tables,
``parse_file`` for Excel/Word/CSV annexures). The only addition here is optional OCR for
scanned PDF pages (``KNOWLEDGE_BASE_OCR_ENABLED`` + Tesseract installed).
ZIP circulars keep every supported annexure, not only the PDFs.
"""

from __future__ import annotations

import logging
import re
from typing import Dict, List, Optional

from app.shared.parsers.file_parsers import parse_file, parse_pdf

from ..base import Block, Part
from .downloader import read_zip_members

logger = logging.getLogger(__name__)

_PAGE_RE = re.compile(r"^--- Page (\d+) ---\n?", re.M)
_SCANNED_PAGE_CHARS = 50


def _clean(text: str) -> str:
    text = (text or "").replace("\r", "\n").replace("\u00a0", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n[ \t]+", "\n", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _cell(value) -> str:
    return re.sub(r"\s+", " ", str(value if value is not None else "")).replace("|", "/").strip()


def table_to_markdown(rows: List[List]) -> str:
    rows = [r for r in rows if r and any(_cell(c) for c in r)]
    if not rows:
        return ""
    width = max(len(r) for r in rows)
    norm = [[_cell(c) for c in r] + [""] * (width - len(r)) for r in rows]
    lines = ["| " + " | ".join(norm[0]) + " |", "|" + "---|" * width]
    lines += ["| " + " | ".join(r) + " |" for r in norm[1:]]
    return "\n".join(lines)


def _ocr_pages(data: bytes, pages: List[int]) -> Dict[int, str]:
    """OCR only the given 1-based pages. Empty dict when Tesseract is not available."""
    try:
        import io

        import fitz  # PyMuPDF
        import pytesseract
        from PIL import Image
    except ImportError:
        logger.info("[knowledge_base] OCR requested but pytesseract/Tesseract is not installed")
        return {}
    out: Dict[int, str] = {}
    try:
        doc = fitz.open(stream=data, filetype="pdf")
        for p in pages:
            if 1 <= p <= doc.page_count:
                pix = doc[p - 1].get_pixmap(matrix=fitz.Matrix(2, 2))
                out[p] = pytesseract.image_to_string(Image.open(io.BytesIO(pix.tobytes("png"))))
        doc.close()
    except Exception as exc:
        logger.warning("[knowledge_base] OCR failed: %s", type(exc).__name__)
    return out


def _pdf_blocks(data: bytes, name: str, ocr_enabled: bool) -> List[Block]:
    r = parse_pdf(data, name)
    text = r.get("text") or r.get("context") or ""
    pages: Dict[int, str] = {}
    marks = list(_PAGE_RE.finditer(text))
    if marks:
        for i, mk in enumerate(marks):
            end = marks[i + 1].start() if i + 1 < len(marks) else len(text)
            pages[int(mk.group(1))] = text[mk.end() : end]
    elif text.strip():
        pages[1] = text
    total = int(r.get("pages") or len(pages) or 0)

    if ocr_enabled:
        scanned = [p for p in range(1, total + 1) if len(_clean(pages.get(p, ""))) < _SCANNED_PAGE_CHARS]
        if scanned:
            pages.update({p: t for p, t in _ocr_pages(data, scanned).items() if t.strip()})

    tables_by_page: Dict[int, List[str]] = {}
    for t in r.get("tables") or []:
        md = table_to_markdown(t.get("rows") or [])
        if md:
            tables_by_page.setdefault(int(t.get("page") or 0), []).append(md)

    blocks: List[Block] = []
    for p in sorted(set(pages) | set(tables_by_page)):
        body = _clean(pages.get(p, ""))
        if body:
            blocks.append(Block(text=body, kind="text", page=p))
        for md in tables_by_page.get(p, []):
            blocks.append(Block(text=md, kind="table", page=p))
    return blocks


def extract_file(name: str, data: bytes, ocr_enabled: bool = False) -> List[Block]:
    lower = name.lower()
    if lower.endswith(".pdf") or data[:5] == b"%PDF-":
        return _pdf_blocks(data, name if lower.endswith(".pdf") else f"{name}.pdf", ocr_enabled)
    if lower.endswith(".txt"):
        text = _clean(data.decode("utf-8", errors="replace"))
        return [Block(text=text)] if text else []
    r = parse_file(data, name)
    text = _clean(str(r.get("context") or r.get("text") or ""))
    if not text:
        return []
    kind = "table" if r.get("type") in ("excel", "csv") else "text"
    return [Block(text=text, kind=kind)]


def extract_document(file_name: str, file_ext: str, data: bytes, ocr_enabled: bool = False) -> List[Part]:
    office_zip = file_name.lower().endswith((".xlsx", ".xlsm", ".docx"))  # also start with "PK"
    is_zip = (
        (file_ext or "").lower() == "zip"
        or file_name.lower().endswith(".zip")
        or (data[:2] == b"PK" and not office_zip)
    )
    if not is_zip:
        blocks = extract_file(file_name or "circular.pdf", data, ocr_enabled)
        return [Part(name="main", blocks=blocks)] if blocks else []
    parts: List[Part] = []
    members = read_zip_members(data)
    # The circular itself is usually the first PDF; annexures follow under their own names.
    main_idx: Optional[int] = next((i for i, (n, _) in enumerate(members) if n.lower().endswith(".pdf")), None)
    for i, (member, content) in enumerate(members):
        blocks = extract_file(member, content, ocr_enabled)
        if blocks:
            parts.append(Part(name="main" if i == main_idx else member, blocks=blocks))
    parts.sort(key=lambda p: 0 if p.name == "main" else 1)
    return parts
