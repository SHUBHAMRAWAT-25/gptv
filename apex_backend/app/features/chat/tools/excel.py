from __future__ import annotations

import os
from typing import Any, Dict, List, Optional

from app.features.chat.tools.store import CsvFile, ExcelFile, FileStore
from app.features.chat.tools.registry import tool, TOOLS, ToolDef, get_enabled_tools
from app.features.chat.tools.pdf import _get_pdf
# ═══════════════════════════════════════════════════════════════════════════════
# EXCEL TOOLS
# ═══════════════════════════════════════════════════════════════════════════════
def _get_excel(args: Dict, store: FileStore) -> Optional[ExcelFile]:
    name = args.get("file", "")
    if name and name in store.excel_files:
        return store.excel_files[name]
    if store.excel_files:
        return list(store.excel_files.values())[0]
    return None

def _get_csv(args: Dict, store: FileStore) -> Optional[CsvFile]:
    name = args.get("file", "")
    if name and name in store.csv_files:
        return store.csv_files[name]
    if store.csv_files:
        return list(store.csv_files.values())[0]
    return None

def _to_int(v: Any, default: int, min_value: int = 0, max_value: Optional[int] = None) -> int:
    try:
        n = int(v)
    except Exception:
        n = default
    if n < min_value:
        n = min_value
    if max_value is not None and n > max_value:
        n = max_value
    return n

def _sheet_by_ref(ef: ExcelFile, sheet_ref: str) -> Optional[Dict[str, Any]]:
    for s in ef.sheets:
        if str(s.get("sheet_index")) == sheet_ref or str(s.get("name", "")).lower() == sheet_ref.lower():
            return s
    return None

def _store_excel_artifact(store: FileStore, sheet_name: str, headers: List[str], rows: List[List[Any]], filename: str) -> Optional[str]:
    try:
        from app.shared.parsers.file_parsers import generate_excel
        sheets_data = [{
            "name": str(sheet_name)[:31] or "Results",
            "headers": [str(h) for h in headers],
            "rows": [[str(v) for v in row] for row in rows],
        }]
        eb, ef = generate_excel(sheets_data, filename)
        store._last_excel = (eb, ef)
        return ef
    except Exception:
        return None

@tool("excel_list_sheets", "excel",
      "List all sheets with column names, row counts, and detected patterns (When/Then etc).",
      {"file": "string (optional) — Excel filename"})
def tool_excel_list_sheets(args: Dict, store: FileStore) -> str:
    ef = _get_excel(args, store)
    if not ef:
        return "[ERROR] No Excel file loaded."
    lines = [f"=== {ef.name} — {len(ef.sheets)} sheet(s) ==="]
    for s in ef.sheets:
        wt = " [When/Then detected]" if s.get("when_then") else ""
        lines.append(f"\n  Sheet {s.get('sheet_index', '?')}: {s['name']}{wt}")
        lines.append(f"    Rows: {s['rows']}, Columns: {s['columns']}")
    return "\n".join(lines)

@tool("excel_analyze_all_sheets", "excel",
      "COMPREHENSIVE: Analyze EVERY sheet in the Excel file. Returns full content and structure for each sheet. "
      "Use for 'analyze Excel', 'overview', 'understand the data' — complete coverage of all sheets.",
      {"file": "string (optional) — Excel filename",
       "max_rows_per_sheet": "int (optional, default 250) — max rows to include per sheet for detailed output",
       "offset_per_sheet": "int (optional, default 0) — row offset for pagination"})
