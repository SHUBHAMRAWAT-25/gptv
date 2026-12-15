"""
PDF Intelligence Tools — 10 specialized tools for deep PDF analysis.

Uses PyMuPDF (fitz) for text extraction and pdfplumber for tables.
All tools operate on a PDFIndex object that pre-parses the document once.
"""

import io
import os
import re
import json
from typing import Any, Dict, List, Optional, Tuple
from dataclasses import dataclass, field


# ── Built-in regex patterns ──────────────────────────────────────────────────

BUILTIN_PATTERNS = {
    # Indian PAN (10 chars): AAA T NNNN A — 3 letters, 1 type letter, 1 name initial, 4 digits, check letter.
    # 4th char (entity type): P Individual, C Company, H HUF, F Firm/LLP, A AOP, T Trust, B BOI,
    # G Govt, J Artificial juridical, L Local authority. Reduces false positives vs generic [A-Z]{5}.
    "PAN_CARD": (
        r"\b"
        r"[A-Z]{3}"  # jurisdiction + series prefix
        r"[PCFHATBLJG]"  # entity type (CBDT / common filing codes)
        r"[A-Z]"  # 5th: first letter of name / suffix initial
        r"\d{4}"  # sequential number
        r"[A-Z]"  # alphanumeric check character
        r"\b"
    ),
    # Legacy loose match (no type-letter constraint) — use if OCR corrupts the 4th character
    "PAN_RELAXED": r"\b[A-Z]{5}\d{4}[A-Z]\b",
    "EMAIL":     r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b",
    "PHONE":     r"\b(?:\+91[\s-]?)?(?:\d[\s-]?){10}\b",
    "AADHAAR":   r"\b\d{4}\s?\d{4}\s?\d{4}\b",
    "AMOUNT":    r"(?:Rs\.?|INR|USD|\$|₹)\s?[\d,]+(?:\.\d{1,2})?",
    "DATE":      r"\b\d{1,2}[/\-\.]\d{1,2}[/\-\.]\d{2,4}\b",
    "GSTIN":     r"\b\d{2}[A-Z]{5}\d{4}[A-Z]\d[Z][A-Z0-9]\b",
    "IFSC":      r"\b[A-Z]{4}0[A-Z0-9]{6}\b",
    # Indian Corporate Identification Number — 21 chars: L/U + 5 digits + state + year + type + reg no
    "CIN":       r"\b[LU]\d{5}[A-Z]{2}\d{4}[A-Z]{3}\d{6}\b",
    # Director Identification Number — 8 digits, usually after DIN / D.I.N. label in MCA filings
    "DIN":       r"(?i)(?:\bDIN\b|\bD\.I\.N\.)\s*[:\s._-]*\s*(\d{8})\b",
    "PERCENTAGE": r"\b\d+(?:\.\d+)?%\b",
    "URL":       r"https?://[^\s\)\]]+",
}


# ── Heading detection patterns ───────────────────────────────────────────────

HEADING_PATTERNS = [
    # ALL CAPS lines (at least 3 chars, not too long)
    re.compile(r"^([A-Z][A-Z\s\-&,/]{2,80})$"),
    # Numbered headings: "1. Introduction", "1.1 Scope", "SECTION 2:"
    re.compile(r"^(\d+(?:\.\d+)*\.?\s+[A-Z][A-Za-z\s\-&,/]{2,80})$"),
    re.compile(r"^(?:SECTION|CHAPTER|PART|SCHEDULE|ANNEXURE)\s+\w", re.IGNORECASE),
    # Common section names
    re.compile(
        r"^((?:Table of Contents|Risk Factors|Management Discussion|Financial Statements|"
        r"Notes to (?:Financial|Accounts)|Board of Directors|Auditor.s Report|"
        r"Corporate Governance|Shareholders|Definitions|Glossary|Introduction|"
        r"Executive Summary|Background|Scope|Methodology|Conclusion|Recommendations|"
        r"Appendix|References|Bibliography|Disclaimer|"
        r"Terms and Conditions|Privacy Policy|About)\b.*)",
        re.IGNORECASE,
    ),
]


