from __future__ import annotations

import json
import re
import time
from typing import Any, Dict, List, Optional

from apex_backend.libs.tools.store import FileStore
from apex_backend.libs.tools.registry import tool, TOOLS, ToolDef, get_enabled_tools
from apex_backend.libs.tools.registry import run_tool
from apex_backend.libs.tools.general import _resolve_store_pdf_name
# ═══════════════════════════════════════════════════════════════════════════════
# PDF TOOLS (wraps existing pdf_tools.py)
# ═══════════════════════════════════════════════════════════════════════════════
def _get_pdf(args: Dict, store: FileStore):
    name = (args.get("file") or args.get("pdf_file") or "").strip()
    if name and name in store.pdf_indexes:
        return store.pdf_indexes[name]
    if store.pdf_indexes:
        return list(store.pdf_indexes.values())[0]
    return None

@tool("pdf_get_info", "pdf",
      "Get PDF metadata: pages, title, author, sections, size.",
      {"file": "string (optional) — PDF filename, uses first PDF if omitted"})
def tool_pdf_get_info(args: Dict, store: FileStore) -> str:
    idx = _get_pdf(args, store)
    if not idx:
        return "[ERROR] No PDF loaded."
    sections = [s.title for s in idx.sections[:15]]
    return (f"Filename: {idx.filename}\nPages: {idx.total_pages}\n"
            f"Title: {idx.title or '(none)'}\nAuthor: {idx.author or '(none)'}\n"
            f"Characters: {idx.total_chars:,}\nSections ({len(idx.sections)}): {sections}")

@tool("pdf_get_toc", "pdf",
      "Get the REAL table of contents or section outline from the PDF (bookmarks/ToC or detected headings). "
      "Use this FIRST when the user asks for 'table of contents', 'ToC', 'outline', or 'list of sections'. "
      "This is NOT the same as detailed_analysis (which only LLM-summarizes page chunks).",
      {"file": "string (optional)"})
def tool_pdf_get_toc(args: Dict, store: FileStore) -> str:
    idx = _get_pdf(args, store)
    if not idx:
        return "[ERROR] No PDF loaded."
    if idx.toc:
        lines = ["=== TABLE OF CONTENTS ==="]
        for entry in idx.toc:
            indent = "  " * (entry["level"] - 1)
            lines.append(f"{indent}{entry['title']}  (page {entry['page']})")
        return "\n".join(lines)
    if idx.sections:
        lines = ["=== DETECTED SECTIONS ==="]
        for s in idx.sections:
            r = f"p.{s.start_page}" if s.start_page == s.end_page else f"p.{s.start_page}-{s.end_page}"
            lines.append(f"  {s.title}  ({r})")
        return "\n".join(lines)
    return "No ToC or section headings detected."

@tool("pdf_read_page", "pdf",
      "Read full text of a specific page.",
      {"page": "integer — page number (1-indexed)", "file": "string (optional)"})
def tool_pdf_read_page(args: Dict, store: FileStore) -> str:
    idx = _get_pdf(args, store)
    if not idx:
        return "[ERROR] No PDF loaded."
    p = int(args.get("page", 0))
    if p < 1 or p > idx.total_pages:
        return f"[ERROR] Page {p} out of range (1-{idx.total_pages})."
    return f"=== PAGE {p}/{idx.total_pages} ===\n{idx.get_page_text(p)}"

@tool("pdf_read_pages", "pdf",
      "Read text from a page range (max 10 pages at a time).",
      {"start_page": "integer", "end_page": "integer", "file": "string (optional)"})
def tool_pdf_read_pages(args: Dict, store: FileStore) -> str:
    idx = _get_pdf(args, store)
    if not idx:
        return "[ERROR] No PDF loaded."
    s = max(1, int(args.get("start_page", 1)))
    e = min(idx.total_pages, int(args.get("end_page", s)))
    if e - s > 10:
        return f"[ERROR] Max 10 pages. Range {s}-{e} is {e-s+1} pages."
    return f"=== PAGES {s}-{e} ===\n{idx.get_pages_text(s, e)[:12000]}"