def tool_excel_analyze_all_sheets(args: Dict, store: FileStore) -> str:
    ef = _get_excel(args, store)
    if not ef:
        return "[ERROR] No Excel file loaded."
    max_rows = _to_int(args.get("max_rows_per_sheet", 250), 250, min_value=1, max_value=5000)
    offset = _to_int(args.get("offset_per_sheet", 0), 0, min_value=0, max_value=200000)
    chars_per_sheet = 6000

    parts = [f"# COMPREHENSIVE EXCEL ANALYSIS — {ef.name}\n\n**Total sheets**: {len(ef.sheets)}\n"]
    for si, s in enumerate(ef.sheets):
        name = s.get("name", f"Sheet{si+1}")
        rows = s.get("rows", 0)
        cols = s.get("columns", [])
        all_rows = s.get("rows_data", [])
        rows_data = all_rows[offset: offset + max_rows]

        part = f"\n## Sheet {si+1}: {name} ({rows} rows, {len(cols)} columns)\n\n"
        part += f"**Window**: offset={offset}, limit={max_rows}, returned={len(rows_data)}\n\n"
        part += f"**Columns**: {', '.join(str(c) for c in cols[:25])}"
        if len(cols) > 25:
            part += f" ... +{len(cols)-25}"
        part += "\n\n"

        if cols and rows_data:
            header = " | ".join(str(c) for c in cols)
            sep = " | ".join(["---"] * len(cols))
            table_lines = [header, sep]
            for row in rows_data:
                padded = list(row) + [""] * (len(cols) - len(row))
                table_lines.append(" | ".join(str(v)[:100] for v in padded[:len(cols)]))
            table_str = "\n".join(table_lines)
            if len(table_str) > chars_per_sheet - 500:
                table_str = table_str[:chars_per_sheet - 500] + "\n\n[... more rows truncated ...]"
            part += table_str
        else:
            part += "(No data rows)"
        parts.append(part)

    return "\n".join(parts)

@tool("excel_read_sheet", "excel",
      "Read data from a specific sheet (by name or index). Returns full table as markdown.",
      {"sheet": "string or integer — sheet name or 1-based index", "file": "string (optional)",
       "offset": "int (optional, default 0) — row offset for pagination",
       "limit": "int (optional, default 150) — row limit for pagination",
       "max_result_chars": "int (optional, default 12000) — if exceeded, returns summary + downloadable Excel artifact"})
def tool_excel_read_sheet(args: Dict, store: FileStore) -> str:
    ef = _get_excel(args, store)
    if not ef:
        return "[ERROR] No Excel file loaded."
    sheet_ref = str(args.get("sheet", "1"))
    offset = _to_int(args.get("offset", 0), 0, min_value=0, max_value=200000)
    limit = _to_int(args.get("limit", args.get("max_rows", 150)), 150, min_value=1, max_value=10000)
    max_result_chars = _to_int(args.get("max_result_chars", 12000), 12000, min_value=500, max_value=100000)
    target = _sheet_by_ref(ef, sheet_ref)
    if not target:
        avail = [f"{s.get('sheet_index')}: {s['name']}" for s in ef.sheets]
        return f"Sheet '{sheet_ref}' not found. Available: {avail}"
    all_rows = target.get("rows_data", [])
    rows = all_rows[offset: offset + limit]
    cols = [str(c) for c in target.get("columns", [])]
    if cols and rows:
        preview = " | ".join(cols) + "\n" + " | ".join(["---"] * len(cols))
        for row in rows:
            padded = list(row) + [""] * (len(cols) - len(row))
            preview += "\n" + " | ".join(str(v) for v in padded[:len(cols)])
    else:
        preview = "(No data rows in selected window)"

    out = (
        f"=== Sheet: {target['name']} ({target['rows']} rows total) ===\n"
        f"Window: offset={offset}, limit={limit}, returned={len(rows)}\n\n{preview}"
    )
    if len(out) <= max_result_chars:
        return out

    fname = _store_excel_artifact(
        store,
        sheet_name=f"{target['name']}_slice",
        headers=cols or ["value"],
        rows=rows if rows else [["(no rows)"]],
        filename=f"{os.path.splitext(ef.name)[0]}_{target['name']}_slice.xlsx",
    )
    note = (
        f"[EXCEL_GENERATED] Result too large ({len(out)} chars). "
        f"Generated downloadable slice workbook: {fname}.\n"
    ) if fname else f"Result too large ({len(out)} chars). "
    return (
        note
        + f"=== Sheet: {target['name']} ({target['rows']} rows total) ===\n"
        + f"Window: offset={offset}, limit={limit}, returned={len(rows)}\n"
        + f"Columns: {cols}\n"
        + "Use smaller limit or different offset for inline view."
    )