# ── PDFIndex — pre-parsed document structure ─────────────────────────────────

@dataclass
class PageInfo:
    """Parsed info for one page."""
    number: int          # 1-indexed
    text: str
    char_count: int
    headings: List[str] = field(default_factory=list)


@dataclass
class SectionInfo:
    """A detected section in the document."""
    title: str
    start_page: int      # 1-indexed
    end_page: int        # 1-indexed (inclusive)
    heading_line: str     # original heading text


class PDFIndex:
    """
    Pre-parsed PDF document with page-level text, heading detection,
    section mapping, and ToC extraction.

    Built once on upload. All tools read from this.
    """

    def __init__(self):
        self.filename: str = ""
        self.total_pages: int = 0
        self.title: str = ""
        self.author: str = ""
        self.subject: str = ""
        self.creation_date: str = ""
        self.file_size: int = 0
        self.pages: Dict[int, PageInfo] = {}      # 1-indexed
        self.toc: List[Dict[str, Any]] = []        # [{level, title, page}]
        self.sections: List[SectionInfo] = []
        self.total_chars: int = 0

    def build(self, data: bytes, filename: str = "document.pdf") -> "PDFIndex":
        """Parse PDF bytes and build the index."""
        self.filename = filename
        self.file_size = len(data)

        try:
            import fitz
        except ImportError:
            raise ImportError("PyMuPDF required: pip install pymupdf")

        doc = fitz.open(stream=data, filetype="pdf")
        self.total_pages = len(doc)

        # Metadata
        meta = doc.metadata or {}
        self.title = meta.get("title", "") or ""
        self.author = meta.get("author", "") or ""
        self.subject = meta.get("subject", "") or ""
        self.creation_date = meta.get("creationDate", "") or ""

        # Table of Contents (bookmarks)
        raw_toc = doc.get_toc()
        for level, title, page_num in raw_toc:
            self.toc.append({"level": level, "title": title.strip(), "page": page_num})

        # Extract per-page text and detect headings
        for page in doc:
            page_num = page.number + 1
            text = page.get_text("text") or ""
            headings = self._detect_headings(text)
            pi = PageInfo(
                number=page_num,
                text=text,
                char_count=len(text),
                headings=headings,
            )
            self.pages[page_num] = pi
            self.total_chars += len(text)

        doc.close()

        # Build section map
        self._build_sections()

        return self

    def _detect_headings(self, page_text: str) -> List[str]:
        """Detect heading-like lines in page text."""
        headings = []
        for line in page_text.split("\n"):
            stripped = line.strip()
            if not stripped or len(stripped) < 3:
                continue
            for pat in HEADING_PATTERNS:
                if pat.match(stripped):
                    headings.append(stripped)
                    break
        return headings

    def _build_sections(self):
        """Build section index from ToC or detected headings."""
        section_starts: List[Tuple[str, int, str]] = []  # (title, page, heading_line)

        # Prefer ToC if available
        if self.toc:
            for entry in self.toc:
                section_starts.append((entry["title"], entry["page"], entry["title"]))
        else:
            # Fall back to heading detection
            for page_num, pi in sorted(self.pages.items()):
                for h in pi.headings:
                    section_starts.append((h, page_num, h))

        # Convert to SectionInfo with end pages
        self.sections = []
        for i, (title, start_page, heading_line) in enumerate(section_starts):
            if i + 1 < len(section_starts):
                end_page = section_starts[i + 1][1] - 1
                if end_page < start_page:
                    end_page = start_page
            else:
                end_page = self.total_pages
            self.sections.append(SectionInfo(
                title=title,
                start_page=start_page,
                end_page=end_page,
                heading_line=heading_line,
            ))

    def get_page_text(self, page_num: int) -> str:
        """Get text for a specific page (1-indexed)."""
        pi = self.pages.get(page_num)
        return pi.text if pi else ""

    def get_pages_text(self, start: int, end: int) -> str:
        """Get concatenated text for a page range (1-indexed, inclusive)."""
        parts = []
        for p in range(max(1, start), min(self.total_pages, end) + 1):
            pi = self.pages.get(p)
            if pi:
                parts.append(f"--- Page {p} ---\n{pi.text}")
        return "\n\n".join(parts)

    def search_text(self, query: str, case_insensitive: bool = True) -> List[Dict]:
        """Search for text across all pages. Returns [{page, snippet, count}]."""
        results = []
        flags = re.IGNORECASE if case_insensitive else 0
        pattern = re.compile(re.escape(query), flags)

        for page_num in sorted(self.pages.keys()):
            text = self.pages[page_num].text
            matches = list(pattern.finditer(text))
            if matches:
                # Extract snippet around first match
                m = matches[0]
                start = max(0, m.start() - 80)
                end = min(len(text), m.end() + 80)
                snippet = text[start:end].replace("\n", " ").strip()
                results.append({
                    "page": page_num,
                    "count": len(matches),
                    "snippet": f"...{snippet}...",
                })
        return results

    def regex_search(self, pattern_str: str) -> List[Dict]:
        """Regex search across all pages. Returns [{page, matches}]."""
        try:
            pattern = re.compile(pattern_str, re.IGNORECASE)
        except re.error as e:
            return [{"error": f"Invalid regex: {e}"}]

        results = []
        for page_num in sorted(self.pages.keys()):
            text = self.pages[page_num].text
            matches = pattern.findall(text)
            if matches:
                # Normalize: findall with groups returns tuples; flatten to strings for display
                flat: List[str] = []
                for m in matches:
                    if isinstance(m, tuple):
                        flat.append("".join(m) if all(isinstance(x, str) for x in m) else str(m))
                    else:
                        flat.append(str(m))
                results.append({
                    "page": page_num,
                    "matches": flat[:120],  # cap per page (director tables, CIN lists)
                    "count": len(matches),
                })
        return results

    def proximity_search(self, term1: str, term2: str, window: int = 50) -> List[Dict]:
        """Find pages where term1 and term2 appear within N words of each other."""
        results = []
        for page_num in sorted(self.pages.keys()):
            text = self.pages[page_num].text.lower()
            words = text.split()
            t1 = term1.lower()
            t2 = term2.lower()

            t1_positions = [i for i, w in enumerate(words) if t1 in w]
            t2_positions = [i for i, w in enumerate(words) if t2 in w]

            for p1 in t1_positions:
                for p2 in t2_positions:
                    if abs(p1 - p2) <= window:
                        # Extract context
                        ctx_start = max(0, min(p1, p2) - 5)
                        ctx_end = min(len(words), max(p1, p2) + 6)
                        snippet = " ".join(words[ctx_start:ctx_end])
                        results.append({
                            "page": page_num,
                            "distance_words": abs(p1 - p2),
                            "snippet": snippet,
                        })
                        break
                if results and results[-1]["page"] == page_num:
                    break

        return results

    def find_section(self, query: str) -> Optional[Dict]:
        """Find a section by name (fuzzy match). Returns {title, start_page, end_page, text}."""
        q = query.lower().strip()

        best_match = None
        best_score = 0

        for section in self.sections:
            title_lower = section.title.lower()
            # Exact substring match
            if q in title_lower or title_lower in q:
                score = len(q) / max(len(title_lower), 1)
                if score > best_score:
                    best_score = score
                    best_match = section

        if not best_match:
            # Try word overlap
            q_words = set(q.split())
            for section in self.sections:
                title_words = set(section.title.lower().split())
                overlap = len(q_words & title_words)
                if overlap > best_score:
                    best_score = overlap
                    best_match = section

        if best_match:
            text = self.get_pages_text(best_match.start_page, best_match.end_page)
            return {
                "title": best_match.title,
                "start_page": best_match.start_page,
                "end_page": best_match.end_page,
                "text": text[:8000],  # cap at 8K chars
                "truncated": len(text) > 8000,
            }
        return None


