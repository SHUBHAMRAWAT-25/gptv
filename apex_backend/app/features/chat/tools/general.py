from __future__ import annotations

import difflib
import os
import re
import time
from typing import Any, Dict, List, Optional

from app.features.chat.tools.store import FileStore
from app.features.chat.tools.registry import tool, TOOLS, ToolDef, get_enabled_tools
# ═══════════════════════════════════════════════════════════════════════════════
# GENERAL TOOLS
# ═══════════════════════════════════════════════════════════════════════════════
@tool("list_files", "general",
      "List all uploaded files with type, size, and key metadata.",
      {})
def tool_list_files(args: Dict, store: FileStore) -> str:
    lines = ["=== UPLOADED FILES ===\n"]
    for name, idx in store.pdf_indexes.items():
        lines.append(f"  📄 {name} — PDF, {idx.total_pages} pages, {idx.total_chars:,} chars")
    for name, ef in store.excel_files.items():
        sheet_info = ", ".join(f"{s['name']}({s['rows']}r)" for s in ef.sheets)
        lines.append(f"  📊 {name} — Excel, {len(ef.sheets)} sheet(s): {sheet_info}")
    for name, wf in store.word_files.items():
        lines.append(f"  📝 {name} — Word, {len(wf.text):,} chars, {len(wf.paragraphs)} para(s), {len(wf.tables)} table(s)")
    for name, cf in store.csv_files.items():
        lines.append(f"  📈 {name} — CSV, {cf.rows} rows, cols: {cf.columns[:8]}")
    for name, em in store.email_files.items():
        subj = (em.subject or "(no subject)")[:60]
        lines.append(
            f"  ✉️ {name} — Email, subj: {subj!r}, {len(em.body_text):,} chars body"
        )
    for name, cf in store.code_files.items():
        lines.append(f"  💻 {name} — {cf.language}, {cf.size:,} bytes, {cf.content.count(chr(10))+1} lines")
    lines.append(f"\nTotal: {store.file_count()} file(s)")
    return "\n".join(lines)

@tool("email_read", "email",
      "Read an uploaded .eml or .msg email: Subject, From, To, Date, and message body. "
      "Always use this for reply/draft tasks on attached mail.",
      {"filename": "string — optional email filename; default first mail",
       "max_chars": "optional int — max body chars (default 120000)"})
def tool_email_read(args: Dict, store: FileStore) -> str:
    if not store.email_files:
        return "[ERROR] No email files (.eml/.msg) in session. Upload an email first."
    name = (args.get("filename") or "").strip()
    if not name:
        name = list(store.email_files.keys())[0]
    if name not in store.email_files:
        return f"[ERROR] No email file '{name}'. Available: {list(store.email_files.keys())}"
    em = store.email_files[name]
    try:
        max_chars = int(args.get("max_chars", 120000))
    except (TypeError, ValueError):
        max_chars = 120000
    max_chars = max(1000, min(max_chars, 500000))
    body = em.body_text
    if len(body) > max_chars:
        body = body[:max_chars] + "\n\n... [body truncated; increase max_chars in email_read if needed]"
    return (
        f"=== EMAIL FILE: {name} ===\n"
        f"Subject: {em.subject}\n"
        f"From: {em.from_addr}\n"
        f"To: {em.to_addr}\n"
        f"Date: {em.date}\n\n"
        f"--- Body ---\n{body}"
    )

@tool("search_all", "general",
      "Search for a text string across ALL uploaded files. Returns matches with context.",
      {"query": "string — text to search for"})