@tool("excel_search", "excel",
      "Search for a value across all sheets. Returns matching rows.",
      {"query": "string — text to search", "file": "string (optional)",
       "max_scan_rows": "int (optional, default 1000) — rows scanned per sheet",
       "max_preview_rows": "int (optional, default 30) — rows returned inline"})
def tool_excel_search(args: Dict, store: FileStore) -> str:
    ef = _get_excel(args, store)
    if not ef:
        return "[ERROR] No Excel file loaded."
    q = args.get("query", "").lower()
    if not q:
        return "[ERROR] 'query' required."
    max_scan_rows = _to_int(args.get("max_scan_rows", 1000), 1000, min_value=1, max_value=100000)
    max_preview_rows = _to_int(args.get("max_preview_rows", 30), 30, min_value=1, max_value=2000)
    results = []
    for s in ef.sheets:
        cols = s.get("columns", [])
        for i, row in enumerate(s.get("rows_data", [])[:max_scan_rows]):
            if any(q in str(cell).lower() for cell in row):
                results.append(f"  [{s['name']}] Row {i+1}: {dict(zip(cols, row))}")
    if not results:
        return f"No matches for '{q}' in any sheet."
    return f"Found {len(results)} matching row(s):\n" + "\n".join(results[:max_preview_rows])

@tool("excel_pdf_find_terms", "general",
      "Read distinct cell values from an Excel column, then search the uploaded PDF for each value and list page numbers. "
      "Use for: 'which page has each name from the spreadsheet', 'find Registerer column in the PDF', 'match Excel rows to PDF pages'. "
      "Returns real page hits per term (not placeholders). Prefer this over inventing Item1/Item2 or skipping excel_read_sheet.",
      {"excel_file": "string (optional) — workbook filename; default first Excel",
       "pdf_file": "string (optional) — PDF filename; default first PDF",
       "sheet": "string or int (optional) — sheet name or 1-based index; default 1",
       "column": "string (optional) — column header (e.g. Registerer). If omitted and the sheet has multiple columns, the first column is used.",
       "max_terms": "int (optional, default 400) — max distinct values to search",
       "min_term_length": "int (optional, default 2) — skip shorter strings"})
