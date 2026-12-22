"""
File Parsers — Reusable tools to extract data from PDF, Excel, CSV.

Used by upload_chat_indexer and the dashboard for structured extraction.
"""

import io
import os
from typing import Dict, List, Any, Optional, Tuple

# Limits
MAX_TOTAL_CHARS = 80000
MAX_SHEET_ROWS = 100
MAX_TABLE_ROWS = 50


# =============================================================================
# Excel
# =============================================================================

def parse_excel(
    data: bytes,
    name: str = "data.xlsx",
    include_tables: bool = True,
    detect_when_then: bool = True,
) -> Dict[str, Any]:
    """
    Parse Excel (.xlsx, .xls, .xlsm). Extract sheets, tables, When/Then columns.
    """
    try:
        import pandas as pd
    except ImportError:
        return {"error": "pandas required: pip install pandas openpyxl", "sheets": []}

    try:
        # xlsm uses openpyxl engine
        engine = "openpyxl" if name.lower().endswith((".xlsx", ".xlsm")) else None
        df_all = pd.read_excel(io.BytesIO(data), sheet_name=None, engine=engine)
    except Exception as e:
        return {"error": str(e), "sheets": []}

    sheets_out = []
    all_context_parts = []

    for sheet_name, df in df_all.items():
        if df.empty:
            continue
        df = df.astype(str).fillna("")
        cols = [str(c).lower().strip() for c in df.columns]
        rows = df.values.tolist()

        # Detect header row (first non-empty row or row 0)
        header_row = 0
        for i in range(min(5, len(rows))):
            if any(str(v).strip() for v in rows[i]):
                header_row = i
                break

        # When/Then detection
        when_cols = [i for i, c in enumerate(cols) if any(k in c for k in ("when", "given", "precondition", "step"))]
        then_cols = [i for i, c in enumerate(cols) if any(k in c for k in ("then", "expected", "result", "outcome"))]
        scenario_cols = [i for i, c in enumerate(cols) if any(k in c for k in ("scenario", "test", "case", "story"))]

        sheet_info = {
            "name": sheet_name,
            "sheet_index": len(sheets_out) + 1,  # 1-based: Sheet 1, Sheet 2, ...
            "rows": len(rows),
            "columns": list(df.columns),
            "rows_data": rows[:MAX_SHEET_ROWS],  # Full row data for retrieval
            "when_then": bool(when_cols or then_cols),
            "scenarios": [],
        }

        if detect_when_then and (when_cols or then_cols or scenario_cols):
            for i, row in enumerate(rows[:MAX_TABLE_ROWS]):
                scenario_vals = [str(row[j])[:100] for j in scenario_cols if j < len(row)] if scenario_cols else []
                when_vals = [str(row[j])[:80] for j in when_cols if j < len(row)] if when_cols else []
                then_vals = [str(row[j])[:80] for j in then_cols if j < len(row)] if then_cols else []
                if scenario_vals or when_vals or then_vals:
                    sheet_info["scenarios"].append({
                        "row": i + 1,
                        "scenario": scenario_vals[0] if scenario_vals else "",
                        "when": when_vals[0] if when_vals else "",
                        "then": then_vals[0] if then_vals else "",
                    })

        # Table as markdown
        if include_tables:
            preview = df.head(MAX_TABLE_ROWS)
            try:
                md = preview.to_markdown(index=False, maxcolwidths=40)
            except Exception:
                md = preview.to_string(max_colwidth=40)
            if len(md) > 6000:
                md = md[:6000] + "\n... [truncated]"
            sheet_info["table_preview"] = md

        # Sheet N (1-based) so user can say "tell me this in sheet 3"
        sheet_num = len(sheets_out) + 1
        sheet_context = f"## Sheet {sheet_num}: {sheet_name}\n"
        sheet_context += f"(Also referred to as: Sheet {sheet_num})\n"
        sheet_context += f"Columns: {list(df.columns)}\n"
        sheet_context += f"Rows: {len(rows)}\n"
        if sheet_info["when_then"]:
            sheet_context += "When/Then-style columns detected.\n"
        if sheet_info.get("table_preview"):
            sheet_context += "\n" + sheet_info["table_preview"] + "\n"

        sheets_out.append(sheet_info)
        all_context_parts.append(sheet_context)

    context = "\n".join(all_context_parts)
    if len(context) > MAX_TOTAL_CHARS:
        context = context[:MAX_TOTAL_CHARS] + "\n\n... [TRUNCATED]"

    return {
        "sheets": sheets_out,
        "context": context,
        "summary": f"{len(sheets_out)} sheet(s), " + "; ".join(f"{s['name']}: {s['rows']} rows" for s in sheets_out),
    }