def tool_search_all(args: Dict, store: FileStore) -> str:
    query = args.get("query", "")
    if not query:
        return "[ERROR] 'query' required."
    results = []
    q_lower = query.lower()

    for name, idx in store.pdf_indexes.items():
        hits = idx.search_text(query)
        if hits:
            total = sum(h["count"] for h in hits)
            pages = [str(h["page"]) for h in hits[:5]]
            results.append(f"📄 {name}: {total} match(es) on pages {', '.join(pages)}")

    for name, ef in store.excel_files.items():
        for sh in ef.sheets:
            for i, row in enumerate(sh.get("rows_data", [])[:200]):
                if any(q_lower in str(cell).lower() for cell in row):
                    results.append(f"📊 {name} [{sh['name']}] row {i+1}: {row[:5]}")
                    break

    for name, wf in store.word_files.items():
        count = wf.text.lower().count(q_lower)
        if count:
            idx_pos = wf.text.lower().find(q_lower)
            snippet = wf.text[max(0, idx_pos-50):idx_pos+len(query)+50].replace("\n", " ")
            results.append(f"📝 {name}: {count} match(es) — ...{snippet}...")

    for name, em in store.email_files.items():
        hay = f"{em.subject}\n{em.from_addr}\n{em.to_addr}\n{em.body_text}".lower()
        if q_lower in hay:
            idx_pos = hay.find(q_lower)
            blob = f"{em.subject} {em.body_text}"
            snippet = blob[max(0, idx_pos - 40): idx_pos + len(query) + 80].replace("\n", " ")
            results.append(f"✉️ {name}: match — ...{snippet}...")

    for name, cf in store.csv_files.items():
        for i, row in enumerate(cf.data_rows[:200]):
            if any(q_lower in str(cell).lower() for cell in row):
                results.append(f"📈 {name} row {i+1}: {row[:5]}")
                break

    for name, cf in store.code_files.items():
        lines_found = []
        for i, line in enumerate(cf.content.split("\n"), 1):
            if q_lower in line.lower():
                lines_found.append((i, line.strip()[:100]))
        if lines_found:
            hits_preview = "; ".join(f"L{n}: {t}" for n, t in lines_found[:3])
            results.append(f"💻 {name}: {len(lines_found)} match(es) — {hits_preview}")

    if not results:
        return f"No matches for '{query}' in any uploaded file."
    return f"Search results for '{query}' ({len(results)} files):\n\n" + "\n".join(results)

def _resolve_store_pdf_name(store: FileStore, name: str) -> Optional[str]:
    """Return the canonical PDF key in store.pdf_indexes (case-insensitive match)."""
    if name in store.pdf_indexes:
        return name
    nl = name.lower().strip()
    for k in store.pdf_indexes:
        if k.lower() == nl:
            return k
    return None

def _normalize_pdf_text_for_diff(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip())

def _pdf_text_up_to_chars(idx, max_chars: int) -> str:
    """Concatenate page text until max_chars (avoids multi‑MB strings for ratio())."""
    parts: List[str] = []
    n = 0
    for p in range(1, idx.total_pages + 1):
        t = idx.get_page_text(p)
        if not t:
            continue
        if n + len(t) >= max_chars:
            parts.append(t[: max(0, max_chars - n)])
            break
        parts.append(t)
        n += len(t)
    return "\n".join(parts)

def _similarity_ratio_truncated(a: str, b: str, max_len: int) -> float:
    """``SequenceMatcher.ratio()`` is O(n²) in the worst case; cap string length for responsiveness."""
    if not a and not b:
        return 1.0
    if not a or not b:
        return 0.0
    if max_len > 0:
        a = a[:max_len]
        b = b[:max_len]
    if a == b:
        return 1.0
    return difflib.SequenceMatcher(None, a, b).ratio()

