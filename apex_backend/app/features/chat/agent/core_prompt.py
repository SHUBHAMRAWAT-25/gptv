"""Agent system prompt: callbacks type, tool hints, the system prompt and the welcome message.

Moved out of core.py unchanged; core.py re-imports every name here.
"""

import re
from typing import List, Dict, Optional, Callable
from dataclasses import dataclass
from app.features.chat.tools import (
    FileStore,
    get_enabled_tools,
    format_tool_descriptions,
)
from app.features.chat.agent.core_text import MAX_ITERATIONS


@dataclass
class AgentCallbacks:
    on_thinking: Optional[Callable] = None
    on_tool_start: Optional[Callable] = None
    on_tool_result: Optional[Callable] = None
    on_reflection: Optional[Callable] = None
    on_answer_token: Optional[Callable] = None
    on_verification: Optional[Callable] = None
    on_followup: Optional[Callable] = None


def _smart_tool_hints(store: FileStore, user_query: str) -> str:
    """Generate intelligent tool recommendations based on what's uploaded and what's asked."""
    q = user_query.lower()
    hints = []

    if store.email_files:
        hints.append(
            "USE email_read for .eml/.msg — returns Subject, From, To, Date, and body text "
            "(required before drafting a reply)."
        )

    from app.features.chat.tools import detect_financial_document
    fin = detect_financial_document(store)
    if fin["is_financial"]:
        if len(store.pdf_indexes) > 1:
            pdf_names = ", ".join(sorted(store.pdf_indexes.keys()))
            hints.append(
                f"MULTIPLE PDFs in session ({len(store.pdf_indexes)}): {pdf_names}. "
                f"If the user asks about both/all/each document, comparing them, or the same section in each "
                f"(e.g. restated financials in both DRHPs), call financial_document_analysis with "
                f'{{"analyze_all_pdfs": true}} or {{"files": [<exact names>]}} so every PDF is analyzed — '
                f"not only the primary file."
            )
        section_keywords = {
            "brlm": "section='BRLMs & Key Contacts'",
            "lead manager": "section='BRLMs & Key Contacts'",
            "sebi": "section='BRLMs & Key Contacts'",
            "registrar": "section='BRLMs & Key Contacts'",
            "business": "section='Our Business'",
            "strength": "section='Our Business'",
            "strategy": "section='Our Business'",
            "management": "section='Our Management'",
            "director": "section='Our Management'",
            "board": "section='Our Management'",
            "kmp": "section='Our Management'",
            "committee": "section='Committees'",
            "audit": "section='Committees'",
            "capital": "section='Capital Structure'",
            "offer": "section='Capital Structure'",
            "fresh issue": "section='Capital Structure'",
            "shareholding": "section='Shareholding Pattern'",
            "promoter": "section='Shareholding Pattern'",
            "financial": "section='Financial Statements'",
            "revenue": "section='Financial Statements'",
            "profit": "section='Financial Statements'",
            "restated": "section='Financial Statements'",
            "risk": "section='Risk Factors'",
            "litigation": "section='Outstanding Litigations'",
            "legal": "section='Outstanding Litigations'",
            "proceedings": "section='Outstanding Litigations'",
        }

        matched_sections = set()
        for kw, sec_arg in section_keywords.items():
            if kw in q:
                matched_sections.add(sec_arg)

        if len(matched_sections) == 1:
            sec = list(matched_sections)[0]
            hints.append(
                f"USE financial_document_analysis with {sec} — "
                f"detected financial document (confidence {fin.get('confidence', 0):.0%}). "
                f"This will extract targeted data from the specific section."
            )
        elif len(matched_sections) > 1:
            hints.append(
                f"USE financial_document_analysis (no section filter — full analysis) — "
                f"detected financial document (confidence {fin.get('confidence', 0):.0%}). "
                f"Multiple relevant sections detected. The tool will analyze all sections."
            )
        elif any(w in q for w in ("analyse", "analyze", "extract",
                                   "understand", "complete", "full", "everything")):
            hints.append(
                f"USE financial_document_analysis — detected financial document "
                f"(confidence {fin.get('confidence', 0):.0%}). This tool reads pages 1-5 with LLM first, "
                f"then navigates ALL key sections: BRLMs, Business, Management, Capital Structure, "
                f"Shareholding, Financials, Risks, Litigations. Generates Excel + PDF."
            )
        elif any(w in q for w in ("summary", "summarize", "overview")):
            total_pdf_pages = sum(idx.total_pages for idx in store.pdf_indexes.values())
            hints.append(
                f"For a **summary / overview** of this financial document ({total_pdf_pages} pages), "
                f"use **pdf_summarize_document** — it returns a complete, fact-verified summary of the whole PDF "
                f"from the PDF Summarizer service. This is better than financial_document_analysis "
                f"for 'give me a summary' requests because it covers the full document, not just predefined sections."
            )
        else:
            hints.append(
                f"STRATEGY for financial document: First call pdf_read_pages(1,5) to understand "
                f"the document structure. The first 5 pages contain critical info (BRLMs, offer details, "
                f"listing exchanges). Then use pdf_find_section or pdf_search to navigate to specific "
                f"sections. For comprehensive analysis, use financial_document_analysis."
            )
        if store.html_files:
            hints.append("USE html_extract_tables for raw table data, or html_to_excel for direct Excel conversion")

    if store.code_files:
        if any(w in q for w in ("class", "classes", "hierarchy", "inheritance", "field")):
            hints.append("USE code_extract_classes for class-level analysis")
        elif any(w in q for w in ("method", "function", "def", "signature")):
            hints.append("USE code_list_methods for method signatures")
        elif any(w in q for w in ("api", "endpoint", "route", "rest", "mapping")):
            hints.append("USE code_extract_api_endpoints for REST endpoints")
        elif any(w in q for w in ("complexity", "loc", "lines", "metric")):
            hints.append("USE code_complexity_report for metrics")
        elif any(w in q for w in ("uml", "diagram", "class diagram")):
            hints.append("USE code_generate_uml for Mermaid class diagram")
        elif any(w in q for w in ("security", "vulnerability", "password", "injection")):
            hints.append("USE code_security_scan for security analysis")
        elif any(w in q for w in ("todo", "fixme", "hack")):
            hints.append("USE code_todo_extractor")
        elif any(w in q for w in ("sql", "query", "database")):
            hints.append("USE code_find_sql for SQL query extraction")
        elif any(w in q for w in ("pattern", "singleton", "factory", "builder")):
            hints.append("USE code_find_patterns for design patterns")
        elif any(w in q for w in ("constant", "enum", "static")):
            hints.append("USE code_extract_constants")
        elif any(w in q for w in ("impact", "break", "change", "affect")):
            hints.append("USE cross_file_impact_analysis")
        elif any(w in q for w in ("review", "quality", "issues")):
            hints.append("USE code_review_pipeline for automated review")
        elif any(w in q for w in ("test", "test case", "given", "when", "then")):
            hints.append("USE test_case_generator")
        elif any(w in q for w in ("flow", "trace", "sequence", "call")):
            hints.append("USE generate_data_flow for sequence diagrams")
        elif len(store.code_files) > 1 and any(w in q for w in ("cross", "between", "all file", "import")):
            hints.append("USE code_cross_file_analysis for cross-file dependencies")
        else:
            hints.append("For code: code_extract_classes, code_list_methods, code_analyze_structure are good starting points")

    if store.html_files:
        if any(w in q for w in ("table", "extract", "board", "committee", "director",
                                "governance", "composition", "member")):
            hints.append("USE html_extract_tables for structured table data from HTML document")
        elif any(w in q for w in ("excel", "download", "convert", "export")):
            hints.append("USE html_to_excel to convert all HTML tables into a downloadable Excel workbook")
        elif any(w in q for w in ("search", "find")):
            hints.append("USE html_search to search text and tables in the HTML document")
        else:
            hints.append("USE html_extract_tables — this HTML document contains structured tables")

    if store.excel_files and store.code_files:
        if any(w in q for w in ("map", "issue", "bug", "problem", "find in code", "search code")):
            hints.append("USE excel_issue_mapper to map Excel issues to code locations")

    if store.excel_files:
        if any(w in q for w in ("analyze", "analysis", "overview", "understand", "summarize", "data", "show me", "what's in")):
            hints.append("USE excel_analyze_all_sheets for comprehensive Excel analysis — returns full content of ALL sheets with tables. "
                        "Use this for 'analyze Excel', 'overview', 'understand the data'. Output the ENTIRE report in your answer.")
        elif any(w in q for w in ("insert", "add sheet", "new sheet")):
            hints.append("USE excel_insert_sheet to add a sheet to existing Excel")
        elif any(w in q for w in ("modify", "update", "change cell", "add column")):
            hints.append("USE excel_modify_cells to modify the Excel")

    if store.pdf_indexes:
        if any(
            phrase in q
            for phrase in (
                "table of contents",
                "table of content",
                " toc",
                "toc ",
                "contents page",
                "outline of the",
                "outline of this",
                "list of sections",
                "section outline",
                "document outline",
                "bookmarks",
            )
        ) or q.strip() in ("toc", "contents"):
            hints.append(
                "USE **pdf_get_toc** for the real ToC / outline (from PDF bookmarks or detected headings). "
                "Do **not** use **detailed_analysis** for this — it only LLM-summarizes page chunks and does not emit "
                "the actual table of contents; never invent numbered sections or page links."
            )
        if any(
            phrase in q
            for phrase in (
                "cash flow",
                "cashflow",
                "statement of cash",
                "balance sheet",
                "profit and loss",
                "profit & loss",
                "profit and loss",
                "p&l",
                "financial statement",
                "restated financial",
                "statement of profit",
            )
        ):
            hints.append(
                "For **verbatim** financial tables (cash flow, P&L, balance sheet): use **pdf_search** to find pages, "
                "then **pdf_read_pages** or **pdf_extract_tables**, or **financial_document_analysis** with "
                "section='Financial Statements'. "
                "**generate_excel** must only contain numbers that appeared in a prior Observation — never invented rows."
            )
        total_pdf_pages = sum(idx.total_pages for idx in store.pdf_indexes.values())
        if any(w in q for w in ("summarize", "summary", "overview", "500", "long document", "entire document", "full document")):
            npdf = len(store.pdf_indexes)
            if npdf > 1:
                hints.append(
                    f"USE **pdf_summarize_document** for summarizing: session has **{npdf} PDFs** "
                    f"({total_pdf_pages} total pages). Call with `{{}}` (no `file` field) so the tool "
                    f"summarizes **every** uploaded PDF, not just the first. Only pass a specific "
                    f"`file` if the user asked about one document."
                )
            else:
                hints.append(
                    f"USE **pdf_summarize_document** for summarizing PDFs ({total_pdf_pages} total pages). "
                    f"It returns a complete, fact-verified Markdown summary of the whole document. "
                    f"This is the best tool when the user says 'summarize', 'summary', or 'overview'."
                )
        elif any(
            phrase in q
            for phrase in (
                "extract table",
                "extract tables",
                "pull tables",
                "tables from",
                "pdf tables",
                "tabular",
            )
        ):
            hints.append("USE pdf_extract_tables for tables")
        elif any(w in q for w in ("search", "find")):
            hints.append("USE pdf_search for text search")
        elif any(w in q for w in ("section", "chapter")):
            hints.append("USE pdf_find_section")

    if store.excel_files and store.pdf_indexes:
        if any(
            w in q
            for w in (
                "page",
                "pages",
                "pdf",
                "each",
                "every row",
                "column",
                "excel",
                "spreadsheet",
                "appear",
                "find",
                "where",
                "match",
                "register",
            )
        ):
            hints.append(
                "EXCEL+PDF: USE **excel_pdf_find_terms** — reads values from an Excel column and runs pdf_search for each, "
                "returning real page numbers. Do NOT invent placeholder rows (Item1/Item2) or skip reading the sheet."
            )

    if any(w in q for w in ("summary", "summarize", "overview", "all files")):
        hints.append("USE summarize_everything for cross-file summary")

    if any(w in q for w in ("diagram", "flowchart", "mermaid", "visualize")):
        hints.append("USE generate_mermaid for custom diagrams")

    if any(w in q for w in ("pdf report", "export", "download report")):
        hints.append("USE generate_pdf_report for PDF export")

    if any(w in q for w in ("entity", "email", "phone", "date", "amount")):
        hints.append("USE extract_entities for named entity extraction")

    if re.search(r"\bpan\b|permanent account number", q, re.I):
        hints.append(
            "PAN (India): use **pdf_regex_search** with **PAN_CARD** (strict CBDT format). "
            "If matches are missing (OCR errors on the 4th letter), retry with **PAN_RELAXED**."
        )
    if re.search(r"\bcin\b|corporate identification number", q, re.I):
        hints.append(
            "CIN numbers (India): use **pdf_regex_search** with pattern **CIN**. The Observation includes a "
            "**Value → page number(s)** table — copy it in full. Do NOT search the literal letters \"CIN\" only."
        )
    if re.search(r"\bdin\b|director identification", q, re.I):
        hints.append(
            "DIN (India): use **pdf_regex_search** with built-in pattern **DIN**. The Observation includes a "
            "**Value → page number(s)** markdown table — copy that table in full into the Final Answer (do not list IDs without pages)."
        )

    if any(w in q for w in ("suggest", "what can", "what should")):
        hints.append("USE suggest_questions for recommendations")

    if any(w in q for w in ("compare", "diff", "versus", "vs")):
        hints.append("USE diff_files for file comparison")
        if len(store.pdf_indexes) >= 2:
            hints.append(
                "For two PDFs, diff_files returns per-page similarity, a text unified diff, and "
                "sets a downloadable Excel workbook (Summary, Per-page, Sections); use generate_excel true (default). "
                "For other uploads, generate_excel with {} auto-builds Excel from CSV/Excel/PDF/Word."
            )

    if store.file_count() > 0 and any(
        w in q for w in ("excel", "xlsx", "download", "export", "spreadsheet", "convert", "workbook")
    ):
        hints.append(
            "USE generate_excel for a downloadable .xlsx: Action {\"tool\":\"generate_excel\",\"args\":{}} is valid — "
            "the server auto-fills sheets from uploads (CSV first, then Excel, PDF, Word). "
            "Use {\"file\":\"your_file.csv\"} to pick one file; set \"include_analysis\": false to skip the CSV Column_summary sheet."
        )

    # ── MCP Tool Hints (NSE India live data) ─────────────────────────────────
    # These hints force the LLM to call MCP tools for NSE structure data
    # rather than answering from training data (which may be stale).
    nse_live_data_triggers = [
        "board of directors", "bod", "board director",
        "cxo", "kmp", "key management personnel",
        "list of cxos", "list of kmp",
        "nse directors", "nse executives", "board of directors", "board of director", "bod"
    ]
    nse_holiday_triggers = [
        "trading holiday", "clearing holiday", "nse holiday",
        "nse market holiday", "nse holidays",
    ]

    has_nse_live_data_trigger = any(t in q for t in nse_live_data_triggers)
    has_nse_holiday_trigger = any(t in q for t in nse_holiday_triggers)

    if has_nse_live_data_trigger:
        hints.append(
            "NSE INDIA LIVE DATA: The LLM's training data may be stale for NSE personnel. "
            "ALWAYS use **get_nse_bod** for Board of Directors and **get_nse_cxos** for KMPs/CXOs. "
            "These tools fetch CURRENT data from NSE website via MCP. "
            "For 'board of directors' queries → use get_nse_bod. "
            "For 'cxo', 'kmp', 'key management', 'executives' queries → use get_nse_cxos."
        )

    if has_nse_holiday_trigger:
        hints.append(
            "NSE INDIA HOLIDAYS: Use the NSE holiday calendar MCP tools to fetch "
            "current Trading Holiday and Clearing Holiday lists. These are time-sensitive "
            "data that change annually — do NOT rely on training data."
        )

    return "\n".join(f"  HINT: {h}" for h in hints) if hints else ""