# =============================================================================
# PDF
# =============================================================================

def parse_pdf(
    data: bytes,
    name: str = "document.pdf",
    extract_tables: bool = True,
    extract_text: bool = True,
) -> Dict[str, Any]:
    """
    Extract text and tables from PDF. Uses pdfplumber for tables, PyMuPDF for text.
    """
    result = {"pages": 0, "text": "", "tables": [], "context": "", "summary": ""}

    # Try pdfplumber for tables (and text)
    if extract_tables:
        try:
            import pdfplumber
            with pdfplumber.open(io.BytesIO(data)) as pdf:
                result["pages"] = len(pdf.pages)
                text_parts = []
                all_tables = []
                total_chars = 0
                for i, page in enumerate(pdf.pages):
                    if extract_text:
                        pt = page.extract_text() or ""
                        text_parts.append(f"--- Page {i+1} ---\n{pt}")
                        total_chars += len(pt)
                    if extract_tables:
                        tables = page.extract_tables()
                        for t in tables:
                            if t and len(t) > 0:
                                all_tables.append({"page": i + 1, "rows": t})
                    if total_chars > MAX_TOTAL_CHARS:
                        break
                result["text"] = "\n\n".join(text_parts)
                result["tables"] = all_tables
                # Build context with tables as markdown
                ctx_parts = [result["text"][:MAX_TOTAL_CHARS]]
                for t in all_tables[:20]:  # Limit tables
                    rows = t["rows"]
                    if len(rows) > MAX_TABLE_ROWS:
                        rows = rows[:MAX_TABLE_ROWS]
                    header = rows[0] if rows else []
                    body = rows[1:] if len(rows) > 1 else []
                    tbl = " | ".join(str(h) for h in header) + "\n"
                    tbl += " | ".join(["---"] * len(header)) + "\n"
                    for r in body:
                        tbl += " | ".join(str(c) for c in r) + "\n"
                    ctx_parts.append(f"\n[Table on page {t['page']}]\n{tbl}")
                result["context"] = "\n".join(ctx_parts)[:MAX_TOTAL_CHARS * 2]
                result["summary"] = f"PDF: {result['pages']} page(s), {len(all_tables)} table(s), ~{len(result['context'])} chars"
                return result
        except ImportError:
            pass
        except Exception as e:
            result["pdfplumber_error"] = str(e)

    # Fallback: PyMuPDF for text only
    try:
        import fitz
        doc = fitz.open(stream=data, filetype="pdf")
        text_parts = []
        total_chars = 0
        for page in doc:
            pt = page.get_text("text")
            if total_chars + len(pt) > MAX_TOTAL_CHARS:
                text_parts.append(pt[:MAX_TOTAL_CHARS - total_chars] + "\n... [TRUNCATED]")
                break
            text_parts.append(f"--- Page {page.number + 1} ---\n{pt}")
            total_chars += len(pt)
        doc.close()
        result["pages"] = len(text_parts)
        result["text"] = "\n\n".join(text_parts)
        result["context"] = result["text"][:MAX_TOTAL_CHARS]
        result["summary"] = f"PDF: {result['pages']} page(s), ~{len(result['context'])} chars"
        return result
    except ImportError:
        return {"error": "PyMuPDF or pdfplumber required: pip install pymupdf pdfplumber", **result}
    except Exception as e:
        return {"error": str(e), **result}


# =============================================================================
# CSV
# =============================================================================

