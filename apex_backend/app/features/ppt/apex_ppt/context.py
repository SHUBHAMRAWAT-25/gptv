"""
Context assembler (Stage 2) + insight extraction pre-pass.

Responsibilities:
  - Pull all uploaded text (PDF, Word, HTML, Excel, CSV, code) from the
    shared FileStore.
  - Chunk the combined text semantically into overlapping windows (so no
    fact gets split at a hard boundary) and build an index keyed by
    lowercased tokens.
  - Rank chunks by relevance to a query and return the top-N chunks. This
    is what the per-slide content generator consumes per slide.
  - Extract a structured INSIGHT POOL (quantitative facts, named entities,
    tables, key claims) that becomes the authoritative grounding anchor
    for every slide. We use the LLM for this pre-pass because hand-written
    regex extractors are brittle across heterogeneous documents.

Why not embeddings?
  We keep the existing llm_client stack without adding an embedding
  dependency. A simple lexical TF-style scorer works well for the
  document-level granularity the consulting-deck use case needs.
"""

from __future__ import annotations

import io
import json
import logging
import math
import os
import re
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Tuple

from . import llm_json, prompts

logger = logging.getLogger(__name__)


# ── Tunables ──────────────────────────────────────────────────────────────

DEFAULT_CHUNK_SIZE = int(os.environ.get("APEX_PPT_CHUNK_SIZE", "1800"))
DEFAULT_CHUNK_OVERLAP = int(os.environ.get("APEX_PPT_CHUNK_OVERLAP", "280"))
MAX_TOTAL_CHARS = int(os.environ.get("APEX_PPT_MAX_TOTAL_CHARS", "60000"))
# Cap per-source contribution so a single giant PDF doesn't crowd out
# other uploads in the assembled context.
PER_SOURCE_CAP_CHARS = int(os.environ.get("APEX_PPT_PER_SOURCE_CAP", "22000"))
MAX_CHUNKS_PER_CALL = int(os.environ.get("APEX_PPT_MAX_CHUNKS_PER_CALL", "6"))


# ── Chunk model ───────────────────────────────────────────────────────────


@dataclass
class Chunk:
    """One semantic window of source text."""
    source: str            # filename or synthetic label
    start: int             # char offset in the source
    end: int
    text: str
    kind: str = "text"     # text | table | code | email | slides
    tokens: Tuple[str, ...] = field(default_factory=tuple)  # cached lower-case tokens

    def label(self) -> str:
        return f"[{self.source}::chars {self.start}:{self.end}]"


_STOPWORDS = frozenset("""
a an and are as at be by for from has have in into is it its of on or that the
their there these this to was were will with we you your our they them i me my
mine yours ours theirs he she his her him hers so if but not no nor also any
about after against between through during before until while because each
either neither both can could would should may might must shall do does did
done done being been having had where when which who whom whose what why how
very more most less least some many few much several own same other another
""".split())


_TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z0-9\-]{2,}")


def _tokenize(text: str) -> Tuple[str, ...]:
    return tuple(w.lower() for w in _TOKEN_RE.findall(text or "") if w.lower() not in _STOPWORDS)


# ── Chunking ──────────────────────────────────────────────────────────────


def chunk_text(
    text: str,
    source: str,
    *,
    kind: str = "text",
    size: int = DEFAULT_CHUNK_SIZE,
    overlap: int = DEFAULT_CHUNK_OVERLAP,
) -> List[Chunk]:
    """Split text into overlapping windows on paragraph / sentence boundaries.

    Rather than slicing blindly at N chars, we prefer the nearest paragraph
    break within a window so chunk boundaries fall on natural pause points.
    Overlap carries tail context into the next chunk so facts near a
    boundary remain retrievable.
    """
    text = (text or "").strip()
    if not text:
        return []
    if len(text) <= size:
        return [Chunk(source=source, start=0, end=len(text), text=text, kind=kind, tokens=_tokenize(text))]

    out: List[Chunk] = []
    pos = 0
    n = len(text)

    while pos < n:
        end = min(n, pos + size)
        # Prefer to end on a paragraph or sentence boundary near `end`.
        if end < n:
            window = text[pos:end]
            # Look backwards for the last double-newline, then the last period.
            break_at = window.rfind("\n\n")
            if break_at < size // 2:
                break_at = window.rfind(". ")
            if break_at >= size // 2:
                end = pos + break_at + 1

        piece = text[pos:end].strip()
        if piece:
            out.append(Chunk(
                source=source, start=pos, end=end, text=piece,
                kind=kind, tokens=_tokenize(piece),
            ))
        if end >= n:
            break
        pos = max(end - overlap, pos + 1)

    return out