@tool("pdf_search", "pdf",
      "Search for text across all PDF pages. Returns page numbers and snippets.",
      {"query": "string — text to search", "file": "string (optional)"})
def tool_pdf_search(args: Dict, store: FileStore) -> str:
    idx = _get_pdf(args, store)
    if not idx:
        return "[ERROR] No PDF loaded."
    q = args.get("query", "")
    if not q:
        return "[ERROR] 'query' required."
    hits = idx.search_text(q)
    if not hits:
        return f"No matches for '{q}'."
    total = sum(h["count"] for h in hits)
    lines = [f"'{q}' — {total} match(es) on {len(hits)} page(s):"]
    for h in hits[:25]:
        lines.append(f"  Page {h['page']} ({h['count']}x): {h['snippet']}")
    return "\n".join(lines)

@tool("pdf_find_section", "pdf",
      "Find and read a named section (fuzzy match on heading).",
      {"section_name": "string — section to find", "file": "string (optional)"})
def tool_pdf_find_section(args: Dict, store: FileStore) -> str:
    idx = _get_pdf(args, store)
    if not idx:
        return "[ERROR] No PDF loaded."
    name = args.get("section_name", "")
    if not name:
        return "[ERROR] 'section_name' required."
    result = idx.find_section(name)
    if not result:
        avail = [s.title for s in idx.sections[:30]]
        return f"Section '{name}' not found. Available: {avail}"
    trunc = "\n[TRUNCATED]" if result["truncated"] else ""
    return f"=== {result['title']} (p.{result['start_page']}-{result['end_page']}) ===\n{result['text']}{trunc}"

@tool("pdf_extract_tables", "pdf",
      "Extract tables from a specific page.",
      {"page": "integer — page number", "file": "string (optional)"})
def tool_pdf_extract_tables(args: Dict, store: FileStore) -> str:
    idx = _get_pdf(args, store)
    if not idx:
        return "[ERROR] No PDF loaded."
    p = int(args.get("page", 0))
    if p < 1 or p > idx.total_pages:
        return f"[ERROR] Page {p} out of range."
    text = idx.get_page_text(p)
    tables = []
    current = []
    for line in text.split("\n"):
        stripped = line.strip()
        if re.search(r"\S\s{2,}\S", stripped) or "\t" in stripped:
            cols = re.split(r"\s{2,}|\t", stripped)
            cols = [c.strip() for c in cols if c.strip()]
            if len(cols) >= 2:
                current.append(cols)
                continue
        if current and len(current) >= 2:
            tables.append(current)
        current = []
    if current and len(current) >= 2:
        tables.append(current)
    if not tables:
        return f"No tables detected on page {p}."
    lines = [f"=== TABLES ON PAGE {p} ==="]
    for i, tbl in enumerate(tables, 1):
        lines.append(f"\nTable {i}:")
        for row in tbl[:30]:
            lines.append(f"  | {' | '.join(row)} |")
    return "\n".join(lines)

@tool("pdf_regex_search", "pdf",
      "Regex search across PDF text layer. Built-in names (use uppercase): PAN_CARD (strict Indian PAN format), "
      "PAN_RELAXED (looser 10-char pattern if OCR garbles the type letter), EMAIL, PHONE, AADHAAR, "
      "AMOUNT, DATE, GSTIN, IFSC, CIN (21-char Indian company ID), DIN (8-digit Director ID near 'DIN' label), "
      "PERCENTAGE, URL. Or pass a raw regex. Args: **pattern** (required), **file** (optional PDF filename; alias **pdf_file**). "
      "Use pattern CIN for company numbers and DIN for director numbers — NOT the literal words in quotes as substring searches. "
      "Output lists all matches per page. Copy values verbatim; never invent IDs.",
      {"pattern": "string — built-in name or raw regex", "file": "string (optional) — PDF filename"})
