"""
Retrieval paths (agreed design):

  * Names a circular ("NSE/CD/78050", "CD78050", "circular 78050")
        → every chunk of that circular and its annexures, in order, no search ("document").
  * Asks for circulars by date / department ("today's circulars", "this week in Currency
    Derivatives") → filtered listing, no search ("listing").
  * Anything else → dense + keyword search fused in Qdrant (RRF), optionally filtered by the
    dates/departments it mentions, reranked to the top few, plus neighbouring chunks ("search").
"""

from __future__ import annotations

import calendar
import logging
import re
import time
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from .config import KnowledgeBaseSettings
from .models import sparse
from .models.reranker import Reranker
from .store.qdrant_store import ChunkRecord, KnowledgeStore, build_filter, chunk_point_id

logger = logging.getLogger(__name__)

SOURCE = "nse_circulars"
_MAX_DOCS_FULL = 3
_LISTING_LIMIT = 50

# ── Circular references ──────────────────────────────────────────────────────
_REF_FULL = re.compile(r"\bNSE\s*/\s*([A-Za-z&]{2,10})\s*/\s*(\d{3,6})\b", re.I)
_REF_CODE = re.compile(r"\b([A-Z][A-Z&]{1,7})\s?-?(\d{4,6})\b")  # CD78050, CMTR 78049 (upper-case code)
_REF_NUM = re.compile(r"\bcirc(?:ular)?s?\.?\s*(?:no\.?|number|num|#|:)?\s*(\d{4,6})\b", re.I)


@dataclass
class CircularRef:
    doc_key: Optional[str] = None
    dept_code: Optional[str] = None
    number: Optional[str] = None


def parse_circular_refs(text: str) -> List[CircularRef]:
    refs: List[CircularRef] = []
    seen = set()
    for dept, num in _REF_FULL.findall(text or ""):
        key = f"NSE/{dept.upper()}/{num}"
        if key not in seen:
            seen.add(key)
            refs.append(CircularRef(doc_key=key, dept_code=dept.upper(), number=num))
    stripped = _REF_FULL.sub(" ", text or "")
    for dept, num in _REF_CODE.findall(stripped):
        if dept in ("NSE", "PAGE", "ID", "NO", "SEBI", "ISIN") or num in seen:
            continue
        seen.add(num)
        refs.append(CircularRef(dept_code=dept, number=num))
    for num in _REF_NUM.findall(stripped):
        if num not in seen:
            seen.add(num)
            refs.append(CircularRef(number=num))
    return refs


# ── Dates ────────────────────────────────────────────────────────────────────
_MONTHS = {m.lower(): i for i, m in enumerate(calendar.month_name) if m}
_MONTHS.update({m.lower(): i for i, m in enumerate(calendar.month_abbr) if m})
_MONTH_RE = "|".join(sorted(_MONTHS, key=len, reverse=True))
_D_NUM = re.compile(r"\b(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})\b")
_D_DMY = re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+({_MONTH_RE})\.?,?\s+(\d{{4}})\b", re.I)
_D_MDY = re.compile(rf"\b({_MONTH_RE})\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?,?\s+(\d{{4}})\b", re.I)
_D_MONTH = re.compile(rf"\b({_MONTH_RE})\.?\s+(\d{{4}})\b", re.I)
_LAST_N = re.compile(r"\b(?:last|past|previous)\s+(\d{1,3})\s+(day|week|month)s?\b", re.I)


def _safe_date(y: int, m: int, d: int) -> Optional[date]:
    try:
        return date(y, m, d)
    except ValueError:
        return None