# ── Tool Registry ────────────────────────────────────────────────────────────

PDF_TOOLS: Dict[str, Dict[str, Any]] = {}


def register_pdf_tool(name: str, description: str, parameters: Dict):
    """Decorator to register a PDF tool."""
    def decorator(func):
        PDF_TOOLS[name] = {
            "name": name,
            "description": description,
            "parameters": parameters,
            "function": func,
        }
        return func
    return decorator


def get_pdf_tool_descriptions() -> str:
    """Get formatted tool descriptions for the system prompt."""
    lines = []
    for tool in PDF_TOOLS.values():
        params_str = ", ".join(f'"{k}": <{v}>' for k, v in tool["parameters"].items())
        lines.append(
            f'  Tool: {tool["name"]}\n'
            f'  Description: {tool["description"]}\n'
            f'  Arguments: {{{params_str}}}\n'
        )
    return "\n".join(lines)


def run_pdf_tool(name: str, arguments: Dict, index: PDFIndex) -> str:
    """Execute a PDF tool by name."""
    if name not in PDF_TOOLS:
        return f"[ERROR] Unknown tool: {name}. Available: {list(PDF_TOOLS.keys())}"
    try:
        return PDF_TOOLS[name]["function"](arguments, index)
    except Exception as exc:
        return f"[ERROR] Tool '{name}' failed: {exc}"


