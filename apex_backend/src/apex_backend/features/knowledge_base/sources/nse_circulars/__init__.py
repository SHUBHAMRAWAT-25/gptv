"""NSE circulars source: NSE API listing → safe download → PDF/ZIP extraction."""

from __future__ import annotations

from datetime import date
from typing import Any, Dict, List, Optional

from ...config import KnowledgeBaseSettings
from ..base import Part, SourceDocument
from .api import SOURCE_NAME, NseCircularsApi
from .downloader import download
from .extractor import extract_document


class NseCircularsSource:
    name = SOURCE_NAME

    def __init__(self, settings: KnowledgeBaseSettings, api: Optional[NseCircularsApi] = None) -> None:
        self.settings = settings
        self._api = api or NseCircularsApi(settings)

    def list_documents(self, date_from: date, date_to: date) -> List[SourceDocument]:
        return self._api.list_documents(date_from, date_to)

    def fetch(self, doc: SourceDocument) -> bytes:
        return download(doc.url, self.settings)

    def extract(self, doc: SourceDocument, data: bytes) -> List[Part]:
        return extract_document(
            str(doc.meta.get("file_name") or ""),
            str(doc.meta.get("file_ext") or ""),
            data,
            ocr_enabled=self.settings.ocr_enabled,
        )

    def doc_from_meta(self, doc_key: str, meta: Dict[str, Any]) -> Optional[SourceDocument]:
        try:
            day = date.fromisoformat(str(meta.get("date")))
        except ValueError:
            return None
        url = str(meta.get("file_url") or "")
        if not url:
            return None
        return SourceDocument(source=self.name, doc_key=doc_key, url=url, day=day, meta=dict(meta))


__all__ = ["NseCircularsSource", "SOURCE_NAME"]