# ── Source ingest ─────────────────────────────────────────────────────────


def _ingest_pdf(store) -> List[Chunk]:
    chunks: List[Chunk] = []
    for name, idx in (getattr(store, "pdf_indexes", {}) or {}).items():
        per_source: List[str] = []
        total = 0
        try:
            total_pages = getattr(idx, "total_pages", 0) or 0
        except Exception:
            total_pages = 0
        for p in range(1, total_pages + 1):
            try:
                t = (idx.get_page_text(p) or "").strip()
            except Exception:
                t = ""
            if not t:
                continue
            per_source.append(f"[page {p}]\n{t}")
            total += len(t)
            if total >= PER_SOURCE_CAP_CHARS:
                break
        if per_source:
            chunks.extend(chunk_text("\n\n".join(per_source), source=name, kind="text"))
    return chunks


def _ingest_word(store) -> List[Chunk]:
    chunks: List[Chunk] = []
    for name, wf in (getattr(store, "word_files", {}) or {}).items():
        if str(name).lower().endswith(".pptx"):
            # PPTX handled separately by ingest_pptx.
            continue
        t = getattr(wf, "text", "") or ""
        if t.strip():
            chunks.extend(chunk_text(t[:PER_SOURCE_CAP_CHARS * 2], source=name, kind="text"))
    return chunks


def _ingest_html(store) -> List[Chunk]:
    chunks: List[Chunk] = []
    for name, hf in (getattr(store, "html_files", {}) or {}).items():
        t = getattr(hf, "text", "") or ""
        if t.strip():
            chunks.extend(chunk_text(t[:PER_SOURCE_CAP_CHARS * 2], source=name, kind="text"))
    return chunks


def _ingest_csv(store) -> List[Chunk]:
    chunks: List[Chunk] = []
    for name, cf in (getattr(store, "csv_files", {}) or {}).items():
        headers = " | ".join(str(c) for c in (getattr(cf, "columns", None) or [])[:20])
        rows = list((getattr(cf, "data_rows", None) or []))[:60]
        body = "\n".join(" | ".join(str(x) for x in r[:20]) for r in rows)
        blob = f"CSV: {name}\nColumns: {headers}\n{body}"
        chunks.extend(chunk_text(blob, source=name, kind="table"))
    return chunks


def _ingest_excel(store) -> List[Chunk]:
    chunks: List[Chunk] = []
    for name, xf in (getattr(store, "excel_files", {}) or {}).items():
        # The universal_tools suite attaches a summary `.context` blob; if
        # present use it, otherwise fall back to shape-based description.
        ctx = getattr(xf, "context", "") or ""
        if ctx.strip():
            chunks.extend(chunk_text(ctx[:PER_SOURCE_CAP_CHARS * 2], source=name, kind="table"))
    return chunks


def _ingest_email(store) -> List[Chunk]:
    chunks: List[Chunk] = []
    for name, em in (getattr(store, "email_files", {}) or {}).items():
        blob = (
            f"Subject: {getattr(em, 'subject', '')}\n"
            f"From: {getattr(em, 'from_addr', '')}\n\n"
            f"{getattr(em, 'body_text', '') or ''}"
        )
        if blob.strip():
            chunks.extend(chunk_text(blob[:PER_SOURCE_CAP_CHARS], source=name, kind="email"))
    return chunks