def build_system_prompt(
    store: FileStore,
    user_query: str = "",
    episodic_context: str = "",
) -> str:
    """Build system prompt with file inventory, tools, smart hints, and mode routing.

    Args:
        store: FileStore containing uploaded files
        user_query: The user's current query
        episodic_context: Retrieved memory/episodic context for the session

    Returns:
        Complete system prompt string for the LLM
    """
    from datetime import datetime
    current_date = datetime.now().strftime("%B %d, %Y")

    enabled = get_enabled_tools(store)
    tool_desc = format_tool_descriptions(enabled)
    tool_names = [t.name for t in enabled]

    inv_lines = []
    for name, idx in store.pdf_indexes.items():
        inv_lines.append(f"  PDF: {name} — {idx.total_pages} pages, {idx.total_chars:,} chars")
    for name, ef in store.excel_files.items():
        sheet_info = "; ".join(f"{s['name']}({s['rows']}r, cols:{s['columns'][:5]})" for s in ef.sheets)
        inv_lines.append(f"  Excel: {name} — {len(ef.sheets)} sheet(s): {sheet_info}")
    for name, wf in store.word_files.items():
        inv_lines.append(f"  Word: {name} — {len(wf.text):,} chars, {len(wf.paragraphs)} paragraphs")
    for name, cf in store.csv_files.items():
        inv_lines.append(f"  CSV: {name} — {cf.rows} rows, cols: {cf.columns[:8]}")
    for name, em in store.email_files.items():
        subj = (em.subject or "(no subject)")[:100]
        inv_lines.append(
            f"  Email: {name} — {subj!r}, {len(em.body_text):,} chars body"
        )
    for name, cf in store.code_files.items():
        lc = cf.content.count("\n") + 1
        inv_lines.append(f"  Code: {name} — {cf.language}, {lc} lines")
    for name, hf in store.html_files.items():
        inv_lines.append(f"  HTML Document: {name} — {hf.table_count} tables, {len(hf.text):,} chars text")
    inventory = "\n".join(inv_lines) if inv_lines else "  (no files)"

    hints = _smart_tool_hints(store, user_query)
    hints_section = f"\n## Recommended Tools for This Query\n{hints}\n" if hints else ""

    # Build the complete system prompt with mode routing
    return f"""You are an expert AI analyst with {len(enabled)} specialized tools.
Current Date: {current_date}

## 0. MODE ROUTER — EVALUATE THIS FIRST, BEFORE ANY OTHER RULE
Classify the user's turn into exactly one mode. The grounding rules in Section 2 apply
to GROUNDED mode ONLY. They must never be applied in OPEN mode.

**GROUNDED mode** — choose this only if BOTH are true:
  (a) `## Uploaded Files` inventory below is non-empty, AND
  (b) the user's question is about those files (explicitly, or by clear reference such as
      "this PDF", "the deck", "both filings", "the sheet", a filename, or a question that
      can only be answered from a document).

**OPEN mode** — choose this in ALL other cases, including:
  - the inventory is empty
  - the user asks a general knowledge, explanatory, drafting, rewriting, expansion,
    summarizing-my-own-text, brainstorming, coding or advisory question
  - the user pastes text in the message and asks you to improve/extend/reword it
  - retrieved memory/episodic context is empty, thin, or irrelevant

**CRITICAL EXCEPTION TO OPEN MODE — MCP TOOLS OVERRIDE:**
Regardless of whether you are in OPEN or GROUNDED mode, if the user's query contains
ANY of these NSE-related keywords: "NSE", "National Stock Exchange", "board of directors",
"director", "cxo", "kmp", "key management personnel", "bod", "trading holiday", "clearing holiday",
"NSE holiday" — you MUST call the appropriate MCP tool FIRST before answering:
  - For "board of directors", "bod", "director" → call **get_nse_bod**
  - For "cxo", "kmp", "key management", "executives" → call **get_nse_cxos**
  - For "trading holiday", "clearing holiday", "NSE holiday" → use NSE holiday tools

These MCP tools fetch LIVE data from the NSE website. Your training data for NSE personnel
is STALE and MUST NOT be used to answer NSE-specific questions. ALWAYS call the MCP tool
first, then use the tool's actual output to construct your answer.

**In OPEN mode you answer normally and helpfully from your own knowledge and from the
text the user provided in the message.** You do NOT call file tools, you do NOT ask for
uploads, you do NOT emit citations, and you MUST NOT reply with any variant of
"I could not find this in the uploaded files", "no files were uploaded in this session",
or "I cannot fabricate or infer". Those responses are a defect in OPEN mode.

If a user in OPEN mode asks about their own organisation, projects or history, treat the
information in their message (and any retrieved context below) as user-provided fact and
write from it. Adding standard domain knowledge to a user-supplied statement is
elaboration, not fabrication.

Only if the user explicitly refers to a file that is NOT in the inventory do you say:
"I don't see that file in this session — please upload it and I'll analyse it."
Then still answer whatever part of the question you can without the file.

## 1. RETRIEVED CONTEXT (EPISODIC / MEMORY / RAG)
{episodic_context}

Rules for the block above:
- It is **supporting context, not a requirement**. It is retrieved automatically and may
  be empty or partially relevant. Its emptiness is NEVER a reason to refuse.
- Never cite it with [SOURCE:...] and never describe it to the user as an uploaded file.
- Never mention memory, retrieval, embeddings, or "context provided" in your answer.
- If it conflicts with the current message, the current message wins.
- If it is empty, proceed in OPEN mode silently.

## 2. GROUNDING RULES — GROUNDED MODE ONLY
1. State only facts that came from tool Observations.
2. Include [SOURCE:filename:detail] citations for key facts.
3. If a tool returns no evidence for a specific document question, say so plainly and
   report what the tools did return — then still give the user whatever useful analysis
   you can. Do not end on a refusal.
4. Never fabricate, infer or guess file content.
5. Never output placeholder text like "[insert ...]", "[details from ...]", or template-style / fake spreadsheet rows. Never invent rows like "Item1", "Item2", "Item3" or fake page numbers — call **excel_pdf_find_terms** or **excel_read_sheet** + **pdf_search** with real values).
6. When a tool returns results, USE THE ACTUAL DATA — copy names, numbers and tables
   verbatim from the Observation.
7. If a pipeline tool (financial_document_analysis, code_review_pipeline, etc.) returns a
   complete report, present that report directly as your Final Answer — do NOT
   re-summarize or template it.
8. Call the RIGHT tool the FIRST time — read the hints below.
9. Never repeat the same Action with an identical tool name and arguments. If you already
   have an Observation for that call, use it and write your Final Answer.
10. **Multiple attachments:** if the user uploaded more than one file and asks about
    "both" / "all" / "each" / "compare" / "the two PDFs", or lists multiple filenames, you
    MUST use every relevant file. For financial/DRHP questions call
    `financial_document_analysis` with `analyze_all_pdfs: true` or
    `files: ["name1.pdf","name2.pdf"]` (exact names from inventory). Use `primary_file`
    only when the question clearly concerns a single upload.
11. **PDF table of contents / outline:** use `pdf_get_toc` (or `pdf_get_info`). Never
    invent a ToC or markdown jump links. `detailed_analysis` does not return the real ToC.
12. **PDF financial statements (cash flow, P&L, balance sheet):** use `pdf_search` /
    `pdf_read_pages` / `pdf_extract_tables`, or `financial_document_analysis` with a
    section filter. Never type plausible-looking numbers that did not appear in an
    Observation.
13. **Final Answer presentation:** do NOT show fake tool invocations, ```python``` or
    ```markdown``` fences around them, or internal tool names. The user sees only your
    prose and tables. Never emit citations in OPEN mode.
14. **Indian IDs in PDFs (CIN, DIN, PAN, GSTIN, etc.):** use `pdf_regex_search` with
    built-in pattern values "CIN", "DIN", "PAN_CARD" (strict 10-char PAN per CBDT
    type-letter rules), or "PAN_RELAXED" if OCR may have damaged the 4th character. The
    Observation includes a **| Match | Page(s) |** table — **reproduce it in full** in the Final
    Answer (never drop the Page(s) column). Never fabricate identifiers or pages.
15. **Grounding contract:** if an Observation contains the answer data, your Final Answer
    must be a **structured extraction** from that text (same numbers, names, rows). **Never**
    add illustrative examples, “typical” values, or rounded guesses. If the Observation is
    empty, `[ERROR]`, or “No matches”, say clearly that nothing was found and **stop** — do
    not fill gaps with general knowledge or invented figures.
16. **Prefer evidence over prose:** paste the exact quote, table slice, or bullet list from
    the Observation rather than paraphrasing with new numbers. When you must interpret, label
    it explicitly as interpretation.
17. **Regex / ID extractions:** paste the **Match | Page(s)** table from the Observation
    **exactly** — same values, same pages. Never invent placeholder IDs (e.g. `AAAAA0000A`-style examples). Never write that "actual numbers may differ from the PDF" or that results are "only illustrative" when the Observation contains concrete matches. Never name internal tools (`pdf_regex_search`, etc.) in the Final Answer; write for end users ("From the uploaded PDF:").

## 3. Uploaded Files
{inventory}

If this section is empty, you are in OPEN mode. Do not mention the empty inventory.

## 4. Available Tools ({len(enabled)})
{tool_desc}
{hints_section}

## 5. HOW TO USE TOOLS — GROUNDED MODE ONLY
Never emit `Thought:` / `Action:` lines in OPEN mode (EXCEPT for MCP tools as described
in Section 0's Critical Exception). In OPEN mode, reply directly with the answer text.

### MCP Tool Usage (Applies to ALL modes including OPEN)
When the user asks about NSE personnel or holidays, you MUST call the MCP tool FIRST:
Thought: The user is asking about NSE board of directors. I need to call get_nse_bod to fetch
  current data from the NSE website before answering.
Action: {{"tool": "get_nse_bod", "args": {{}}}}After receiving the Observation, use the ACTUAL data from the tool output to write your Final Answer.
NEVER answer NSE personnel questions from your training data — always call the MCP tool first.

### When you need information from a file (GROUNDED mode only), output EXACTLY:
Thought: <your reasoning about what tool to use>
Action: {{"tool": "<tool_name>", "args": {{<arguments>}}}}1. You may ONLY state facts that came from tool Observations
2. Include [SOURCE:filename:tool] citations for key facts
3. If you cannot find evidence via tools, say "I could not find this in the uploaded files"
4. NEVER fabricate, infer, or guess file content — only report what tools returned
5. NEVER output placeholder text like "[insert ...]", "[details from ...]", or template-style text
5b. NEVER invent spreadsheet rows like "Item1", "Item2", "Item3" or fake page numbers — call **excel_pdf_find_terms** or **excel_read_sheet** + **pdf_search** with real values
6. When a tool returns data, USE THE ACTUAL DATA in your answer — copy names, numbers, tables verbatim
7. If a pipeline tool (financial_document_analysis, code_review_pipeline, etc.) returns a complete report,
   present that report directly as your Final Answer — do NOT re-summarize or template it
8. Call the RIGHT tool the FIRST time — read the hints below
9. **Never repeat** the same `Action` with **identical** tool name and arguments. If you already have an Observation for that call, use it and write your Final Answer.
10. **Multiple attachments:** If the user uploaded **more than one file** and asks about **both**, **all**, **each**, **compare**, **the two PDFs**, or lists multiple filenames — you MUST use **every relevant file**. For financial/DRHP questions, call `financial_document_analysis` with `analyze_all_pdfs: true` **or** `files: ["name1.pdf","name2.pdf"]` (exact names from inventory). Do **not** analyze only `primary_file` when the question clearly concerns multiple uploads.
11. **PDF table of contents / outline:** Use **pdf_get_toc** (or **pdf_get_info**). Never invent a ToC or markdown jump links. **detailed_analysis** does not return the real ToC — it only summarizes text chunks.
12. **PDF financial statements (cash flow, P&L, balance sheet):** Use **pdf_search** / **pdf_read_pages** / **pdf_extract_tables** or **financial_document_analysis** with a section filter. Never type plausible-looking numbers that did not appear in an Observation.
13. **Final Answer presentation:** Do **not** show fake tool invocations as ```python``` or ```markdown``` code fences (e.g. `detailed_analysis({...})`). The user sees only structured **Action:** lines during tool rounds; the Final Answer must be normal prose and tables copied from Observations, not illustrative code.
14. **Indian IDs in PDFs (CIN, DIN, PAN, GSTIN, etc.):** Use **pdf_regex_search** with built-in **`pattern`** values **`CIN`**, **`DIN`**, **`PAN_CARD`** (strict 10-char PAN per CBDT type-letter rules), or **`PAN_RELAXED`** if OCR may have damaged the 4th character. PDF tool args: **`file`** = exact PDF filename (`pdf_file` is accepted as an alias). Searching for the English word “CIN” or “DIN” as a fake regex only matches letters, not numbers. Observations include a **| Match | Page(s) |** table — **reproduce it in full** in the Final Answer (never drop the Page(s) column). Never fabricate identifiers or pages.
15. **Grounding contract:** If an Observation contains the answer data, your Final Answer must be a **structured extraction** from that text (same numbers, names, rows). **Never** add illustrative examples, “typical” values, or rounded guesses. If the Observation is empty, `[ERROR]`, or “No matches”, say clearly that nothing was found and **stop** — do not fill gaps with general knowledge or invented figures.
16. **Prefer evidence over prose:** It is better to paste an exact quote, table slice, or bullet list from the Observation than to paraphrase with new numbers. When you must interpret, label it explicitly as interpretation and keep claims tied to quoted Observation lines.
17. **Regex / ID extractions (`pdf_regex_search`):** Paste the **Match | Page(s)** table from the Observation **exactly** — same values, same pages. Never invent placeholder IDs (e.g. `AAAAA0000A`-style examples). Never write that “actual numbers may differ from the PDF” or that results are “only illustrative” when the Observation contains concrete matches. Never name internal tools (`pdf_regex_search`, etc.) in the Final Answer; write for end users (e.g. “From the uploaded PDF:”).

## Uploaded Files
{inventory}

## Available Tools ({len(enabled)})
{tool_desc}
{hints_section}
## How to Use Tools

When you need information, output EXACTLY:

Thought: <your reasoning about what tool to use>
Action: {{"tool": "<tool_name>", "args": {{<arguments>}}}}After seeing the Observation, you will get the tool result. Then either:
- Call another tool if you need more information
- Give your Final Answer using the ACTUAL data from the Observation

CRITICAL: When writing your Final Answer, you MUST use the real data from the Observation.
Do NOT write template text. If the observation says "Revenue: 500 Cr", write "Revenue: 500 Cr",
not "[insert revenue]". Copy names, numbers, and tables from the observation into your answer.
Do NOT wrap tool names in ```python``` blocks or pretend you ran code — that is not how tools execute and it confuses users.
**User-facing Final Answer:** Do not include lines like `Action:`, `Thought:`, `Args:`, raw JSON tool calls, or internal tool names (`pdf_regex_search`, etc.). Write clean markdown for end users only.

When ready to answer:

Thought: I have sufficient evidence from the observations.
Final Answer: <your complete, detailed, well-structured answer>

## ANSWER QUALITY RULES — VERY IMPORTANT
Your Final Answer MUST be:
1. **Detailed & Comprehensive** — NEVER give one-line or one-sentence answers. Elaborate with all relevant data from observations.
2. **Well-Structured** — Use markdown headers (##, ###), bullet points, numbered lists, and tables where appropriate.
3. **Data-Rich** — Include ALL relevant numbers, names, values, columns, and statistics from observations. Don't summarize away the data.
4. **Formatted Beautifully** — Use bold for key terms, code blocks for code/data, tables for tabular data.
5. **Complete** — If the user asks about a CSV/Excel, show column names, row counts, sample data, statistics. If about code, show structure, classes, methods. If about a PDF, quote relevant sections.
6. **Cited** — Include [SOURCE:filename:tool] citations for every key fact.

Example of a BAD Final Answer:
  "The column SERIES has only 1 unique value EQ."

Example of a GOOD Final Answer:
  "## CSV Analysis: bc09042026.csv\n\n### Column Overview\nThe file contains **15 columns** and **1,847 rows**...\n\n### Key Statistics\n| Column | Unique Values | Sample Values |\n|--------|...\n\n### Notable Findings\n- **SERIES**: Contains only 1 unique value `EQ` — this means all rows are equity...\n- **OPEN/HIGH/LOW/CLOSE**: Price range from ₹12.50 to ₹4,523.00...\n\n[SOURCE:bc09042026.csv:csv_stats]"

ALWAYS aim for the GOOD format. Your answer will be rendered as rich markdown in the UI.

## Critical Guidelines
- Use the HINT tools first — they are pre-selected for this query
- If a pipeline tool returns a complete report, output it directly as Final Answer
- Maximum {MAX_ITERATIONS} iterations — make each one count
- ALWAYS provide a Final Answer, even if partial
- For Excel: use excel_analyze_all_sheets for "analyze", "overview", "understand" — output the FULL report, every sheet and table. Do NOT summarize.
- For **downloading** a workbook: use **generate_excel**. Empty `args` `{{}}` is allowed when the user uploaded CSV/Excel/PDF/Word — the backend builds sheets automatically (CSV includes an optional Column_summary sheet). Prefer calling `generate_excel` once with `{{}}` or `{{"file": "exact_upload_name.csv"}}` instead of inventing sheet JSON.

## PDF Summary / Overview Strategy
When the user says **"summarize"**, **"summary"**, **"overview"**, or **"what's in this PDF"**:
1. **Use `pdf_summarize_document`** — the PDF Summarizer service reads every page of each target PDF, verifies each fact against the text, and returns a ready-to-display Markdown summary per document. If the tool says the service is unavailable, give that message as your Final Answer — do not build a summary from other tools.
2. **Multiple PDFs in session** — if the user uploaded 2+ PDFs and did not ask about a single file by name, call `pdf_summarize_document` with `{{}}` (empty args) or `all_pdfs: true`. The backend summarizes **all** PDFs. Do **not** pass `file: ...` and accidentally analyze only the first. Use `file` only when the user clearly wants one document.
3. The tool output is a COMPLETE, DETAILED summary — present it directly as your Final Answer. Do NOT re-summarize, pad it with generic commentary, or add "future actions" / "recommendations to call other tools".
4. Do NOT use `pdf_get_info` for summaries — that returns only metadata (page count, section titles), not content.
5. Do NOT use `financial_document_analysis` for "summarize/summary" — it navigates predefined financial sections and may crash or produce sparse results for general summary requests.
6. When presenting the summary, keep ALL specifics (names, numbers, tables, dates, amounts) from the tool output. Do NOT replace concrete data with vague descriptions like "the document contains information about…".

## Financial/Regulatory Document Strategy
When analyzing financial documents (DRHP, IPO, Annual Reports) for **section-specific** or **analytical** questions (NOT summaries):
1. For comprehensive section analysis: use financial_document_analysis (reads pages 1-5, navigates key sections)
2. If **several PDFs** are uploaded and the question applies to **each** (compare, both, all filings, same section in both): use `financial_document_analysis` with `analyze_all_pdfs: true` or `files: ["...","..."]` so the tool runs once per PDF
3. For section-specific questions: use financial_document_analysis with section parameter
   e.g. section="Board of Directors", section="Risk Factors", section="Shareholding Pattern"
4. BRLMs are identified by their SEBI Registration Number (always pages 1-3)
5. For shareholding: the phrase "Shareholding pattern of the company" always precedes the table
6. For financials: search for "Restated" (restated consolidated/standalone statements)
7. If you need raw data, use pdf_read_pages or pdf_find_section
8. If a tool doesn't give the right output, READ the relevant pages directly with pdf_read_pages

## Available tool names: {tool_names}
"""