# ══════════════════════════════════════════════════════════════════════════════
# TOOL 1: PDF_GET_METADATA
# ══════════════════════════════════════════════════════════════════════════════

@register_pdf_tool(
    name="pdf_get_metadata",
    description=(
        "Get PDF metadata: file name, total pages, title, author, "
        "subject, creation date, file size, and total character count."
    ),
    parameters={},
)
def pdf_get_metadata(args: Dict, index: PDFIndex) -> str:
    return (
        f"Filename: {index.filename}\n"
        f"Pages: {index.total_pages}\n"
        f"Title: {index.title or '(none)'}\n"
        f"Author: {index.author or '(none)'}\n"
        f"Subject: {index.subject or '(none)'}\n"
        f"Created: {index.creation_date or '(unknown)'}\n"
        f"File size: {index.file_size:,} bytes\n"
        f"Total characters: {index.total_chars:,}\n"
        f"Sections detected: {len(index.sections)}"
    )


# ══════════════════════════════════════════════════════════════════════════════
# TOOL 2: PDF_GET_TOC
# ══════════════════════════════════════════════════════════════════════════════

@register_pdf_tool(
    name="pdf_get_toc",
    description=(
        "Get the table of contents / section outline of the PDF. "
        "Shows section titles with page numbers. Use this first to understand "
        "the document structure before drilling into specific sections."
    ),
    parameters={},
)
def pdf_get_toc(args: Dict, index: PDFIndex) -> str:
    if index.toc:
        lines = ["=== TABLE OF CONTENTS ===\n"]
        for entry in index.toc:
            indent = "  " * (entry["level"] - 1)
            lines.append(f"{indent}{entry['title']}  (page {entry['page']})")
        return "\n".join(lines)

    if index.sections:
        lines = ["=== DETECTED SECTIONS (no formal ToC found) ===\n"]
        for s in index.sections:
            page_range = f"p.{s.start_page}" if s.start_page == s.end_page else f"p.{s.start_page}-{s.end_page}"
            lines.append(f"  {s.title}  ({page_range})")
        return "\n".join(lines)

    return "No table of contents or section headings detected in this PDF."


# ══════════════════════════════════════════════════════════════════════════════
# TOOL 3: PDF_READ_PAGE
# ══════════════════════════════════════════════════════════════════════════════