def tool_pdf_regex_search(args: Dict, store: FileStore) -> str:
    idx = _get_pdf(args, store)
    if not idx:
        return "[ERROR] No PDF loaded."
    from apex_backend.libs.pdf.tools import BUILTIN_PATTERNS
    pat_input = args.get("pattern", "")
    actual = BUILTIN_PATTERNS.get(pat_input.upper(), pat_input)
    hits = idx.regex_search(actual)
    if not hits:
        return f"No matches for '{pat_input}'."
    if hits and "error" in hits[0]:
        return hits[0]["error"]
    total = sum(h["count"] for h in hits)
    all_m: List[str] = []
    for h in hits:
        all_m.extend(h.get("matches") or [])
    unique = list(dict.fromkeys(all_m))[:300]

    # Inverted index: each matched value → sorted page numbers (for user-friendly answers)
    value_pages: Dict[str, set] = defaultdict(set)
    for h in hits:
        try:
            page = int(h.get("page", 0))
        except (TypeError, ValueError):
            page = 0
        if page <= 0:
            continue
        for v in h.get("matches") or []:
            vs = str(v).strip()
            if vs:
                value_pages[vs].add(page)

    lines = [
        f"Pattern: {pat_input!r} → expanded regex: {actual!r}",
        f"Total matches: {total} across {len(hits)} page(s) with hits.",
        "",
        "### Value → page number(s) (MUST include this table in your Final Answer — do not omit pages)",
        "| Match | Page(s) |",
        "| --- | --- |",
    ]
    def _md_cell(s: str) -> str:
        return str(s).replace("|", "\\|").replace("\n", " ").strip()

    row_n = 0
    for val in sorted(value_pages.keys(), key=lambda x: (len(str(x)), str(x))):
        pages = ", ".join(str(p) for p in sorted(value_pages[val]))
        lines.append(f"| {_md_cell(val)} | {_md_cell(pages)} |")
        row_n += 1
        if row_n >= 400:
            lines.append("| … | (more values truncated) |")
            break

    lines.append("")
    lines.append("Per-page matches (page → values; same data as above):")
    for h in hits[:500]:
        page = h.get("page", "?")
        vals = h.get("matches") or []
        if not vals:
            continue
        shown = ", ".join(str(v) for v in vals[:80])
        if len(vals) > 80:
            shown += f" … (+{len(vals) - 80} more on this page)"
        lines.append(f"  Page {page}: {shown}")
    lines.append("")
    lines.append(f"Unique values (deduped, up to 300): {unique}")
    return "\n".join(lines)

# PDF Summary — delegated to the external PDF Summarizer service
# (apex_backend.features.pdf_summarizer; configured with PDF_SUMMARIZER_* env vars).
# The service returns a verified, ready-to-display Markdown summary. Results are kept on the
# FileStore (``store.pdf_summaries``) because the service deletes them 10 minutes after a job ends.

def _coerce_filename_list(v: Any) -> List[str]:
    if v is None or v == "":
        return []
    if isinstance(v, str):
        return [x.strip() for x in re.split(r"[,;]", v) if x.strip()]
    if isinstance(v, (list, tuple)):
        return [str(x).strip() for x in v if str(x).strip()]
    return [str(v).strip()] if str(v).strip() else []


def remember_pdf_summary(store: FileStore, name: str, summary: Any) -> Dict[str, Any]:
    """Store a ``PdfSummary`` on the FileStore under the uploaded file name and return the record."""
    record = dict(summary.to_dict())
    record["created_at"] = time.time()
    if not isinstance(getattr(store, "pdf_summaries", None), dict):
        store.pdf_summaries = {}
    store.pdf_summaries[name] = record
    return record


def summarize_pdf_via_service(store: FileStore, name: str, on_stage=None) -> Dict[str, Any]:
    """Summarize one uploaded PDF with the PDF Summarizer service (or reuse the stored result).

    Raises ``SummarizerError`` / ``SummarizerUnavailable`` with a user-safe message.
    """
    from apex_backend.features.pdf_summarizer import SummarizerError, summarize_pdf

    cached = (getattr(store, "pdf_summaries", None) or {}).get(name)
    if cached and cached.get("markdown"):
        return cached
    data = store.raw_bytes.get(name)
    if not data:
        raise SummarizerError(f"The file {name!r} is no longer in this session. Please upload it again.")
    summary = summarize_pdf(data, name, on_stage=on_stage)
    return remember_pdf_summary(store, name, summary)