def parse_date_range(text: str, today: date) -> Optional[Tuple[date, date]]:
    t = (text or "").lower()
    if re.search(r"\btoday'?s?\b", t):
        return today, today
    if re.search(r"\byesterday'?s?\b", t):
        y = today - timedelta(days=1)
        return y, y
    m = _LAST_N.search(t)
    if m:
        n, unit = int(m.group(1)), m.group(2)
        days = n * {"day": 1, "week": 7, "month": 30}[unit]
        return today - timedelta(days=days - 1 if unit == "day" else days), today
    monday = today - timedelta(days=today.weekday())
    if re.search(r"\bthis week'?s?\b", t):
        return monday, today
    if re.search(r"\blast week'?s?\b", t):
        return monday - timedelta(days=7), monday - timedelta(days=1)
    first = today.replace(day=1)
    if re.search(r"\bthis month'?s?\b", t):
        return first, today
    if re.search(r"\blast month'?s?\b", t):
        prev_end = first - timedelta(days=1)
        return prev_end.replace(day=1), prev_end

    found: List[date] = []
    for d, mo, y in _D_NUM.findall(t):
        dt = _safe_date(int(y), int(mo), int(d))
        if dt:
            found.append(dt)
    for d, mo, y in _D_DMY.findall(t):
        dt = _safe_date(int(y), _MONTHS[mo.lower()], int(d))
        if dt:
            found.append(dt)
    for mo, d, y in _D_MDY.findall(t):
        dt = _safe_date(int(y), _MONTHS[mo.lower()], int(d))
        if dt:
            found.append(dt)
    if len(found) >= 2:
        return min(found), max(found)
    if len(found) == 1:
        if re.search(r"\b(since|after|from)\b", t):
            return found[0], today
        if re.search(r"\b(before|until|till)\b", t):
            return None
        return found[0], found[0]
    m = _D_MONTH.search(t)
    if m:
        mo, y = _MONTHS[m.group(1).lower()], int(m.group(2))
        last = calendar.monthrange(y, mo)[1]
        return date(y, mo, 1), min(date(y, mo, last), today)
    return None


# ── Departments ──────────────────────────────────────────────────────────────
def _dept_core(name: str) -> str:
    return re.sub(r"\s*\(.*?\)\s*", " ", name).strip().lower()


def match_departments(text: str, departments: Sequence[str]) -> List[str]:
    """Departments named in the text: full name, name without "(…)", or the part before "(…)"
    ("capital market" → every "Capital Market (Equities) …" department)."""
    t = " " + re.sub(r"[\s,?.!;:]+", " ", (text or "").lower()) + " "
    hits = []
    for d in departments:
        full, core = d.lower(), _dept_core(d)
        head = d.split("(")[0].strip().lower()
        if (
            (full and full in t)
            or (len(core) >= 4 and f" {core} " in t)
            or (head != core and len(head) >= 6 and f" {head} " in t)
        ):
            hits.append(d)
    return hits


_LISTING_RE = re.compile(
    r"\b(list|show|which|what|all|latest|recent|new|issued|released|published|any)\b.*\bcirculars?\b"
    r"|\bcirculars?\b.*\b(issued|released|published|came out|today|yesterday|this week|last week)\b",
    re.I,
)
_CONTENT_RE = re.compile(
    r"\b(about|regarding|related to|relating to|say|says|said|explain|summar\w*|details?|why|how|"
    r"requirement|deadline|applicable|impact|what does|what do)\b",
    re.I,
)


def is_listing_question(text: str) -> bool:
    return bool(_LISTING_RE.search(text or "")) and not _CONTENT_RE.search(text or "")


# ── Results ──────────────────────────────────────────────────────────────────
@dataclass
class DocContext:
    doc_key: str
    meta: Dict[str, object]
    chunks: List[ChunkRecord] = field(default_factory=list)
    full: bool = False


@dataclass
class RetrievalResult:
    mode: str                                   # "document" | "listing" | "search" | "none"
    docs: List[DocContext] = field(default_factory=list)
    listing: List[ChunkRecord] = field(default_factory=list)
    date_range: Optional[Tuple[date, date]] = None
    departments: List[str] = field(default_factory=list)


_FACET_TTL_S = 600.0
_facet_cache: Dict[str, Tuple[float, List[str]]] = {}