def tool_excel_pdf_find_terms(args: Dict, store: FileStore) -> str:
    """For each Excel cell in a column, run PDF text search and aggregate pages."""
    ex_args = {"file": (args.get("excel_file") or "").strip()}
    ef = _get_excel(ex_args, store)
    if not ef:
        return "[ERROR] No Excel file loaded. Upload a workbook first."
    pdf_args = {"file": (args.get("pdf_file") or "").strip()}
    idx = _get_pdf(pdf_args, store)
    if not idx:
        return "[ERROR] No PDF loaded. Upload a PDF first."

    sheet_ref = str(args.get("sheet", "1")).strip() or "1"
    target = _sheet_by_ref(ef, sheet_ref)
    if not target:
        avail = [f"{s.get('sheet_index')}: {s['name']}" for s in ef.sheets]
        return f"[ERROR] Sheet '{sheet_ref}' not found. Available: {avail}"

    max_terms = _to_int(args.get("max_terms", 400), 400, min_value=1, max_value=5000)
    min_len = _to_int(args.get("min_term_length", 2), 2, min_value=1, max_value=50)

    cols = [str(c) for c in target.get("columns", [])]
    rows_data = target.get("rows_data") or []
    if not cols or not rows_data:
        return f"[ERROR] Sheet '{target.get('name')}' has no data rows."

    col_arg = (args.get("column") or "").strip()
    col_idx: Optional[int] = None
    if col_arg:
        cnorm = col_arg.lower()
        for i, c in enumerate(cols):
            if str(c).strip().lower() == cnorm:
                col_idx = i
                break
        if col_idx is None:
            return f"[ERROR] Column '{col_arg}' not found. Columns in this sheet: {cols}"
    else:
        col_idx = 0
    used_col_name = cols[col_idx] if col_idx is not None else "?"

    terms_ordered: List[str] = []
    seen: set[str] = set()
    for row in rows_data:
        if col_idx is None or col_idx >= len(row):
            continue
        raw = row[col_idx]
        if raw is None or (isinstance(raw, float) and str(raw) == "nan"):
            continue
        val = str(raw).strip()
        if len(val) < min_len:
            continue
        if val.lower() in ("nan", "none", "#n/a", "-"):
            continue
        if val not in seen:
            seen.add(val)
            terms_ordered.append(val)
        if len(terms_ordered) >= max_terms:
            break

    if not terms_ordered:
        return (
            f"[ERROR] No non-empty values found in column {used_col_name!r}. "
            f"Check the column name or sheet (rows={len(rows_data)})."
        )

    pdf_name = getattr(idx, "filename", None) or (args.get("pdf_file") or "").strip() or "PDF"
    max_page_preview = 25
    lines_out: List[str] = [
        "## Excel → PDF term search",
        "",
        "| Field | Value |",
        "| --- | --- |",
        f"| **Spreadsheet** | `{ef.name}` |",
        f"| **PDF** | `{pdf_name}` |",
        f"| **Sheet** | {target.get('name')} ({target.get('rows', len(rows_data))} rows) |",
        f"| **Column** | {used_col_name} |",
        f"| **Distinct terms** | {len(terms_ordered)} (cap {max_terms}) |",
        "",
    ]
    if len(cols) > 1 and not col_arg:
        lines_out.extend(
            [
                "> **Note:** Multiple columns detected — used the first column. "
                f"To search another column, pass `column` with one of: {', '.join(repr(c) for c in cols[:12])}"
                + (" …" if len(cols) > 12 else "")
                + ".",
                "",
            ]
        )

    lines_out.extend(["### Results", ""])

    any_very_common = False
    for term in terms_ordered:
        q = term if len(term) <= 220 else term[:217] + "..."
        hits = idx.search_text(q)
        if not hits:
            lines_out.extend(
                [
                    f"#### `{term}`",
                    "",
                    "*No matches in extracted PDF text (check OCR / scanned pages).*",
                    "",
                ]
            )
            continue
        pages: List[int] = []
        seen_p: set[int] = set()
        total = 0
        for h in hits:
            p = int(h["page"])
            if p not in seen_p:
                seen_p.add(p)
                pages.append(p)
            total += int(h.get("count", 0))
        n_pages = len(pages)
        preview = pages[:max_page_preview]
        preview_str = ", ".join(str(p) for p in preview)
        extra_pages = n_pages - len(preview)
        if extra_pages > 0:
            preview_note = f" *(listing shows first {len(preview)} of **{n_pages}** pages with hits)*"
        else:
            preview_note = ""
        short_term = len(term.strip()) <= 4 or term.strip().upper() in ("CIN", "DIN", "PAN", "GST")
        if n_pages > 40 or total > 200:
            any_very_common = any_very_common or short_term

        lines_out.extend(
            [
                f"#### `{term}`",
                "",
                f"- **Pages with at least one hit:** {n_pages}",
                f"- **Substring matches in PDF (total):** {total}",
                f"- **Page numbers**{preview_note}: {preview_str}"
                + (f" …" if extra_pages > 0 else ""),
                "",
            ]
        )

    if any_very_common:
        lines_out.extend(
            [
                "---",
                "",
                "*Short codes (e.g. CIN, DIN) often match many times across a large PDF. "
                "For tighter results, search longer phrases or use column values that are unique names/IDs.*",
                "",
            ]
        )

    lines_out.append(
        f"[SOURCE:{ef.name}:excel_pdf_find_terms] [SOURCE:{pdf_name}:excel_pdf_find_terms]"
    )
    return "\n".join(lines_out)