@tool("pdf_summarize_document", "pdf",
      "Comprehensive, fact-verified summary of a PDF (any size, including scanned PDFs and 500+ page reports), "
      "produced by the PDF Summarizer service. Returns ready-to-display Markdown: overview, summary, key points, "
      "section-by-section notes. Large documents can take several minutes. "
      "**Multiple PDFs:** with no `file`/`files` args, the backend prefers **this message's** attachment ids "
      "(if the client sent any); otherwise every PDF in the store. Use `file` for one document, or "
      "`files: [\"a.pdf\", \"b.pdf\"]` for a subset. `all_pdfs: true` forces every PDF in session.",
      {"file": "string (optional) — one PDF; if omitted and several PDFs exist, ALL are summarized",
       "files": "list of filenames (optional) — process only these PDFs (must be in session)",
       "all_pdfs": "boolean (optional) — if true, every PDF in session; redundant when file/files omitted for multi-PDF"})
def tool_pdf_summarize_document(args: Dict, store: FileStore, llm_client=None) -> str:
    from apex_backend.features.pdf_summarizer import SummarizerError, SummarizerUnavailable

    if args.get("purpose") == "ppt":
        # Presentation evidence (PPT Generation from a PDF): structured, page-verified
        # records extracted in-house. The normal summary path below is unchanged.
        return _pdf_presentation_evidence(args, store)

    if not store.pdf_indexes:
        return "[ERROR] No PDF loaded."

    file_arg = (args.get("file") or args.get("pdf_file") or "").strip()
    all_flag = bool(args.get("all_pdfs") or args.get("analyze_all_pdfs"))
    listed = _coerce_filename_list(args.get("files"))

    keys: List[str] = []
    nmap = store.pdf_indexes
    if file_arg:
        key = _resolve_store_pdf_name(store, file_arg)
        if not key:
            return (
                f"[ERROR] PDF {file_arg!r} not in session. "
                f"Available: {', '.join(sorted(nmap))}"
            )
        keys = [key]
    elif listed:
        missing: List[str] = []
        for n in listed:
            n0 = str(n).strip()
            if not n0:
                continue
            k = n0 if n0 in nmap else _resolve_store_pdf_name(store, n0)
            if not k or k not in nmap:
                missing.append(n0)
            elif k not in keys:
                keys.append(k)
        if not keys:
            return (
                f"[ERROR] PDF name(s) not in session: {', '.join(missing)}. "
                f"Available: {', '.join(sorted(nmap))}"
            )
    elif all_flag:
        keys = list(nmap)
    else:
        # Prefer what the *current chat request* actually attached, not the whole
        # session: ``pdf_indexes`` can grow past the visible file chips (previous
        # turns, re-uploads with new uniquified server names, etc.).
        scoped: Optional[List[str]] = getattr(store, "request_scoped_file_names", None) or None
        if scoped:
            for raw in scoped:
                raw = str(raw).strip()
                if not raw.lower().endswith(".pdf"):
                    continue
                k = _resolve_store_pdf_name(store, raw) or (raw if raw in nmap else None)
                if k and k in nmap and k not in keys:
                    keys.append(k)
        if not keys:
            keys = list(nmap)

    bodies: List[str] = []
    for key in keys:
        try:
            record = summarize_pdf_via_service(store, key)
            bodies.append(record["markdown"])
        except SummarizerUnavailable as exc:
            # Service off / unreachable: there is no in-house fallback by design.
            return str(exc)
        except SummarizerError as exc:
            bodies.append(f"**{key}:** {exc}")

    if not bodies:
        return "[ERROR] No content could be summarized."
    if len(bodies) == 1:
        return bodies[0]
    return (
        f"# Multi-document summary ({len(bodies)} PDFs)\n\n"
        + "\n\n---\n\n".join(bodies)
    )



# ═══════════════════════════════════════════════════════════════════════════════
# PDF → presentation evidence (purpose="ppt"), used only by PPT Generation
# (apex_backend.libs.apex_ppt.pdf_source). Extracts metrics, datasets and topics
# per section and verifies every record against its page text.
# ═══════════════════════════════════════════════════════════════════════════════
_PPT_PAGES_PER_CHUNK = 25


