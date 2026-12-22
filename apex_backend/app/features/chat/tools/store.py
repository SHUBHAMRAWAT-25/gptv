from __future__ import annotations

import io
import os
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from app.features.chat.tools._logging import _ut_mcp_logger

# ═══════════════════════════════════════════════════════════════════════════════
# FileStore — holds all parsed uploads in memory
# ═══════════════════════════════════════════════════════════════════════════════
@dataclass
class CodeFile:
    """A single code/text file."""
    name: str
    ext: str
    content: str
    language: str
    size: int

@dataclass
class ExcelFile:
    """Parsed Excel workbook."""
    name: str
    sheets: List[Dict[str, Any]]
    context: str
    raw_bytes: bytes = b""

@dataclass
class WordFile:
    """Parsed Word document."""
    name: str
    text: str
    paragraphs: List[str]
    tables: List[str]

@dataclass
class CsvFile:
    """Parsed CSV data."""
    name: str
    columns: List[str]
    rows: int
    context: str
    data_rows: List[List[str]]

@dataclass
class EmailFile:
    """Parsed email (.eml / .msg): headers + plain body text."""

    name: str
    subject: str
    from_addr: str
    to_addr: str
    date: str
    body_text: str
    raw_bytes: bytes

@dataclass
class HtmlDocument:
    """Parsed HTML document with extracted tables and text."""
    name: str
    text: str
    tables: List[Dict]
    metadata: Dict
    table_count: int
    raw_html: str