@tool("excel_filter", "excel",
      "Filter rows where a column matches a condition.",
      {"sheet": "string or int — sheet name/index", "column": "string — column name",
       "value": "string — value to match (case-insensitive, substring)", "file": "string (optional)",
       "max_scan_rows": "int (optional, default 1000) — rows scanned",
       "max_preview_rows": "int (optional, default 30) — rows returned inline"})
def tool_excel_filter(args: Dict, store: FileStore) -> str:
    ef = _get_excel(args, store)
    if not ef:
        return "[ERROR] No Excel file loaded."
    sheet_ref = str(args.get("sheet", "1"))
    col_name = args.get("column", "")
    val = args.get("value", "").lower()
    max_scan_rows = _to_int(args.get("max_scan_rows", 1000), 1000, min_value=1, max_value=100000)
    max_preview_rows = _to_int(args.get("max_preview_rows", 30), 30, min_value=1, max_value=2000)
    target = _sheet_by_ref(ef, sheet_ref)
    if not target:
        return f"Sheet '{sheet_ref}' not found."
    cols = [str(c).lower() for c in target.get("columns", [])]
    col_idx = None
    for i, c in enumerate(cols):
        if col_name.lower() in c:
            col_idx = i
            break
    if col_idx is None:
        return f"Column '{col_name}' not found. Available: {target.get('columns', [])}"
    matches = []
    header = target.get("columns", [])
    for row in target.get("rows_data", [])[:max_scan_rows]:
        if col_idx < len(row) and val in str(row[col_idx]).lower():
            matches.append(dict(zip(header, row)))
    if not matches:
        return f"No rows where '{col_name}' contains '{val}'."
    lines = [f"Found {len(matches)} row(s) where '{col_name}' contains '{val}':"]
    for m in matches[:max_preview_rows]:
        lines.append(f"  {m}")
    return "\n".join(lines)

@tool("bhavcopy_query", "general",
      "High-performance bhavcopy analytics over full sheet with safeguards.",
      {
          "sheet": "string or int (optional, default 1)",
          "file": "string (optional) — Excel/CSV filename",
          "action": "string (optional) one of: overview, top_gainers, top_losers, most_active, symbol, top_intraday_range",
          "symbol": "string (required for action=symbol)",
          "metric": "string (optional) one of: eod_pct_change, eod_abs_change, intraday_pct_change, intraday_abs_change, range_pct, turnover_per_trade",
          "series": "string (optional, default EQ) — market series filter",
          "exclude_special_symbols": "bool (optional, default true) — remove symbols like *-RE, *-BE, numeric debt-like tickers",
          "top_n": "int (optional, default 20)",
          "min_volume": "number (optional)",
          "offset": "int (optional, default 0) — for paginating ranking outputs",
          "limit": "int (optional, default 50) — for paginating ranking outputs",
          "max_result_chars": "int (optional, default 12000) — large result fallback threshold"
      })