def parse_csv(
    data: bytes,
    name: str = "data.csv",
    encoding: str = "utf-8",
    include_preview: bool = True,
) -> Dict[str, Any]:
    """
    Parse CSV. Auto-detect delimiter, encoding.
    """
    try:
        import pandas as pd
    except ImportError:
        return {"error": "pandas required", "context": ""}

    try:
        text = data.decode(encoding, errors="replace")
    except Exception:
        for enc in ("utf-8", "latin-1", "cp1252"):
            try:
                text = data.decode(enc, errors="replace")
                encoding = enc
                break
            except Exception:
                continue
        else:
            return {"error": "Could not decode CSV", "context": ""}

    try:
        # Auto-detect delimiter (comma, tab, semicolon)
        df = pd.read_csv(io.StringIO(text), nrows=MAX_SHEET_ROWS, sep=None, engine="python")
    except Exception as e:
        return {"error": str(e), "context": ""}

    df = df.astype(str).fillna("")
    cols = list(df.columns)
    rows = len(df)

    try:
        md = df.head(MAX_TABLE_ROWS).to_markdown(index=False, maxcolwidths=40)
    except Exception:
        md = df.head(MAX_TABLE_ROWS).to_string(max_colwidth=40)
    context = f"## CSV: {name}\n"
    context += f"Columns: {cols}\n"
    context += f"Rows: {rows}\n\n"
    context += md

    return {
        "columns": cols,
        "rows": rows,
        "encoding": encoding,
        "context": context[:MAX_TOTAL_CHARS],
        "summary": f"CSV: {rows} rows, {len(cols)} columns",
    }


# =============================================================================
# Excel generation
# =============================================================================

def generate_excel(
    sheets_data: List[Dict[str, Any]],
    filename: str = "output.xlsx",
) -> Tuple[bytes, str]:
    """
    Generate an Excel file from structured data.
    sheets_data: list of {"name": str, "headers": List[str], "rows": List[List[Any]]}
    Returns (bytes, filename).
    """
    try:
        import openpyxl
    except ImportError:
        raise ImportError("openpyxl required: pip install openpyxl")

    wb = openpyxl.Workbook()
    for i, sh in enumerate(sheets_data):
        name = str(sh.get("name", f"Sheet{i+1}"))[:31]  # Excel sheet name max 31 chars
        headers = sh.get("headers", [])
        rows = sh.get("rows", [])
        if i == 0:
            ws = wb.active
            ws.title = name
        else:
            ws = wb.create_sheet(title=name)
        for col_idx, h in enumerate(headers, 1):
            ws.cell(row=1, column=col_idx, value=str(h))
        for row_idx, row in enumerate(rows, 2):
            for col_idx, val in enumerate(row, 1):
                if col_idx <= len(headers) or col_idx <= 10:
                    ws.cell(row=row_idx, column=col_idx, value=val if val is None else str(val))
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf.read(), filename


def parse_excel_generate_block(text: str) -> Optional[List[Dict[str, Any]]]:
    """
    Parse [EXCEL_GENERATE]...[/EXCEL_GENERATE] block from LLM response.
    Lenient: accepts "Sheet:", "Headers:", "Row:" with optional spaces and varying case.
    Format:
      [EXCEL_GENERATE]
      Sheet: Sheet1
      Headers: Col1, Col2, Col3
      Row: val1, val2, val3
      [/EXCEL_GENERATE]
    Returns list of {name, headers, rows} or None if not found.
    """
    start = text.find("[EXCEL_GENERATE]")
    end = text.find("[/EXCEL_GENERATE]")
    if start < 0 or end < 0 or end <= start:
        return None
    block = text[start + len("[EXCEL_GENERATE]"):end].strip()
    sheets = []
    current = None
    for line in block.split("\n"):
        line = line.strip()
        if not line:
            continue
        low = line.lower()
        # Lenient: "sheet:" or "sheet :" or "Sheet:"
        if low.startswith("sheet") and ":" in line:
            if current and (current.get("headers") or current.get("rows")):
                if not current.get("headers") and current.get("rows"):
                    current["headers"] = [f"Column{i+1}" for i in range(len(current["rows"][0]))]
                sheets.append(current)
            name = line.split(":", 1)[1].strip()
            current = {"name": name[:31] if name else "Sheet1", "headers": [], "rows": []}
        elif low.startswith("headers") and ":" in line:
            if current is None:
                current = {"name": "Sheet1", "headers": [], "rows": []}
            raw = line.split(":", 1)[1].strip()
            current["headers"] = [c.strip() for c in raw.split(",") if c.strip()]
        elif low.startswith("row") and ":" in line:
            if current is None:
                current = {"name": "Sheet1", "headers": [], "rows": []}
            raw = line.split(":", 1)[1].strip()
            current["rows"].append([c.strip() for c in raw.split(",")])
    if current and (current.get("headers") or current.get("rows")):
        if not current.get("headers") and current.get("rows"):
            current["headers"] = [f"Column{i+1}" for i in range(len(current["rows"][0]))]
        sheets.append(current)
    return sheets if sheets else None