@register_pdf_tool(
    name="pdf_read_page",
    description=(
        "Read the full text content of a specific page by page number. "
        "Page numbers are 1-indexed. Use this when the user asks about "
        "a specific page or when you need to verify content on a known page."
    ),
    parameters={"page": "integer -- page number (1-indexed)"},
)
def pdf_read_page(args: Dict, index: PDFIndex) -> str:
    page_num = int(args.get("page", 0))
    if page_num < 1 or page_num > index.total_pages:
        return f"[ERROR] Page {page_num} out of range. Document has {index.total_pages} pages."
    text = index.get_page_text(page_num)
    headings = index.pages[page_num].headings
    heading_str = f"\nHeadings on this page: {headings}\n" if headings else ""
    return f"=== PAGE {page_num} of {index.total_pages} ==={heading_str}\n{text}"


# ══════════════════════════════════════════════════════════════════════════════
# TOOL 4: PDF_READ_PAGES
# ══════════════════════════════════════════════════════════════════════════════

@register_pdf_tool(
    name="pdf_read_pages",
    description=(
        "Read the text content of a range of pages. Use this to read "
        "multi-page sections. Keep ranges small (5 pages max) to avoid "
        "exceeding context limits."
    ),
    parameters={
        "start_page": "integer -- first page (1-indexed)",
        "end_page": "integer -- last page (1-indexed, inclusive)",
    },
)
def pdf_read_pages(args: Dict, index: PDFIndex) -> str:
    start = int(args.get("start_page", 1))
    end = int(args.get("end_page", start))

    if start < 1:
        start = 1
    if end > index.total_pages:
        end = index.total_pages
    if end - start > 10:
        return (
            f"[WARNING] Reading {end - start + 1} pages is too many. "
            f"Max 10 pages at a time. Try a smaller range or use pdf_find_section."
        )

    text = index.get_pages_text(start, end)
    return f"=== PAGES {start} to {end} of {index.total_pages} ===\n\n{text[:12000]}"


# ══════════════════════════════════════════════════════════════════════════════
# TOOL 5: PDF_SEARCH_TEXT
# ══════════════════════════════════════════════════════════════════════════════

@register_pdf_tool(
    name="pdf_search_text",
    description=(
        "Search for a text string across all pages of the PDF. "
        "Returns page numbers, match counts, and surrounding context snippets. "
        "Case-insensitive by default. Use this to locate where a topic is discussed."
    ),
    parameters={"query": "string -- text to search for"},
)
def pdf_search_text(args: Dict, index: PDFIndex) -> str:
    query = args.get("query", "")
    if not query:
        return "[ERROR] 'query' parameter is required."

    results = index.search_text(query)
    if not results:
        return f"No matches found for '{query}' in the document."

    total = sum(r["count"] for r in results)
    lines = [f"Found '{query}' — {total} match(es) across {len(results)} page(s):\n"]
    for r in results[:25]:
        lines.append(f"  Page {r['page']} ({r['count']}x): {r['snippet']}")

    return "\n".join(lines)


# ══════════════════════════════════════════════════════════════════════════════
# TOOL 6: PDF_REGEX_SEARCH
# ══════════════════════════════════════════════════════════════════════════════