def tool_bhavcopy_query(args: Dict, store: FileStore) -> str:
    ef = _get_excel(args, store)
    cf = _get_csv(args, store)
    if not ef and not cf:
        return "[ERROR] No Excel/CSV file loaded."
    try:
        import pandas as pd
    except Exception as e:
        return f"[ERROR] pandas unavailable: {e}"

    source_name = ""
    target_name = "Sheet1"
    if ef:
        sheet_ref = str(args.get("sheet", "1"))
        target = _sheet_by_ref(ef, sheet_ref)
        if not target:
            avail = [f"{s.get('sheet_index')}: {s['name']}" for s in ef.sheets]
            return f"Sheet '{sheet_ref}' not found. Available: {avail}"
        cols = [str(c) for c in target.get("columns", [])]
        rows_data = target.get("rows_data", [])
        source_name = ef.name
        target_name = str(target.get("name", sheet_ref))
    else:
        cols = [str(c) for c in cf.columns]
        rows_data = cf.data_rows
        source_name = cf.name
        target_name = "CSV"

    if not cols or not rows_data:
        return f"[ERROR] Source '{source_name}' has no tabular rows."

    norm_rows = []
    for row in rows_data:
        r = list(row) + [""] * (len(cols) - len(row))
        norm_rows.append(r[:len(cols)])
    df = pd.DataFrame(norm_rows, columns=cols)
    df.columns = [str(c).strip() for c in df.columns]
    colmap = {c.lower(): c for c in df.columns}

    def _pick(*names: str) -> Optional[str]:
        for n in names:
            if n in colmap:
                return colmap[n]
        return None

    symbol_col = _pick("symbol", "security", "ticker", "scrip")
    prev_close_col = _pick("prev_cl_pr", "prev_close", "previous_close", "prevclose")
    close_col = _pick("close", "close_price", "closeprice")
    open_col = _pick("open", "open_price", "openprice")
    volume_col = _pick("tottrdqty", "net_trdqty", "nettrdqty", "volume", "qty", "traded_qty")
    trades_col = _pick("tottrades", "trades", "no_of_trades")

    for num_col in [prev_close_col, open_col, close_col, volume_col, trades_col]:
        if num_col:
            df[num_col] = (
                df[num_col]
                .astype(str)
                .str.replace(",", "", regex=False)
                .str.replace("%", "", regex=False)
                .str.strip()
            )
            df[num_col] = pd.to_numeric(df[num_col], errors="coerce")

    action = str(args.get("action", "overview")).strip().lower()
    metric = str(args.get("metric", "eod_pct_change")).strip().lower()
    series_filter = str(args.get("series", "EQ")).strip().upper()
    top_n = _to_int(args.get("top_n", 20), 20, min_value=1, max_value=5000)
    offset = _to_int(args.get("offset", 0), 0, min_value=0, max_value=200000)
    limit = _to_int(args.get("limit", 50), 50, min_value=1, max_value=5000)
    max_result_chars = _to_int(args.get("max_result_chars", 12000), 12000, min_value=500, max_value=100000)
    min_volume_raw = args.get("min_volume", None)
    min_volume = None
    if min_volume_raw not in (None, "", "null"):
        try:
            min_volume = float(min_volume_raw)
        except Exception:
            min_volume = None

    work = df.copy()

    if series_filter and "SERIES" in work.columns:
        work = work[work["SERIES"].astype(str).str.strip().str.upper() == series_filter]
    exclude_special_raw = args.get("exclude_special_symbols", True)
    exclude_special = str(exclude_special_raw).strip().lower() not in ("0", "false", "no", "off")
    if exclude_special and symbol_col and symbol_col in work.columns:
        sym_series = work[symbol_col].astype(str).str.strip().str.upper()
        work = work[
            ~sym_series.str.contains(r"(?:-RE|-BE|-BL|-BZ|-SM|-ST)$", regex=True, na=False)
            & ~sym_series.str.match(r"^\d+[A-Z0-9]*$", na=False)
        ]

    if min_volume is not None and volume_col:
        work = work[work[volume_col].fillna(0) >= min_volume]

    def _md_table(frame, selected_cols: List[str]) -> str:
        safe = [c for c in selected_cols if c in frame.columns]
        if not safe:
            safe = list(frame.columns[:8])
        tdf = frame[safe].copy().fillna("")
        try:
            return tdf.to_markdown(index=False)
        except Exception:
            header = " | ".join(safe)
            sep = " | ".join(["---"] * len(safe))
            lines = [header, sep]
            for _, row in tdf.iterrows():
                lines.append(" | ".join(str(row[c]) for c in safe))
            return "\n".join(lines)

    eod_abs_col = "__eod_abs_change__"
    eod_pct_col = "__eod_pct_change__"
    intraday_abs_col = "__intraday_abs_change__"
    intraday_pct_col = "__intraday_pct_change__"
    range_col = "__intraday_range__"
    range_pct_col = "__range_pct__"
    tpt_col = "__turnover_per_trade__"

    eod_base_col = prev_close_col or open_col
    if eod_base_col and close_col and eod_base_col in work.columns and close_col in work.columns:
        work[eod_abs_col] = work[close_col] - work[eod_base_col]
        base_eod = work[eod_base_col].replace(0, pd.NA)
        work[eod_pct_col] = (work[eod_abs_col] / base_eod) * 100.0
    else:
        work[eod_abs_col] = pd.NA
        work[eod_pct_col] = pd.NA

    if open_col and close_col and open_col in work.columns and close_col in work.columns:
        work[intraday_abs_col] = work[close_col] - work[open_col]
        base_intra = work[open_col].replace(0, pd.NA)
        work[intraday_pct_col] = (work[intraday_abs_col] / base_intra) * 100.0
    else:
        work[intraday_abs_col] = pd.NA
        work[intraday_pct_col] = pd.NA

    high_col = _pick("high", "high_price", "highprice")
    low_col = _pick("low", "low_price", "lowprice")
    if high_col and low_col and high_col in work.columns and low_col in work.columns:
        for num_col in [high_col, low_col]:
            work[num_col] = pd.to_numeric(work[num_col], errors="coerce")
        work[range_col] = work[high_col] - work[low_col]
        base_low = work[low_col].replace(0, pd.NA)
        work[range_pct_col] = (work[range_col] / base_low) * 100.0
    else:
        work[range_col] = pd.NA
        work[range_pct_col] = pd.NA

    value_col = _pick("net_trdval", "nettrdval", "turnover", "trdval")
    if value_col and trades_col:
        work[value_col] = pd.to_numeric(
            work[value_col].astype(str).str.replace(",", "", regex=False).str.strip(),
            errors="coerce",
        )
        base_trades = work[trades_col].replace(0, pd.NA)
        work[tpt_col] = work[value_col] / base_trades
    else:
        work[tpt_col] = pd.NA

    symbol_cols = [c for c in [symbol_col] if c]
    base_cols = symbol_cols + [c for c in [prev_close_col, open_col, close_col, high_col, low_col, volume_col, trades_col] if c] + [eod_abs_col, eod_pct_col, intraday_abs_col, intraday_pct_col, range_col, range_pct_col, tpt_col]

    def _ranking_table_cols(metric_key_col: str) -> List[str]:
        """Narrow columns for ranking tables — wide `base_cols` markdown is huge and slows the agent."""
        out: List[str] = []
        if symbol_col and symbol_col in work.columns:
            out.append(symbol_col)
        for c in [prev_close_col, open_col, close_col, high_col, low_col, volume_col, trades_col]:
            if c and c in work.columns and c not in out:
                out.append(c)
        if metric_key_col and metric_key_col in work.columns and metric_key_col not in out:
            out.append(metric_key_col)
        return out if out else base_cols

    metric_map = {
        "eod_pct_change": eod_pct_col,
        "eod_abs_change": eod_abs_col,
        "pct_change": eod_pct_col,
        "abs_change": eod_abs_col,
        "intraday_pct_change": intraday_pct_col,
        "intraday_abs_change": intraday_abs_col,
        "range_pct": range_pct_col,
        "turnover_per_trade": tpt_col,
    }
    sort_metric = metric_map.get(metric, eod_pct_col)

    if action == "symbol":
        sym = str(args.get("symbol", "")).strip().upper()
        if not sym or not symbol_col:
            return "[ERROR] action='symbol' requires 'symbol', and sheet must have a SYMBOL column."
        hit = work[work[symbol_col].astype(str).str.upper() == sym]
        if hit.empty:
            return f"No rows found for symbol '{sym}'."
        out = f"### Bhavcopy symbol lookup: {sym}\nSource: {source_name}\nRows: {len(hit)}\n\n" + _md_table(hit.head(limit), base_cols)
    elif action == "top_gainers":
        if sort_metric not in work.columns:
            return "[ERROR] Required columns missing for selected metric."
        eligible = work[work[sort_metric] > 0]
        eligible = work[work[sort_metric] > 0]