def _ppt_section_plan(idx) -> List[Dict[str, Any]]:
    """Reading plan from ToC/sections. Each entry: {label, start, end}."""
    plan: List[Dict[str, Any]] = []
    toc = getattr(idx, "toc", None) or []
    sections = getattr(idx, "sections", None) or []
    if len(toc) >= 3:
        top_entries = [e for e in toc if e["level"] <= 2] or toc[:40]
        for i, entry in enumerate(top_entries):
            sp = entry["page"]
            ep = max(sp, top_entries[i + 1]["page"] - 1) if i + 1 < len(top_entries) else idx.total_pages
            plan.append({"label": entry["title"].strip(), "start": sp, "end": ep})
    elif len(sections) >= 3:
        for sec in sections:
            plan.append({"label": sec.title.strip(), "start": sec.start_page, "end": sec.end_page})
    else:
        for s in range(1, idx.total_pages + 1, _PPT_PAGES_PER_CHUNK):
            e = min(s + _PPT_PAGES_PER_CHUNK - 1, idx.total_pages)
            plan.append({"label": f"Pages {s}–{e}", "start": s, "end": e})
    return plan


def _ppt_section_extract(idx, llm_chat, start: int, end: int, section_label: str,
                         total_pages: int, focus: str = "", purpose: str = "ppt") -> Optional[str]:
    text = idx.get_pages_text(start, end)
    if not text or not text.strip():
        return None
    from apex_backend.libs.pdf.presentation import summarize_excerpt
    return summarize_excerpt(idx, llm_chat, start, end, focus)


def _pdf_presentation_evidence(args: Dict, store: FileStore) -> str:
    if not store.pdf_indexes:
        return "[ERROR] No PDF loaded."
    try:
        from apex_backend.libs.llm import chat as llm_chat
    except ImportError:
        return "[ERROR] LLM client required for PDF presentation extraction."
    from apex_backend.libs.pdf.presentation import summarize_for_presentation

    nmap = store.pdf_indexes
    keys: List[str] = []
    for n in _coerce_filename_list(args.get("files")) or [str(args.get("file") or "").strip()]:
        if not n:
            continue
        k = n if n in nmap else _resolve_store_pdf_name(store, n)
        if not k or k not in nmap:
            return f"[ERROR] PDF {n!r} is not in this session. Re-upload it, or remove it to continue without a PDF."
        if k not in keys:
            keys.append(k)
    if not keys:
        # No explicit file: use this request's PDF attachments, else the session's PDFs.
        for raw in (getattr(store, "request_scoped_file_names", None) or []):
            raw = str(raw).strip()
            if not raw.lower().endswith(".pdf"):
                continue
            k = _resolve_store_pdf_name(store, raw) or (raw if raw in nmap else None)
            if k and k in nmap and k not in keys:
                keys.append(k)
        if not keys:
            keys = list(nmap)

    cache = getattr(store, "_pdf_presentation_cache", None)
    if cache is None:
        cache = {}
        store._pdf_presentation_cache = cache
    import hashlib

    bodies: List[str] = []
    for key in keys:
        idx = nmap[key]
        source_bytes = store.raw_bytes.get(key) or store.raw_bytes.get(idx.filename)
        if source_bytes is None:
            source_bytes = (idx.get_pages_text(1, idx.total_pages) or "").encode("utf-8")
        cache_key = (idx.filename, hashlib.sha256(source_bytes).hexdigest(),
                     str(args.get("focus") or ""), str(args.get("max_sections") or ""), "ppt-v2")
        one = cache.get(cache_key)
        if one is None:
            one = summarize_for_presentation(idx, args, llm_chat, _ppt_section_plan, _ppt_section_extract)
            if not one.startswith(("[ERROR]", "[GUARDRAIL_BLOCKED]")):
                if len(cache) >= 8:
                    cache.pop(next(iter(cache)))
                cache[cache_key] = one
        if one.startswith(("[ERROR]", "[GUARDRAIL_BLOCKED]")):
            return one
        bodies.append(one)
    if len(bodies) == 1:
        return bodies[0]
    return json.dumps({"purpose": "ppt", "documents": [json.loads(b) for b in bodies]}, ensure_ascii=False)