def _compare_pdf_pair(store: FileStore, f1: str, f2: str, generate_excel: bool) -> str:
    """
    Deep comparison for two PDFs: per-page similarity, section headings, optional Excel workbook.

    Large DRHPs: full-document ``SequenceMatcher`` + ``unified_diff`` on all lines is O(n²)
    and can block the server for minutes. We cap samples for overall similarity and skip
    unified diff when max page count exceeds a threshold.
    """
    import logging

    _log = logging.getLogger("apex.pdf_diff")

    pdf1 = _resolve_store_pdf_name(store, f1)
    pdf2 = _resolve_store_pdf_name(store, f2)
    if not pdf1 or not pdf2:
        return "[ERROR] Both files must be uploaded PDFs (check exact filenames in inventory)."
    idx1 = store.pdf_indexes[pdf1]
    idx2 = store.pdf_indexes[pdf2]

    max_chars_overall = int(os.environ.get("APEX_PDF_DIFF_MAX_CHARS_OVERALL", str(400_000)))
    # Never feed hundreds of k chars into SequenceMatcher.ratio() — it can block for minutes.
    max_chars_overall_ratio = int(os.environ.get("APEX_PDF_DIFF_MAX_CHARS_OVERALL_RATIO", str(50_000)))
    max_chars_per_page = int(os.environ.get("APEX_PDF_DIFF_MAX_CHARS_PER_PAGE", str(8_192)))
    max_pages_unified = int(os.environ.get("APEX_PDF_DIFF_MAX_PAGES_FOR_UNIFIED", "80"))

    _log.info(
        "pdf diff start %s vs %s pages=%s/%s",
        pdf1,
        pdf2,
        idx1.total_pages,
        idx2.total_pages,
    )

    # Overall similarity: sample text, then ratio() on capped normalized strings only
    s1 = _pdf_text_up_to_chars(idx1, max_chars_overall)
    s2 = _pdf_text_up_to_chars(idx2, max_chars_overall)
    n1 = _normalize_pdf_text_for_diff(s1)
    n2 = _normalize_pdf_text_for_diff(s2)
    overall_ratio = _similarity_ratio_truncated(n1, n2, max_chars_overall_ratio)
    truncated_note = ""
    if max(len(n1), len(n2)) > max_chars_overall_ratio:
        truncated_note = (
            f"\n*Overall similarity compares the first ~{max_chars_overall_ratio:,} normalized characters "
            f"per document (SequenceMatcher on full DRHP text would hang the server).*"
        )
    if max(idx1.total_chars, idx2.total_chars) > max_chars_overall:
        truncated_note += (
            f"\n*Text sample for extraction was capped at ~{max_chars_overall:,} characters per file.*"
        )

    max_pages = max(idx1.total_pages, idx2.total_pages)
    per_page_rows = []
    _t0 = time.monotonic()
    for p in range(1, max_pages + 1):
        if p == 1 or p % 64 == 0:
            _log.info(
                "pdf diff per-page progress %s/%s (%.1fs)",
                p,
                max_pages,
                time.monotonic() - _t0,
            )
        t1 = idx1.get_page_text(p) if p <= idx1.total_pages else ""
        t2 = idx2.get_page_text(p) if p <= idx2.total_pages else ""
        c1, c2 = len(t1), len(t2)
        nt1 = _normalize_pdf_text_for_diff(t1)
        nt2 = _normalize_pdf_text_for_diff(t2)
        if not t1 and t2:
            status = f"only in {pdf2}"
            sim = 0.0
        elif t1 and not t2:
            status = f"only in {pdf1}"
            sim = 0.0
        elif not t1 and not t2:
            status = "both empty"
            sim = 1.0
        else:
            sim = _similarity_ratio_truncated(nt1, nt2, max_chars_per_page)
            if sim >= 0.995:
                status = "match"
            elif sim >= 0.85:
                status = "similar"
            else:
                status = "different"
        per_page_rows.append([p, c1, c2, round(sim, 4), status])

    _log.info(
        "pdf diff per-page finished %s rows in %.1fs",
        len(per_page_rows),
        time.monotonic() - _t0,
    )

    short1 = (pdf1[:24] + "…") if len(pdf1) > 25 else pdf1
    short2 = (pdf2[:24] + "…") if len(pdf2) > 25 else pdf2

    summary_headers = ["Metric", short1, short2]
    summary_rows = [
        ["Total pages", idx1.total_pages, idx2.total_pages],
        ["Total characters (extracted)", idx1.total_chars, idx2.total_chars],
        ["Overall text similarity (0–1)", round(overall_ratio, 4), ""],
    ]
    extra1 = max(0, idx1.total_pages - idx2.total_pages)
    extra2 = max(0, idx2.total_pages - idx1.total_pages)
    if extra1 or extra2:
        summary_rows.append(["Extra pages vs the other file", extra1, extra2])

    sections_rows = []
    m1 = {s.title: (s.start_page, s.end_page) for s in idx1.sections}
    m2 = {s.title: (s.start_page, s.end_page) for s in idx2.sections}
    for title in sorted(set(m1.keys()) | set(m2.keys())):
        p1 = f"{m1[title][0]}–{m1[title][1]}" if title in m1 else ""
        p2 = f"{m2[title][0]}–{m2[title][1]}" if title in m2 else ""
        note = ""
        if title in m1 and title not in m2:
            note = f"only in {pdf1}"
        elif title in m2 and title not in m1:
            note = f"only in {pdf2}"
        elif title in m1 and title in m2 and m1[title] != m2[title]:
            note = "page range differs"
        sections_rows.append([title[:200], p1, p2, note])

    max_pg = max(idx1.total_pages, idx2.total_pages)
    if max_pg <= max_pages_unified:
        lines1: List[str] = []
        lines2: List[str] = []
        for p in range(1, idx1.total_pages + 1):
            lines1.extend(idx1.get_page_text(p).splitlines())
        for p in range(1, idx2.total_pages + 1):
            lines2.extend(idx2.get_page_text(p).splitlines())
        ud_lines = list(
            difflib.unified_diff(
                lines1,
                lines2,
                fromfile=pdf1,
                tofile=pdf2,
                lineterm="",
            )
        )
        ud_preview = "\n".join(ud_lines[:120])
        if len(ud_lines) > 120:
            ud_preview += f"\n... ({len(ud_lines) - 120} more diff lines; see Excel / per-page table)"
    else:
        ud_preview = (
            f"(Unified line diff omitted: max page count {max_pg} exceeds {max_pages_unified}. "
            "Use the per-page similarity table and Excel workbook below.)"
        )

    lines_out = [
        f"=== PDF vs PDF: {pdf1} vs {pdf2} ===",
        "",
        f"Overall normalized text similarity: {overall_ratio:.4f} (1.0 = identical){truncated_note}",
        f"Pages: {idx1.total_pages} vs {idx2.total_pages}; chars extracted: {idx1.total_chars:,} vs {idx2.total_chars:,}",
        "",
        "=== Per-page (same page number aligned) ===",
        f"*Similarity per page uses the first {max_chars_per_page:,} normalized characters of each page.*",
        f"{'Pg':>3}  {'Chars':>7} {'Chars':>7}  {'Sim':>6}  Status",
        f"{'':>3}  {short1[:7]:>7} {short2[:7]:>7}",
    ]
    for row in per_page_rows[: min(len(per_page_rows), 50)]:
        lines_out.append(
            f"{row[0]:>3}  {row[1]:>7} {row[2]:>7}  {row[3]:>6}  {row[4]}"
        )
    if len(per_page_rows) > 50:
        lines_out.append(f"... ({len(per_page_rows) - 50} more pages in Excel download)")

    lines_out.extend(["", "=== Unified diff (first 120 lines) ===", ud_preview])

    sheets_data: List[Dict[str, Any]] = [
        {"name": "Summary", "headers": summary_headers, "rows": summary_rows},
        {
            "name": "Per-page",
            "headers": ["Page", f"Chars ({short1})", f"Chars ({short2})", "Similarity", "Status"],
            "rows": per_page_rows,
        },
    ]
    if sections_rows:
        sheets_data.append(
            {
                "name": "Sections",
                "headers": ["Section heading", f"Pages ({short1})", f"Pages ({short2})", "Notes"],
                "rows": sections_rows,
            }
        )

    excel_note = ""
    if generate_excel:
        try:
            from app.shared.parsers.file_parsers import generate_excel

            safe = re.sub(r'[^\w\-]+', "_", f"{os.path.splitext(pdf1)[0]}_vs_{os.path.splitext(pdf2)[0]}")[:80]
            excel_bytes, fname = generate_excel(sheets_data, f"{safe}_diff.xlsx")
            store._last_excel = (excel_bytes, fname)
            excel_note = (
                f"\n\n[EXCEL_GENERATED] Comparison workbook ({len(sheets_data)} sheet(s)) ready for download — {fname}."
            )
        except Exception as e:
            excel_note = f"\n\n[Excel export failed: {e}]"

    _log.info("pdf diff done %s vs %s", pdf1, pdf2)
    return "\n".join(lines_out) + excel_note

