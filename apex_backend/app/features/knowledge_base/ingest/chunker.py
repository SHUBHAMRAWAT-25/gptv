"""
Section- and table-aware chunking.

* Text is split at paragraph / numbered-heading boundaries and packed up to
  ``KNOWLEDGE_BASE_CHUNK_CHARS``, with ``KNOWLEDGE_BASE_CHUNK_OVERLAP`` characters of the
  previous chunk carried over (cut at a sentence/word boundary).
* A table is its own chunk when it fits (up to 1.5× the size); larger tables are split by rows
  with the header repeated, so every piece is still a readable table.
* ``chunk_index`` runs across the whole document (main part first, then annexures), which is
  the reading order used to rebuild a full circular.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import List, Optional

from ..sources.base import Block, Part

_HEADING_RE = re.compile(r"^\s*(?:\d+(?:\.\d+)*[.)]|\(?[a-z]\)|\(?[ivx]+\)|annexure\b|schedule\b|chapter\b|section\b)", re.I)


@dataclass
class Chunk:
    part: str
    chunk_index: int
    text: str
    kind: str
    page: Optional[int]


def _paragraphs(text: str) -> List[str]:
    paras: List[str] = []
    for block in re.split(r"\n\s*\n", text):
        lines = block.split("\n")
        buf: List[str] = []
        for line in lines:
            if buf and _HEADING_RE.match(line):
                paras.append("\n".join(buf).strip())
                buf = []
            buf.append(line)
        if buf:
            paras.append("\n".join(buf).strip())
    return [p for p in paras if p]


def _split_long(text: str, size: int) -> List[str]:
    """Hard-split a paragraph longer than ``size`` at sentence, then word boundaries."""
    out: List[str] = []
    rest = text
    while len(rest) > size:
        cut = max(rest.rfind(". ", 0, size), rest.rfind("\n", 0, size))
        if cut < size // 2:
            cut = rest.rfind(" ", 0, size)
        if cut < size // 2:
            cut = size
        out.append(rest[: cut + 1].strip())
        rest = rest[cut + 1 :]
    if rest.strip():
        out.append(rest.strip())
    return out


def _tail(text: str, overlap: int) -> str:
    if overlap <= 0 or len(text) <= overlap:
        return ""
    tail = text[-overlap:]
    for sep in (". ", "\n", " "):
        i = tail.find(sep)
        if 0 <= i < len(tail) - 1:
            return tail[i + len(sep) :].strip()
    return tail.strip()


def _table_pieces(table: str, size: int) -> List[str]:
    if len(table) <= int(size * 1.5):
        return [table]
    lines = table.split("\n")
    header = lines[:2] if len(lines) > 1 and lines[1].startswith("|") and "---" in lines[1] else lines[:1]
    body = lines[len(header) :]
    head = "\n".join(header)
    pieces: List[str] = []
    buf: List[str] = []
    cur = len(head)
    for row in body:
        if buf and cur + len(row) + 1 > size:
            pieces.append(head + "\n" + "\n".join(buf))
            buf, cur = [], len(head)
        buf.append(row)
        cur += len(row) + 1
    if buf:
        pieces.append(head + "\n" + "\n".join(buf))
    return pieces


def chunk_parts(parts: List[Part], size: int = 1200, overlap: int = 150) -> List[Chunk]:
    chunks: List[Chunk] = []

    def emit(part: str, text: str, kind: str, page: Optional[int]) -> None:
        text = text.strip()
        if len(text) >= 20:
            chunks.append(Chunk(part=part, chunk_index=len(chunks), text=text, kind=kind, page=page))

    for part in parts:
        buf = ""
        buf_page: Optional[int] = None
        for block in part.blocks:
            if block.kind == "table":
                if buf:
                    emit(part.name, buf, "text", buf_page)
                    buf, buf_page = "", None
                for piece in _table_pieces(block.text, size):
                    emit(part.name, piece, "table", block.page)
                continue
            for para in _paragraphs(block.text):
                for piece in _split_long(para, size):
                    if buf and len(buf) + len(piece) + 2 > size:
                        emit(part.name, buf, "text", buf_page)
                        carry = _tail(buf, overlap)
                        buf, buf_page = (carry + "\n" if carry else ""), block.page
                    if not buf.strip():
                        buf_page = block.page
                    buf = f"{buf}\n\n{piece}" if buf.strip() else f"{buf}{piece}"
        if buf.strip():
            emit(part.name, buf, "text", buf_page)
    return chunks
