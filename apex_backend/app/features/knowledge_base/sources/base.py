"""
Interface every knowledge-base source implements, and the shapes passed between stages.

A source lists documents for a date range, downloads one, and extracts it into parts
(main document + annexures), each a list of text/table blocks. Ingestion, storage and
retrieval are source-agnostic; adding a source means adding a package under ``sources/``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Any, Dict, List, Optional, Protocol


@dataclass
class SourceDocument:
    source: str
    doc_key: str                 # stable unique id within the source (e.g. "NSE/CD/78050")
    url: str
    day: date
    meta: Dict[str, Any] = field(default_factory=dict)  # copied into every chunk's payload


@dataclass
class Block:
    text: str
    kind: str = "text"           # "text" | "table" (tables are kept whole where possible)
    page: Optional[int] = None


@dataclass
class Part:
    name: str                    # "main" or the annexure file name
    blocks: List[Block] = field(default_factory=list)


class Source(Protocol):
    name: str

    def list_documents(self, date_from: date, date_to: date) -> List[SourceDocument]: ...

    def fetch(self, doc: SourceDocument) -> bytes: ...

    def extract(self, doc: SourceDocument, data: bytes) -> List[Part]: ...

    def doc_from_meta(self, doc_key: str, meta: Dict[str, Any]) -> Optional[SourceDocument]:
        """Rebuild a document from registry metadata (used to retry failures)."""
        ...