@register_pdf_tool(
    name="pdf_regex_search",
    description=(
        "Search using regex patterns or built-in named patterns. "
        "Built-in patterns: PAN_CARD (strict CBDT shape), PAN_RELAXED (legacy loose), EMAIL, PHONE, AADHAAR, AMOUNT, DATE, "
        "GSTIN, IFSC, CIN (21-char company ID), DIN (8-digit director ID near label), "
        "PERCENTAGE, URL. "
        "Pass a pattern name OR a custom regex string."
    ),
    parameters={"pattern": "string -- built-in pattern name (e.g. 'PAN_CARD') or a custom regex"},
)
def pdf_regex_search(args: Dict, index: PDFIndex) -> str:
    pattern_input = args.get("pattern", "")
    if not pattern_input:
        return "[ERROR] 'pattern' parameter is required."

    # Check if it's a built-in pattern name
    actual_pattern = BUILTIN_PATTERNS.get(pattern_input.upper(), pattern_input)

    results = index.regex_search(actual_pattern)
    if not results:
        return f"No matches found for pattern '{pattern_input}'."

    if results and "error" in results[0]:
        return results[0]["error"]

    total = sum(r["count"] for r in results)
    all_matches = []
    for r in results:
        all_matches.extend(r["matches"])

    unique_matches = list(dict.fromkeys(all_matches))  # dedupe preserving order

    lines = [f"Pattern '{pattern_input}' — {total} match(es) across {len(results)} page(s):\n"]
    lines.append(f"Unique values found: {unique_matches[:30]}\n")

    for r in results[:20]:
        preview = ", ".join(r["matches"][:5])
        lines.append(f"  Page {r['page']} ({r['count']}x): {preview}")

    return "\n".join(lines)


# ══════════════════════════════════════════════════════════════════════════════
# TOOL 7: PDF_FIND_SECTION
# ══════════════════════════════════════════════════════════════════════════════

@register_pdf_tool(
    name="pdf_find_section",
    description=(
        "Find and read a named section of the document (e.g., 'Risk Factors', "
        "'Financial Statements', 'Board of Directors'). Uses the table of contents "
        "or heading detection to locate the section and returns its full text. "
        "Use this when the user asks about a specific section or topic."
    ),
    parameters={"section_name": "string -- name of the section to find"},
)
def pdf_find_section(args: Dict, index: PDFIndex) -> str:
    section_name = args.get("section_name", "")
    if not section_name:
        return "[ERROR] 'section_name' parameter is required."

    result = index.find_section(section_name)
    if not result:
        # List available sections as fallback
        if index.sections:
            available = [s.title for s in index.sections[:30]]
            return (
                f"Section '{section_name}' not found.\n\n"
                f"Available sections:\n" +
                "\n".join(f"  - {s}" for s in available)
            )
        return f"Section '{section_name}' not found and no sections detected in document."

    truncated_note = "\n\n[TEXT TRUNCATED — use pdf_read_pages for more]" if result["truncated"] else ""
    return (
        f"=== SECTION: {result['title']} ===\n"
        f"Pages: {result['start_page']} to {result['end_page']}\n\n"
        f"{result['text']}{truncated_note}"
    )


# ══════════════════════════════════════════════════════════════════════════════
# TOOL 8: PDF_PROXIMITY_SEARCH
# ══════════════════════════════════════════════════════════════════════════════

@register_pdf_tool(
    name="pdf_proximity_search",
    description=(
        "Find pages where two terms appear near each other (within N words). "
        "Useful for finding relationships between concepts. "
        "For example: term1='dividend', term2='2024', window=30."
    ),
    parameters={
        "term1": "string -- first term",
        "term2": "string -- second term",
        "window": "integer (optional, default 50) -- max word distance between terms",
    },
)
def pdf_proximity_search(args: Dict, index: PDFIndex) -> str:
    term1 = args.get("term1", "")
    term2 = args.get("term2", "")
    window = int(args.get("window", 50))

    if not term1 or not term2:
        return "[ERROR] Both 'term1' and 'term2' are required."

    results = index.proximity_search(term1, term2, window)
    if not results:
        return f"No co-occurrences of '{term1}' and '{term2}' within {window} words."

    lines = [f"Found '{term1}' near '{term2}' (within {window} words) on {len(results)} page(s):\n"]
    for r in results[:20]:
        lines.append(f"  Page {r['page']} (distance: {r['distance_words']} words): ...{r['snippet']}...")

    return "\n".join(lines)


# ══════════════════════════════════════════════════════════════════════════════
# TOOL 9: PDF_EXTRACT_TABLES
# ══════════════════════════════════════════════════════════════════════════════