class Retriever:
    def __init__(
        self,
        settings: KnowledgeBaseSettings,
        store: KnowledgeStore,
        embed: Optional[Callable[[Sequence[str]], List[List[float]]]] = None,
        reranker: Optional[Reranker] = None,
        today: Optional[Callable[[], date]] = None,
    ) -> None:
        if embed is None:
            from .models.embeddings import embed_texts as embed
        self.settings = settings
        self.store = store
        self.embed = embed
        self.reranker = reranker or Reranker(settings)
        self._today = today or date.today

    def departments(self) -> List[str]:
        key = f"{self.settings.collection}:department"
        hit = _facet_cache.get(key)
        if hit and time.monotonic() - hit[0] < _FACET_TTL_S:
            return hit[1]
        try:
            values = self.store.facet("department")
        except Exception as exc:
            logger.warning("[knowledge_base] department facet failed: %s", type(exc).__name__)
            values = hit[1] if hit else []
        _facet_cache[key] = (time.monotonic(), values)
        return values

    def resolve_refs(self, refs: List[CircularRef]) -> List[str]:
        keys: List[str] = []
        for ref in refs:
            if ref.doc_key:
                flt = build_filter(source=SOURCE, doc_keys=[ref.doc_key])
            elif ref.number:
                flt = build_filter(
                    source=SOURCE, circ_number=ref.number, dept_codes=[ref.dept_code] if ref.dept_code else None
                )
            else:
                continue
            for k in self.store.find_doc_keys(flt, limit=2):
                if k not in keys:
                    keys.append(k)
            if len(keys) >= _MAX_DOCS_FULL:
                break
        return keys[:_MAX_DOCS_FULL]

    def retrieve(self, question: str) -> RetrievalResult:
        q = (question or "").strip()
        if not q:
            return RetrievalResult(mode="none")

        refs = parse_circular_refs(q)
        if refs:
            keys = self.resolve_refs(refs)
            if keys:
                docs = []
                for k in keys:
                    chunks = self.store.doc_chunks(SOURCE, k)
                    if chunks:
                        docs.append(DocContext(k, dict(chunks[0].payload), chunks, full=True))
                if docs:
                    return RetrievalResult(mode="document", docs=docs)

        dr = parse_date_range(q, self._today())
        depts = match_departments(q, self.departments())
        scope = build_filter(
            source=SOURCE,
            date_from=dr[0] if dr else None,
            date_to=dr[1] if dr else None,
            departments=depts or None,
        )

        if (dr or depts or re.search(r"\b(latest|recent|new)\b", q, re.I)) and is_listing_question(q):
            rows = self.store.list_docs(scope, limit=_LISTING_LIMIT)
            return RetrievalResult(mode="listing", listing=rows, date_range=dr, departments=depts)

        return self._search(q, scope, dr, depts)

    def _search(self, q: str, scope, dr, depts) -> RetrievalResult:
        dense = self.embed([q])[0]
        sp = sparse.query_vector(q)
        hits = self.store.hybrid_search(dense, sp, self.settings.rerank_candidates, scope)
        if not hits and depts:  # department guess too narrow: keep only the date scope
            scope = build_filter(source=SOURCE, date_from=dr[0] if dr else None, date_to=dr[1] if dr else None)
            hits = self.store.hybrid_search(dense, sp, self.settings.rerank_candidates, scope)
        if not hits:
            return RetrievalResult(mode="none", date_range=dr, departments=depts)

        docs_for_rerank = [
            f"{h.payload.get('display_no', '')} {h.payload.get('subject', '')}\n{h.text}" for h in hits
        ]
        order = self.reranker.order(q, docs_for_rerank)
        top = [hits[i] for i in order[: self.settings.top_k]]

        # Neighbouring chunks by id (no search): same document and part, chunk_index ± window.
        w = self.settings.neighbor_window
        want: List[str] = []
        for h in top:
            p = h.payload
            idx = int(p.get("chunk_index") or 0)
            for j in range(max(0, idx - w), idx + w + 1):
                if j != idx:
                    want.append(chunk_point_id(SOURCE, str(p.get("doc_key")), str(p.get("part")), j))
        extra = {r.id: r for r in self.store.retrieve(want)} if want else {}

        by_doc: Dict[str, DocContext] = {}
        rank: List[str] = []
        for h in top:
            k = str(h.payload.get("doc_key"))
            if k not in by_doc:
                by_doc[k] = DocContext(k, dict(h.payload))
                rank.append(k)
            by_doc[k].chunks.append(h)
        for r in extra.values():
            k = str(r.payload.get("doc_key"))
            if k in by_doc:
                by_doc[k].chunks.append(r)

        budget = self.settings.max_context_chars
        docs: List[DocContext] = []
        for k in rank:
            d = by_doc[k]
            uniq = {c.id: c for c in d.chunks}
            d.chunks = sorted(uniq.values(), key=lambda c: int(c.payload.get("chunk_index") or 0))
            kept = []
            for c in d.chunks:
                if budget - len(c.text) < 0 and docs:
                    break
                budget -= len(c.text)
                kept.append(c)
            if kept:
                d.chunks = kept
                docs.append(d)
            if budget <= 0:
                break
        return RetrievalResult(mode="search", docs=docs, date_range=dr, departments=depts)


def parse_iso(day: str) -> Optional[date]:
    try:
        return datetime.strptime(day, "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return None


__all__ = [
    "CircularRef",
    "DocContext",
    "RetrievalResult",
    "Retriever",
    "is_listing_question",
    "match_departments",
    "parse_circular_refs",
    "parse_date_range",
]
