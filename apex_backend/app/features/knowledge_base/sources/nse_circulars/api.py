"""
NSE circulars listing API: ``{KNOWLEDGE_BASE_NSE_BASE_URL}/api/circulars?fromDate=DD-MM-YYYY&toDate=...``.

Response rows (observed Dec 2026):
  cirDate "20261218", cirDisplayDate "December 18, 2026", circCategory, circCompany,
  circDepartment, circDisplayNo "NSE/CD/78050", circFileSize, circFilelink, circFilename,
  circNumber "78050", fileDept "CD", fileExt "pdf"|"zip", sub (subject).
The helpdesk read ``cirNumber``, which does not exist; ``circNumber``/``circDisplayNo`` are used here.
"""

from __future__ import annotations

import logging
import re
import time
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional

import httpx

from ...config import KnowledgeBaseSettings
from ..base import SourceDocument

logger = logging.getLogger(__name__)

SOURCE_NAME = "nse_circulars"
_WINDOW_DAYS = 7
_HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
}


class NseApiError(RuntimeError):
    pass


def normalize_doc_key(display_no: str, dept_code: str = "", number: str = "") -> str:
    key = re.sub(r"\s+", "", (display_no or "").upper())
    if key:
        return key
    if dept_code and number:
        return f"NSE/{dept_code.strip().upper()}/{number.strip()}"
    return ""


def _parse_day(raw: str, display: str) -> Optional[date]:
    raw = (raw or "").strip()
    if re.fullmatch(r"\d{8}", raw):
        try:
            return datetime.strptime(raw, "%Y%m%d").date()
        except ValueError:
            pass
    try:
        return datetime.strptime((display or "").strip(), "%B %d, %Y").date()
    except ValueError:
        return None


def row_to_document(row: Dict[str, Any], base_url: str) -> Optional[SourceDocument]:
    url = str(row.get("circFilelink") or "").strip()
    if url and not url.lower().startswith("http"):
        url = f"{base_url}/{url.lstrip('/')}"
    dept_code = str(row.get("fileDept") or "").strip().upper()
    number = str(row.get("circNumber") or "").strip()
    display_no = str(row.get("circDisplayNo") or "").strip()
    doc_key = normalize_doc_key(display_no, dept_code, number)
    day = _parse_day(str(row.get("cirDate") or ""), str(row.get("cirDisplayDate") or ""))
    if not url or not doc_key or day is None:
        return None
    meta = {
        "display_no": doc_key,
        "circ_number": number,
        "department": str(row.get("circDepartment") or "").strip(),
        "dept_code": dept_code,
        "category": str(row.get("circCategory") or "").strip(),
        "company": str(row.get("circCompany") or "").strip(),
        "subject": re.sub(r"\s+", " ", str(row.get("sub") or "")).strip(),
        "date": day.isoformat(),
        "file_name": str(row.get("circFilename") or "").strip(),
        "file_ext": str(row.get("fileExt") or "").strip().lower(),
        "file_url": url,
    }
    return SourceDocument(source=SOURCE_NAME, doc_key=doc_key, url=url, day=day, meta=meta)


class NseCircularsApi:
    def __init__(self, settings: KnowledgeBaseSettings, client: Optional[httpx.Client] = None) -> None:
        self.base_url = settings.nse_base_url
        self._client = client or httpx.Client(
            headers=_HEADERS, timeout=settings.request_timeout_s, follow_redirects=True,
            proxy=settings.nse_proxy_url or None,
        )
        self._warmed = False

    def _warm_up(self) -> None:
        """Some NSE edges only answer the API after the site has set its cookies."""
        if self._warmed:
            return
        self._warmed = True
        try:
            self._client.get(f"{self.base_url}/", headers={"Accept": "text/html"})
        except httpx.HTTPError:
            pass

    def _get_window(self, start: date, end: date) -> List[Dict[str, Any]]:
        params = {"fromDate": start.strftime("%d-%m-%Y"), "toDate": end.strftime("%d-%m-%Y")}
        url = f"{self.base_url}/api/circulars"
        last = ""
        for attempt in range(3):
            try:
                r = self._client.get(
                    url, params=params,
                    headers={"Referer": f"{self.base_url}/resources/exchange-communication-circulars"},
                )
                if r.status_code == 200:
                    body = r.json()
                    rows = body.get("data", []) if isinstance(body, dict) else body
                    return [x for x in rows if isinstance(x, dict)]
                last = f"HTTP {r.status_code}"
                if r.status_code in (401, 403):
                    self._warm_up()
            except (httpx.HTTPError, ValueError) as exc:
                last = type(exc).__name__
            time.sleep(2 * (attempt + 1))
        raise NseApiError(f"circulars API failed for {params['fromDate']}..{params['toDate']}: {last}")

    def list_documents(self, date_from: date, date_to: date) -> List[SourceDocument]:
        """All circulars in [date_from, date_to], fetched in 7-day windows, de-duplicated."""
        docs: Dict[str, SourceDocument] = {}
        start = date_from
        while start <= date_to:
            end = min(date_to, start + timedelta(days=_WINDOW_DAYS - 1))
            for row in self._get_window(start, end):
                doc = row_to_document(row, self.base_url)
                if doc and doc.doc_key not in docs:
                    docs[doc.doc_key] = doc
            start = end + timedelta(days=1)
        logger.info("[knowledge_base] NSE API: %s circulars %s..%s", len(docs), date_from, date_to)
        return sorted(docs.values(), key=lambda d: (d.day, d.doc_key))