def generate_excel_from_raw_block(text: str, filename: str = "generated.xlsx") -> Tuple[Optional[bytes], str]:
    """
    When [EXCEL_GENERATE] block exists but parsing failed, create a one-sheet Excel
    with the raw block content so the user can still download something.
    Returns (bytes, filename) or (None, filename) if block not found.
    """
    start = text.find("[EXCEL_GENERATE]")
    end = text.find("[/EXCEL_GENERATE]")
    if start < 0 or end < 0:
        return (None, filename)
    block = text[start + len("[EXCEL_GENERATE]"):end].strip()
    rows = [[line] for line in block.split("\n") if line.strip()]
    sheets_data = [{"name": "Data", "headers": ["Content"], "rows": rows if rows else [["(No rows parsed)"]]}]
    return generate_excel(sheets_data, filename)


# =============================================================================
# Word (.docx)
# =============================================================================

def parse_word(data: bytes, name: str = "document.docx") -> Dict[str, Any]:
    """
    Parse Word (.docx). Extract full text from paragraphs and tables.
    No truncation — returns complete document for analysis.
    """
    try:
        from docx import Document
        doc = Document(io.BytesIO(data))
        parts = []
        for para in doc.paragraphs:
            if para.text.strip():
                parts.append(para.text)
        for table in doc.tables:
            for row in table.rows:
                cells = [str(c.text).strip() for c in row.cells]
                if any(cells):
                    parts.append(" | ".join(cells))
        text = "\n\n".join(parts)
        return {
            "text": text,
            "context": text,
            "summary": f"Word: {len(text)} chars, ~{len(text.split())} words",
            "paragraph_count": len([p for p in doc.paragraphs if p.text.strip()]),
            "table_count": len(doc.tables),
        }
    except Exception as e:
        # Fallback: Many auto-generated DOCX files (like MS Teams Transcripts) use newer
        # XML features that crash older python-docx versions. We fall back to raw XML parsing.
        try:
            import zipfile
            import re
            
            with zipfile.ZipFile(io.BytesIO(data)) as zf:
                xml_content = zf.read("word/document.xml").decode("utf-8")
                
                # Extract text preserving paragraph boundaries (<w:p>)
                paras = re.findall(r'<w:p[^>]*>.*?</w:p>', xml_content)
                para_texts = []
                for p in paras:
                    # Extract all text fragments (<w:t>) inside this paragraph
                    t = "".join(re.findall(r'<w:t[^>]*>(.*?)</w:t>', p))
                    if t.strip():
                        para_texts.append(t.strip())
                
                # If no paragraphs found (unusual but possible), fallback to global <w:t> extraction
                if not para_texts:
                    fragments = re.findall(r'<w:t[^>]*>(.*?)</w:t>', xml_content)
                    raw_str = " ".join(f for f in fragments if f.strip())
                    if raw_str:
                        para_texts.append(raw_str)
                
                text = "\n\n".join(para_texts)
                return {
                    "text": text,
                    "context": text,
                    "summary": f"Word (raw XML fallback): {len(text)} chars, ~{len(text.split())} words",
                    "paragraph_count": len(para_texts),
                    "table_count": 0,
                    "error": str(e), # Keep a record of the original error
                }
        except Exception as e2:
            return {"error": f"python-docx failed: {e}. Raw XML fallback also failed: {e2}", "text": "", "context": ""}


# =============================================================================
# Email: .eml (RFC 822) and .msg (Outlook) — used by FileStore
# =============================================================================

MAX_EMAIL_BODY_CHARS = 500_000


def _decode_mime_header(value: Any) -> str:
    if value is None:
        return ""
    try:
        from email.header import decode_header

        parts = decode_header(str(value))
        out: List[str] = []
        for chunk, charset in parts:
            if isinstance(chunk, bytes):
                out.append(chunk.decode(charset or "utf-8", errors="replace"))
            else:
                out.append(str(chunk))
        return "".join(out).strip()
    except Exception:
        return str(value).strip()