class FileStore:
    """Central store for all uploaded files. Passed to every tool call."""

    def __init__(self):
        self.pdf_indexes: Dict[str, Any] = {}     # name -> PDFIndex
        self.excel_files: Dict[str, ExcelFile] = {}
        self.word_files: Dict[str, WordFile] = {}
        self.csv_files: Dict[str, CsvFile] = {}
        self.code_files: Dict[str, CodeFile] = {}
        self.html_files: Dict[str, HtmlDocument] = {}
        self.email_files: Dict[str, EmailFile] = {}
        self.raw_bytes: Dict[str, bytes] = {}      # for re-reading
        # Filled for one chat request by routes_chat: file ids the client put in
        # ``context``/``files``. PDF tools can prefer this so we do not process
        # *every* key in ``pdf_indexes`` (stale/duplicate session uploads may
        # make that count > visible attachment chips).
        self.request_scoped_file_names: Optional[List[str]] = None
        # Filled for one chat request by routes_chat: {tool_id: ToolDef} from the user's MCP connectors.
        self.remote_mcp_tools: Dict[str, Any] = {}
        # Set for one chat request by routes_chat when the user switched MCP connectors off.
        self.mcp_disabled: bool = False
        # Results from the external PDF Summarizer service, keyed by uploaded file name:
        # {name: {"markdown", "title", "facts", "file_name", "job_id", "status", "created_at", ...}}.
        # Kept on the Apex side because the service deletes results 10 minutes after a job ends.
        # Used for follow-up questions and so the agent tool does not re-summarize the same file.
        self.pdf_summaries: Dict[str, Dict[str, Any]] = {}

    def file_count(self) -> int:
        return (len(self.pdf_indexes) +
                len(self.excel_files) +
                len(self.word_files) +
                len(self.csv_files) +
                len(self.code_files) +
                len(self.html_files) +
                len(self.email_files))

    def summary(self) -> str:
        parts = []
        if self.pdf_indexes:
            parts.append(f"{len(self.pdf_indexes)} PDF(s)")
        if self.excel_files:
            parts.append(f"{len(self.excel_files)} Excel(s)")
        if self.word_files:
            parts.append(f"{len(self.word_files)} Word(s)")
        if self.csv_files:
            parts.append(f"{len(self.csv_files)} CSV(s)")
        if self.code_files:
            parts.append(f"{len(self.code_files)} code file(s)")
        if self.html_files:
            parts.append(f"{len(self.html_files)} HTML doc(s)")
        if self.email_files:
            parts.append(f"{len(self.email_files)} email(s)")
        return ", ".join(parts) if parts else "No files loaded"

    def add_pdf(self, name: str, data: bytes):
        try:
            from app.shared.pdf.tools import PDFIndex
            idx = PDFIndex().build(data, name)
            self.pdf_indexes[name] = idx
            self.raw_bytes[name] = data
        except Exception as e:
            raise RuntimeError(f"PDF parse failed: {e}")

    def add_excel(self, name: str, data: bytes):
        from app.shared.parsers.file_parsers import parse_excel
        result = parse_excel(data, name)
        sheets = result.get("sheets", [])
        context = result.get("context", "")
        self.excel_files[name] = ExcelFile(
            name=name, sheets=sheets, context=context, raw_bytes=data
        )

    def add_word(self, name: str, data: bytes):
        from app.shared.parsers.file_parsers import parse_word
        result = parse_word(data, name)
        text = result.get("text", "")
        if not text and result.get("error") and "error" in result:
            raise RuntimeError(f"Word parsing failed entirely: {result['error']}")
        paragraphs = [p for p in text.split("\n\n") if p.strip()]
        tables = []
        try:
            from docx import Document
            doc = Document(io.BytesIO(data))
            for tbl in doc.tables:
                rows = []
                for row in tbl.rows:
                    rows.append([c.text.strip() for c in row.cells])
                if rows:
                    tables.append(_rows_to_md(rows))
        except Exception:
            pass
        self.word_files[name] = WordFile(
            name=name, text=text, paragraphs=paragraphs, tables=tables
        )

    def add_pptx(self, name: str, data: bytes):
        """Extract slide text from PowerPoint; enables Word-category tools."""
        try:
            from pptx import Presentation
        except ImportError as e:
            raise RuntimeError(f"python-pptx not installed: {e}") from e
        prs = Presentation(io.BytesIO(data))
        lines: List[str] = []
        for slide in prs.slides:
            for shape in slide.shapes:
                if hasattr(shape, "text"):
                    t = (shape.text or "").strip()
                    if t:
                        lines.append(t)
        text = "\n\n".join(lines)
        paragraphs = [p for p in text.split("\n\n") if p.strip()]
        self.word_files[name] = WordFile(
            name=name, text=text or "(No extractable text in slides)", paragraphs=paragraphs, tables=[]
        )
        self.raw_bytes[name] = data

    def add_csv(self, name: str, data: bytes):
        from app.shared.parsers.file_parsers import parse_csv
        result = parse_csv(data, name)
        columns = result.get("columns", [])
        rows = result.get("rows", 0)
        context = result.get("context", "")
        # Also get raw rows
        data_rows = []
        try:
            import pandas as pd
            text = data.decode("utf-8", errors="replace")
            df = pd.read_csv(io.StringIO(text), nrows=200, sep=None, engine="python")
            data_rows = df.astype(str).fillna("").values.tolist()
            columns = list(df.columns)
        except Exception:
            pass
        self.csv_files[name] = CsvFile(
            name=name, columns=columns, rows=rows,
            context=context, data_rows=data_rows
        )

    def add_code(self, name: str, data: bytes):
        ext = os.path.splitext(name)[1].lower()
        lang_map = {
            ".py": "python", ".java": "java", ".ts": "typescript",
            ".js": "javascript", ".html": "html", ".css": "css",
            ".xml": "xml", ".json": "json", ".sql": "sql",
            ".yml": "yaml", ".yaml": "yaml", ".md": "markdown",
            ".txt": "text", ".sh": "bash", ".bat": "batch",
            ".go": "go", ".rs": "rust", ".rb": "ruby", ".php": "php",
            ".c": "c", ".cpp": "cpp", ".h": "c", ".cs": "csharp",
            ".jsx": "javascript", ".tsx": "typescript", ".scss": "scss",
            ".properties": "properties", ".cfg": "ini", ".ini": "ini",
            ".jsp": "html", ".jspf": "html",
        }
        language = lang_map.get(ext, "text")
        try:
            content = data.decode("utf-8", errors="replace")
        except Exception:
            content = str(data[:5000])
        self.code_files[name] = CodeFile(
            name=name, ext=ext, content=content,
            language=language, size=len(data)
        )

    def add_html_document(self, name: str, data: bytes):
        """Parse HTML as a structured document, extracting tables and text."""
        from bs4 import BeautifulSoup
        html = data.decode("utf-8", errors="replace")
        soup = BeautifulSoup(html, "html.parser")

        # Extract all tables
        tables = []
        for tbl in soup.find_all("table"):
            rows_raw = []
            for tr in tbl.find_all("tr"):
                cells = [c.get_text(separator=" ", strip=True)
                         for c in tr.find_all(["td", "th"])]
                if any(cells):
                    rows_raw.append(cells)
            if not rows_raw:
                continue

            # Detect header vs data
            first_row_is_header = bool(tbl.find("th"))
            headers = rows_raw[0] if first_row_is_header else [f"Col{i+1}" for i in range(len(rows_raw[0]))]
            data_rows = rows_raw[1:] if first_row_is_header else rows_raw

            # Derive a caption from surrounding context
            caption = ""
            cap_tag = tbl.find("caption")
            if cap_tag:
                caption = cap_tag.get_text(strip=True)
            else:
                prev = tbl.find_previous(["h1", "h2", "h3", "h4", "h5", "b", "strong", "p"])
                if prev:
                    txt = prev.get_text(strip=True)[:120]
                    if txt:
                        caption = txt

            tables.append({
                "headers": headers,
                "rows": data_rows,
                "caption": caption,
                "row_count": len(data_rows),
            })

        # Extract visible text
        for tag in soup(["script", "style", "meta", "link"]):
            tag.decompose()
        text = soup.get_text(separator="\n", strip=True)

        # Extract key-value metadata from 2-column tables
        metadata: Dict[str, str] = {}
        for tbl_data in tables:
            if len(tbl_data["headers"]) == 2 and tbl_data["row_count"] <= 30:
                for row in tbl_data["rows"]:
                    if len(row) == 2 and row[0] and row[1]:
                        key = row[0].strip().rstrip(":")
                        if 3 <= len(key) <= 80:
                            metadata[key] = row[1].strip()

        self.html_files[name] = HtmlDocument(
            name=name, text=text, tables=tables,
            metadata=metadata, table_count=len(tables),
            raw_html=html,
        )

    def add_eml(self, name: str, data: bytes):
        from app.shared.parsers.file_parsers import parse_eml

        result = parse_eml(data, name)
        if result.get("error"):
            raise RuntimeError(result["error"])
        self.email_files[name] = EmailFile(
            name=name,
            subject=result.get("subject", ""),
            from_addr=result.get("from", ""),
            to_addr=result.get("to", ""),
            date=result.get("date", ""),
            body_text=result.get("body", ""),
            raw_bytes=data,
        )
        self.raw_bytes[name] = data

    def add_msg(self, name: str, data: bytes):
        from app.shared.parsers.file_parsers import parse_msg

        result = parse_msg(data, name)
        if result.get("error"):
            raise RuntimeError(result["error"])
        self.email_files[name] = EmailFile(
            name=name,
            subject=result.get("subject", ""),
            from_addr=result.get("from", ""),
            to_addr=result.get("to", ""),
            date=result.get("date", ""),
            body_text=result.get("body", ""),
            raw_bytes=data,
        )
        self.raw_bytes[name] = data

    def add_file(self, name: str, data: bytes):
        """Auto-detect type and add to appropriate store."""
        ext = os.path.splitext(name)[1].lower()
        # Keep raw bytes for every upload so specialized flows (e.g. image summary)
        # can consume original binary data even for unsupported file categories.
        self.raw_bytes[name] = data
        # A re-upload under the same name replaces the file, so its old summary is stale.
        self.pdf_summaries.pop(name, None)
        if ext == ".pdf":
            self.add_pdf(name, data)
        elif ext in (".xlsx", ".xls", ".xlsm"):
            self.add_excel(name, data)
        elif ext == ".docx":
            self.add_word(name, data)
        elif ext == ".pptx":
            try:
                self.add_pptx(name, data)
            except Exception:
                # Corrupt or unsupported PPTX — still store as text for search
                self.add_code(name, data)
        elif ext == ".csv":
            self.add_csv(name, data)
        elif ext == ".eml":
            self.add_eml(name, data)
        elif ext == ".msg":
            self.add_msg(name, data)
        elif ext in (".html", ".htm"):
            content = data.decode("utf-8", errors="replace")
            table_count = content.lower().count("<table")
            if table_count >= 2:
                self.add_html_document(name, data)
            else:
                self.add_code(name, data)
        else:
            self.add_code(name, data)

def _rows_to_md(rows: List[List[str]]) -> str:
    if not rows:
        return ""
    header = rows[0]
    lines = [" | ".join(header)]
    lines.append(" | ".join(["---"] * len(header)))
    for row in rows[1:]:
        lines.append(" | ".join(row))
    return "\n".join(lines)



#MCP HELPER

def _extract_mcp_text(result) -> str:
    _ut_mcp_logger.debug("MCP_TOOLS_EXTRACT_START: result_type=%s", type(result).__name__)
    part = []
    
    for content in result.content:
        if hasattr(content, "text"):
            part.append(content.text)
    
    _ut_mcp_logger.debug("MCP_TOOLS_EXTRACT_DONE: joined %d items, total_len=%d", len(part), sum(len(p) for p in part))
    return "\n".join(part)