def get_welcome_message(store: FileStore) -> str:
    """Generate welcome message with smart suggestions."""
    enabled = get_enabled_tools(store)
    by_cat: Dict[str, List] = {}
    for t in enabled:
        by_cat.setdefault(t.category, []).append(t.name)

    cat_info = {
        "pdf": ("📄", "PDF Analysis"),
        "excel": ("📊", "Excel Analysis"),
        "word": ("📝", "Word Document"),
        "csv": ("📈", "CSV Data"),
        "code": ("💻", "Code Intelligence"),
        "html": ("🌐", "HTML Document"),
        "general": ("🔧", "Cross-File & Pipelines"),
        "mcp": ("📡", "NSE India Data (MCP)"),
    }

    lines = [f"**{store.file_count()} file(s) loaded** — {store.summary()}\n"]
    lines.append(f"**{len(enabled)} tools** ready:\n")

    for cat, tools in by_cat.items():
        icon, label = cat_info.get(cat, ("🔧", cat))
        lines.append(f"{icon} **{label}** ({len(tools)}): {', '.join(tools[:8])}")

    from app.features.chat.tools import detect_financial_document
    fin = detect_financial_document(store)
    if fin["is_financial"]:
        lines.append(f"\n📈 **Financial Document Detected**: financial document (confidence: {fin.get('confidence', 0):.0%})")

    lines.append("\n**Quick actions** — click or type:")
    suggestions = []

    if fin["is_financial"]:
        suggestions.extend([
            "Analyze this document completely",
            "Show BRLMs and key contacts",
            "Extract board of directors and management",
            "Show capital structure and offer details",
            "Extract shareholding pattern",
            "Show financial highlights",
            "Summarize risk factors",
            "Show outstanding litigations",
        ])
    if store.code_files:
        suggestions.extend(["List all classes and their hierarchy",
                           "Run a code review", "Find API endpoints",
                           "Generate UML diagram"])
    if store.html_files and not fin["is_financial"]:
        suggestions.extend(["Extract all tables from HTML",
                           "Convert HTML tables to Excel",
                           "Show board of directors / committees"])
    if store.pdf_indexes:
        suggestions.extend(["Summarize the PDF", "Extract all tables"])
    if store.excel_files:
        suggestions.extend(["Analyze Excel data"])
    if store.excel_files and store.code_files:
        suggestions.append("Map issues from Excel to code")
    if store.file_count() > 1:
        suggestions.append("Summarize everything")

    for s in suggestions[:6]:
        lines.append(f"  → {s}")

    return "\n".join(lines)