def _ingest_code(store) -> List[Chunk]:
    chunks: List[Chunk] = []
    for name, cf in (getattr(store, "code_files", {}) or {}).items():
        # FileStore.CodeFile keeps its text in ``content``; this also covers
        # .txt/.md/.json uploads and the wizard's pasted-text file.
        t = getattr(cf, "content", "") or getattr(cf, "text", "") or ""
        if not isinstance(t, str) or not t.strip():
            continue
        lang = (getattr(cf, "language", "") or "").lower()
        kind = "text" if lang in ("text", "markdown", "") else "code"
        chunks.extend(chunk_text(t[:PER_SOURCE_CAP_CHARS * 2], source=name, kind=kind))
    return chunks


def _ingest_pptx(store) -> List[Chunk]:
    """Extract slide content from uploaded .pptx files for context grounding.

    This is distinct from set_base (which actually uses the file as the
    deck). Here we just mine the text/tables/notes for facts.
    """
    chunks: List[Chunk] = []
    raw = getattr(store, "raw_bytes", {}) or {}
    for name, data in raw.items():
        if not str(name).lower().endswith(".pptx") or not data:
            continue
        try:
            from pptx import Presentation
            prs = Presentation(io.BytesIO(data))
        except Exception:
            continue
        blocks: List[str] = []
        for i, slide in enumerate(prs.slides, 1):
            title = ""
            try:
                if slide.shapes.title and getattr(slide.shapes.title, "has_text_frame", False):
                    title = (slide.shapes.title.text or "").strip()
            except Exception:
                pass
            body_parts: List[str] = []
            for shape in slide.shapes:
                try:
                    if shape.has_text_frame and shape != slide.shapes.title:
                        for p in shape.text_frame.paragraphs:
                            if p.text.strip():
                                body_parts.append(p.text.strip())
                    if getattr(shape, "has_table", False):
                        for row in shape.table.rows:
                            body_parts.append(" | ".join(c.text.strip() for c in row.cells))
                except Exception:
                    continue
            notes = ""
            try:
                if slide.has_notes_slide and slide.notes_slide:
                    nf = slide.notes_slide.notes_text_frame
                    if nf:
                        notes = (nf.text or "").strip()
            except Exception:
                pass
            block = f"[slide {i}] {title}\n" + "\n".join(body_parts)
            if notes:
                block += f"\nNotes: {notes[:400]}"
            blocks.append(block)
        full = "\n\n".join(blocks)
        if full.strip():
            chunks.extend(chunk_text(full[:PER_SOURCE_CAP_CHARS * 2], source=name, kind="slides"))
    return chunks


def ingest_all(store) -> List[Chunk]:
    """Ingest every source present in the FileStore into Chunks."""
    chunks: List[Chunk] = []
    if store is None:
        return chunks
    # Order matters mildly for downstream ranking — put "primary" sources
    # (PDF, Word, PPTX) first.
    for fn in (_ingest_pdf, _ingest_word, _ingest_pptx, _ingest_html,
               _ingest_csv, _ingest_excel, _ingest_email, _ingest_code):
        try:
            chunks.extend(fn(store))
        except Exception as exc:
            logger.warning("[apex_ppt.context] ingest failed for %s: %s", fn.__name__, exc)
    return chunks


def ingest_text(text: str, source: str = "inline") -> List[Chunk]:
    """Ingest raw text (e.g. a large paste pasted directly into chat)."""
    return chunk_text(text, source=source, kind="text")


# ── Ranking ───────────────────────────────────────────────────────────────


def _build_idf(chunks: List[Chunk]) -> Dict[str, float]:
    """Compute IDF across the chunk corpus so rare terms score higher.

    Pre-computing once per assembly gives us Okapi-BM25-lite behavior
    without a heavyweight dependency.
    """
    n = len(chunks) or 1
    df: Dict[str, int] = {}
    for c in chunks:
        for tok in set(c.tokens):
            df[tok] = df.get(tok, 0) + 1
    idf = {tok: math.log(1 + (n - f + 0.5) / (f + 0.5)) for tok, f in df.items()}
    return idf