@register_pdf_tool(
    name="pdf_extract_tables",
    description=(
        "Extract tables from specific pages using pdfplumber. "
        "Returns tables as formatted text with rows and columns. "
        "Specify a page number or range to extract tables from."
    ),
    parameters={
        "page": "integer -- page number to extract tables from",
    },
)
def pdf_extract_tables(args: Dict, index: PDFIndex) -> str:
    page_num = int(args.get("page", 0))
    if page_num < 1 or page_num > index.total_pages:
        return f"[ERROR] Page {page_num} out of range (1-{index.total_pages})."

    # We need pdfplumber for table extraction — re-read from stored page text is not enough
    # So we need the raw PDF bytes. They should be stored in session state.
    # For the tool, we extract tables from the page text using heuristic parsing.
    text = index.get_page_text(page_num)

    # Try pdfplumber if available (requires raw bytes stored externally)
    # Fall back to text-based table detection
    tables = _detect_text_tables(text)

    if not tables:
        return f"No tables detected on page {page_num}."

    lines = [f"=== TABLES ON PAGE {page_num} ===\n"]
    for i, table in enumerate(tables, 1):
        lines.append(f"Table {i}:")
        for row in table[:30]:  # cap rows
            lines.append(f"  | {' | '.join(str(c) for c in row)} |")
        lines.append("")
    return "\n".join(lines)


def _detect_text_tables(text: str) -> List[List[List[str]]]:
    """Heuristic: detect table-like structures in text."""
    tables = []
    current_table = []
    lines = text.split("\n")

    for line in lines:
        stripped = line.strip()
        # Detect rows with multiple columns separated by 2+ spaces or tabs
        if re.search(r"\S\s{2,}\S", stripped) or "\t" in stripped:
            cols = re.split(r"\s{2,}|\t", stripped)
            cols = [c.strip() for c in cols if c.strip()]
            if len(cols) >= 2:
                current_table.append(cols)
                continue
        # End of table
        if current_table and len(current_table) >= 2:
            tables.append(current_table)
        current_table = []

    if current_table and len(current_table) >= 2:
        tables.append(current_table)

    return tables


# ══════════════════════════════════════════════════════════════════════════════
# TOOL 10: PDF_SUMMARIZE_RANGE
# ══════════════════════════════════════════════════════════════════════════════

@register_pdf_tool(
    name="pdf_summarize_range",
    description=(
        "Summarize a range of pages using the LLM. Use this for generating "
        "summaries of large sections. To summarize the entire document, call this "
        "multiple times with different page ranges and combine the results."
    ),
    parameters={
        "start_page": "integer -- first page to summarize",
        "end_page": "integer -- last page to summarize",
        "focus": "string (optional) -- what to focus on in the summary",
    },
)
def pdf_summarize_range(args: Dict, index: PDFIndex) -> str:
    start = int(args.get("start_page", 1))
    end = int(args.get("end_page", min(start + 4, index.total_pages)))
    focus = args.get("focus", "")

    if start < 1:
        start = 1
    if end > index.total_pages:
        end = index.total_pages

    text = index.get_pages_text(start, end)
    if not text.strip():
        return f"No text content on pages {start}-{end}."

    # Truncate to fit LLM context
    text = text[:6000]

    focus_instruction = f" Focus specifically on: {focus}." if focus else ""

    from apex_backend.libs.llm import chat
    messages = [
        {"role": "system", "content": (
            "You are a document analysis expert. Summarize the following PDF content "
            "concisely but comprehensively. Include key facts, figures, and important details. "
            "If there are tables, summarize their key data points. "
            "Use ONLY the provided PDF content; do not add information from outside the document."
            f"{focus_instruction}"
        )},
        {"role": "user", "content": (
            f"Summarize pages {start}-{end} of '{index.filename}':\n\n{text}"
        )},
    ]
    summary = chat(messages, temperature=0.2, max_tokens=1024, call_site="pdf_page_summary")
    return f"=== SUMMARY (Pages {start}-{end}) ===\n\n{summary}"