_UTF8_BOM_BYTES = b"\xef\xbb\xbf"


def normalize_eml_bytes(data: bytes) -> bytes:
    """Normalize raw .eml bytes to UTF-8 for validation and parsing.

    Handles UTF-8 BOM, leading blank lines, and UTF-16 LE/BE messages (some clients export
    these). Without this, ``startswith(b'From:')`` and :func:`email.message_from_bytes`
    fail on otherwise valid mail.
    """
    if not data:
        return data
    d = data
    if d.startswith(_UTF8_BOM_BYTES):
        d = d[len(_UTF8_BOM_BYTES) :]
    while d and d[0:1] in (b" ", b"\t", b"\r", b"\n"):
        d = d[1:]
    if len(d) >= 2 and d.startswith(b"\xff\xfe"):
        try:
            d = d[2:].decode("utf-16-le").encode("utf-8")
        except UnicodeError:
            return data
    elif len(d) >= 2 and d.startswith(b"\xfe\xff"):
        try:
            d = d[2:].decode("utf-16-be").encode("utf-8")
        except UnicodeError:
            return data
    if d.startswith(_UTF8_BOM_BYTES):
        d = d[len(_UTF8_BOM_BYTES) :]
    while d and d[0:1] in (b" ", b"\t", b"\r", b"\n"):
        d = d[1:]
    return d


def eml_bytes_parse_as_mail(data: bytes) -> bool:
    """Return True if content looks like a real RFC 822/MIME message (flexible first line)."""
    import email
    from email import policy

    raw = normalize_eml_bytes(data)
    if not raw.strip():
        return False
    lead = raw.lstrip()[:96].lower()
    if lead.startswith((b"<!doctype html", b"<html", b"<?xml")):
        return False
    try:
        msg = email.message_from_bytes(raw, policy=policy.default)
    except Exception:
        return False
    keys_lower = {k.lower() for k in msg.keys()}
    if not keys_lower:
        return False
    signal = {
        "from",
        "subject",
        "date",
        "to",
        "cc",
        "bcc",
        "message-id",
        "mime-version",
        "content-type",
        "delivered-to",
        "return-path",
        "received",
        "authentication-results",
        "dkim-signature",
        "received-spf",
    }
    if keys_lower & signal:
        return True
    if msg.is_multipart():
        return True
    return len(keys_lower) >= 2


def parse_eml(data: bytes, name: str = "message.eml") -> Dict[str, Any]:
    """Parse Internet email (.eml) into subject, addresses, date, plain body."""
    import email
    from email import policy

    data = normalize_eml_bytes(data)

    try:
        msg = email.message_from_bytes(data, policy=policy.default)
    except Exception as e:
        return {"error": f"Invalid .eml: {e}", "subject": "", "body": ""}

    subject = _decode_mime_header(msg.get("Subject", ""))
    from_a = _decode_mime_header(msg.get("From", ""))
    to_a = _decode_mime_header(msg.get("To", ""))
    date_s = _decode_mime_header(msg.get("Date", ""))

    plain_parts: List[str] = []
    html_parts: List[str] = []

    if msg.is_multipart():
        for part in msg.walk():
            ctype = part.get_content_type()
            disp = str(part.get("Content-Disposition") or "").lower()
            if ctype not in ("text/plain", "text/html"):
                continue
            if "attachment" in disp and "inline" not in disp:
                continue
            try:
                payload = part.get_payload(decode=True)
                if not payload:
                    continue
                charset = part.get_content_charset() or "utf-8"
                text = payload.decode(charset, errors="replace")
                if ctype == "text/plain":
                    plain_parts.append(text)
                else:
                    html_parts.append(text)
            except Exception:
                continue
    else:
        ctype = msg.get_content_type()
        try:
            payload = msg.get_payload(decode=True)
            if isinstance(payload, bytes):
                charset = msg.get_content_charset() or "utf-8"
                text = payload.decode(charset, errors="replace")
            else:
                text = str(payload or "")
            if ctype == "text/plain":
                plain_parts.append(text)
            elif ctype == "text/html":
                html_parts.append(text)
        except Exception:
            pass

    body = "\n\n".join(plain_parts).strip()
    if not body and html_parts:
        try:
            from bs4 import BeautifulSoup

            body = BeautifulSoup("\n".join(html_parts), "html.parser").get_text(
                separator="\n", strip=True
            )
        except Exception:
            body = html_parts[0][:MAX_EMAIL_BODY_CHARS] if html_parts else ""

    body = body[:MAX_EMAIL_BODY_CHARS]

    return {
        "subject": subject,
        "from": from_a,
        "to": to_a,
        "date": date_s,
        "body": body,
        "summary": f"Email: {subject[:80]} — {len(body):,} chars body",
    }