def rank_chunks(
    chunks: List[Chunk],
    query: str,
    *,
    top_k: int = MAX_CHUNKS_PER_CALL,
    idf: Optional[Dict[str, float]] = None,
) -> List[Chunk]:
    """Rank chunks by lexical relevance to `query`. Returns the top_k.

    We score by sum(tf * idf) for query tokens; chunks that hit more rare
    terms win. Empty queries return the first top_k chunks as-is.
    """
    if not chunks:
        return []
    q_tokens = [t for t in _tokenize(query) if t]
    if not q_tokens:
        return chunks[:top_k]
    idf = idf or _build_idf(chunks)
    scored: List[Tuple[float, Chunk]] = []
    for c in chunks:
        if not c.tokens:
            continue
        tf: Dict[str, int] = {}
        for t in c.tokens:
            tf[t] = tf.get(t, 0) + 1
        score = 0.0
        for qt in q_tokens:
            if qt in tf:
                score += tf[qt] * idf.get(qt, 1.0)
        if score > 0:
            scored.append((score, c))
    scored.sort(key=lambda x: -x[0])
    return [c for _, c in scored[:top_k]]


# ── Insight extraction pre-pass ───────────────────────────────────────────


@dataclass
class InsightPool:
    """Authoritative grounding facts extracted from source before planning."""
    quantitative_facts: List[str] = field(default_factory=list)
    named_entities:     List[str] = field(default_factory=list)
    dates:              List[str] = field(default_factory=list)
    key_claims:         List[str] = field(default_factory=list)
    tabular_data:       List[Dict[str, Any]] = field(default_factory=list)
    topics:             List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "quantitative_facts": list(self.quantitative_facts),
            "named_entities":     list(self.named_entities),
            "dates":              list(self.dates),
            "key_claims":         list(self.key_claims),
            "tabular_data":       list(self.tabular_data),
            "topics":             list(self.topics),
        }

    def is_empty(self) -> bool:
        return not (
            self.quantitative_facts or self.named_entities or self.key_claims
            or self.tabular_data or self.topics
        )

    def to_compact_json(self, *, max_chars: int = 3500) -> str:
        payload = self.to_dict()
        s = json.dumps(payload, ensure_ascii=False)
        if len(s) <= max_chars:
            return s
        # Progressively trim each list until we fit.
        for key in ("tabular_data", "topics", "named_entities", "dates", "key_claims", "quantitative_facts"):
            while len(s) > max_chars and payload.get(key):
                payload[key] = payload[key][:-1]
                s = json.dumps(payload, ensure_ascii=False)
        return s


# Cheap regex fallback when the LLM pass is unavailable or fails.
_NUMERIC_FACT_RE = re.compile(
    r"[A-Z][^.\n]{5,180}?\d[\d,\.]*\s*(?:%|bps|bn|m|million|billion|crore|lakh|USD|INR|EUR|\$|₹)[^.\n]{0,80}?\.",
)


def extract_insights(
    chunks: List[Chunk],
    *,
    cap_chars: int = 16000,
    use_llm: bool = True,
) -> InsightPool:
    """Build the InsightPool from a set of chunks.

    Strategy:
      1. Concatenate the highest-ranked chunks up to cap_chars.
      2. Ask the LLM to extract structured facts (insight_extraction_prompt).
      3. On failure, fall back to regex-based numeric-sentence extraction
         plus the top N tokens as topic anchors.
    """
    if not chunks:
        return InsightPool()

    joined = []
    total = 0
    for c in chunks:
        piece = f"{c.label()}\n{c.text}"
        if total + len(piece) > cap_chars:
            break
        joined.append(piece)
        total += len(piece)
    blob = "\n\n".join(joined)
    if not blob.strip():
        return InsightPool()

    if use_llm:
        try:
            result = llm_json.call_json(
                prompts.insight_extraction_prompt(),
                f"SOURCE TEXT:\n{blob}\n\nExtract now.",
                temperature=0.05,
                max_tokens=2200,
                fallback=None,
                call_site="ppt_insight",
            )
        except Exception:
            result = None
        if isinstance(result, dict):
            return InsightPool(
                quantitative_facts=[str(x) for x in (result.get("quantitative_facts") or [])][:40],
                named_entities=[str(x) for x in (result.get("named_entities") or [])][:40],
                dates=[str(x) for x in (result.get("dates") or [])][:40],
                key_claims=[str(x) for x in (result.get("key_claims") or [])][:40],
                tabular_data=[t for t in (result.get("tabular_data") or []) if isinstance(t, dict)][:6],
                topics=[str(x) for x in (result.get("topics") or [])][:40],
            )

    # Fallback extraction.
    return _fallback_extract(blob)