@tool("compare_files", "general",
      "Compare two uploaded files: show structural differences, common themes, or content overlap.",
      {"file1": "string — first filename", "file2": "string — second filename"})
def tool_compare_files(args: Dict, store: FileStore) -> str:
    f1, f2 = args.get("file1", ""), args.get("file2", "")
    if not f1 or not f2:
        return "[ERROR] Both 'file1' and 'file2' are required."

    def _get_summary(name):
        if name in store.pdf_indexes:
            idx = store.pdf_indexes[name]
            return f"PDF: {idx.total_pages} pages, {idx.total_chars:,} chars. Sections: {[s.title for s in idx.sections[:10]]}"
        if name in store.excel_files:
            ef = store.excel_files[name]
            return f"Excel: {len(ef.sheets)} sheets. " + "; ".join(f"{s['name']}: {s['rows']}r x {len(s['columns'])}c" for s in ef.sheets)
        if name in store.word_files:
            wf = store.word_files[name]
            return f"Word: {len(wf.text):,} chars, {len(wf.paragraphs)} paragraphs, {len(wf.tables)} tables"
        if name in store.csv_files:
            cf = store.csv_files[name]
            return f"CSV: {cf.rows} rows, columns: {cf.columns}"
        if name in store.email_files:
            em = store.email_files[name]
            return (
                f"Email: subj={em.subject[:120]!r}, {len(em.body_text):,} chars body, "
                f"From={em.from_addr[:80]!r}"
            )
        if name in store.code_files:
            cf = store.code_files[name]
            return f"Code ({cf.language}): {cf.size} bytes, {cf.content.count(chr(10))+1} lines"
        return "(not found)"

    return (f"=== COMPARISON ===\n\n"
            f"File 1: {f1}\n  {_get_summary(f1)}\n\n"
            f"File 2: {f2}\n  {_get_summary(f2)}\n\n"
            f"(Use file-specific read tools to get actual content for deeper comparison)")