def parse_msg(data: bytes, name: str = "message.msg") -> Dict[str, Any]:
    """Parse Outlook .msg using extract-msg (binary compound file)."""
    try:
        import extract_msg
    except ImportError:
        return {
            "error": "Install extract-msg to read .msg files: pip install extract-msg",
            "subject": "",
            "body": "",
        }

    import tempfile

    fd, path = tempfile.mkstemp(suffix=".msg")
    try:
        os.write(fd, data)
        os.close(fd)
        m = extract_msg.Message(path)
        try:
            body = (m.body or "").strip()
            html_raw = m.htmlBody
            if not body and html_raw:
                try:
                    from bs4 import BeautifulSoup

                    html_str = (
                        html_raw.decode("utf-8", errors="replace")
                        if isinstance(html_raw, bytes)
                        else str(html_raw)
                    )
                    body = BeautifulSoup(html_str, "html.parser").get_text(
                        separator="\n", strip=True
                    )
                except Exception:
                    body = (
                        html_raw.decode("utf-8", errors="replace")[:MAX_EMAIL_BODY_CHARS]
                        if isinstance(html_raw, bytes)
                        else str(html_raw)[:MAX_EMAIL_BODY_CHARS]
                    )
            subject = str(m.subject or "")
            sender = str(m.sender or "")
            to = str(m.to or "")
            date_s = ""
            if getattr(m, "date", None):
                date_s = str(m.date)
            body = body[:MAX_EMAIL_BODY_CHARS]
            return {
                "subject": subject,
                "from": sender,
                "to": to,
                "date": date_s,
                "body": body,
                "summary": f"Email: {subject[:80]} — {len(body):,} chars body",
            }
        finally:
            m.close()
    except Exception as e:
        return {"error": f".msg parse failed: {e}", "subject": "", "body": ""}
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass


# =============================================================================
# Unified parse function
# =============================================================================

def parse_file(data: bytes, name: str) -> Dict[str, Any]:
    """
    Parse any supported file. Returns {type, context, summary, ...}.
    """
    ext = os.path.splitext(name)[1].lower()
    if ext in (".xlsx", ".xls", ".xlsm"):
        r = parse_excel(data, name)
        return {"type": "excel", **r}
    if ext == ".pdf":
        r = parse_pdf(data, name)
        return {"type": "pdf", **r}
    if ext == ".csv":
        r = parse_csv(data, name)
        return {"type": "csv", **r}
    if ext == ".docx":
        r = parse_word(data, name)
        return {"type": "word", **r}
    if ext == ".pptx":
        try:
            from pptx import Presentation
            prs = Presentation(io.BytesIO(data))
            slides_text = []
            for i, slide in enumerate(prs.slides, 1):
                slide_text = []
                for shape in slide.shapes:
                    if hasattr(shape, "text"):
                        slide_text.append(shape.text)
                if slide_text:
                    slides_text.append(f"Slide {i}:\n" + "\n".join(slide_text))
            text = "\n\n".join(slides_text)
            return {
                "type": "pptx",
                "text": text,
                "context": text,
                "summary": f"PowerPoint: {len(prs.slides)} slides, ~{len(text)} chars",
                "slide_count": len(prs.slides),
            }
        except Exception as e:
            return {"type": "pptx", "error": str(e), "text": "", "context": ""}
    if ext == ".eml":
        r = parse_eml(data, name)
        return {"type": "email", **r}
    if ext == ".msg":
        r = parse_msg(data, name)
        return {"type": "email", **r}
    return {"type": "unknown", "error": f"Unsupported: {ext}", "context": ""}