def _fallback_extract(blob: str) -> InsightPool:
    """Cheap regex-only extractor used when the LLM pre-pass fails."""
    facts = []
    for m in _NUMERIC_FACT_RE.finditer(blob):
        s = m.group(0).strip()
        if 30 <= len(s) <= 240:
            facts.append(s)
        if len(facts) >= 40:
            break
    # Top topics: most common rare tokens.
    tokens: Dict[str, int] = {}
    for t in _tokenize(blob):
        tokens[t] = tokens.get(t, 0) + 1
    topics = [t for t, _ in sorted(tokens.items(), key=lambda kv: -kv[1]) if len(t) > 4][:25]
    # Cheap named-entity guess: capitalized runs.
    ents = list({m.group(0).strip() for m in re.finditer(r"\b[A-Z][A-Za-z]+(?:\s+[A-Z][A-Za-z]+){0,3}", blob)})[:30]
    # Dates: 4-digit years or common date patterns.
    dates = list({m.group(0) for m in re.finditer(r"\b(?:19|20)\d{2}(?:-\d{2}){0,2}|\b(?:Q[1-4]\s*FY\d{2})\b", blob)})[:30]
    return InsightPool(
        quantitative_facts=facts,
        named_entities=ents,
        dates=dates,
        key_claims=facts[:20],
        tabular_data=[],
        topics=topics,
    )


# ── Top-level assembly API ────────────────────────────────────────────────


@dataclass
class AssembledContext:
    chunks: List[Chunk] = field(default_factory=list)
    idf: Dict[str, float] = field(default_factory=dict)
    insights: InsightPool = field(default_factory=InsightPool)
    total_chars: int = 0
    full_text_preview: str = ""  # short excerpt used by profiler / planner
    # Verified PDF evidence (metrics, datasets, topics, limitations) when the deck
    # is built from an attached PDF; None for every other source.
    presentation_source: Optional[Dict[str, Any]] = None

    def chunks_for_slide(self, query: str, top_k: int = MAX_CHUNKS_PER_CALL) -> List[str]:
        """Return the top_k chunks for a given slide query as plain strings."""
        ranked = rank_chunks(self.chunks, query, top_k=top_k, idf=self.idf)
        return [f"{c.label()}\n{c.text}" for c in ranked]

    def has_any_source(self) -> bool:
        return bool(self.chunks)


def assemble_context(
    user_query: str,
    store,
    *,
    run_insight_pass: bool = True,
    extra_text: str = "",
    use_store: bool = True,
) -> AssembledContext:
    """Build the grounded context block the pipeline operates on."""
    chunks = ingest_all(store) if use_store else []
    if extra_text.strip():
        chunks.extend(ingest_text(extra_text, source="inline"))
    # Budget: keep under MAX_TOTAL_CHARS by trimming excess chunks.
    total = 0
    trimmed: List[Chunk] = []
    for c in chunks:
        if total + len(c.text) > MAX_TOTAL_CHARS:
            break
        trimmed.append(c)
        total += len(c.text)

    idf = _build_idf(trimmed)

    # Insight pass sees chunks ranked against the user query so we
    # preferentially extract from material most likely to matter.
    ranked_for_insights = rank_chunks(trimmed, user_query, top_k=12, idf=idf) or trimmed[:12]
    insights = extract_insights(ranked_for_insights, use_llm=run_insight_pass)

    preview_parts: List[str] = []
    preview_budget = 2500
    for c in trimmed:
        if preview_budget <= 0:
            break
        piece = c.text[:max(0, preview_budget)]
        preview_parts.append(piece)
        preview_budget -= len(piece)
    preview = "\n\n".join(preview_parts)

    return AssembledContext(
        chunks=trimmed,
        idf=idf,
        insights=insights,
        total_chars=total,
        full_text_preview=preview,
    )
