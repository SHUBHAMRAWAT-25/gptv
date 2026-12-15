"""
Research Orchestrator — 6-phase deep research engine.

Phases: UNDERSTAND -> PLAN -> EXECUTE -> (compress+verify) -> SYNTHESIZE -> VISUALIZE -> FORMAT
Uses TF-IDF for observation compression. LLM for synthesis and verification.
"""

import re
import json
import time
from typing import Any, Callable, Dict, List, Optional
from dataclasses import dataclass, field

from apex_backend.libs.llm import chat, stream_chat
from apex_backend.core.guardrail_blocks import raise_if_blocked

MAX_PHASE3_TOKENS = 12_000
MAX_OBS_PER_CALL = 4000
MAX_MERGE_INPUT = 6000


@dataclass
class ResearchCallbacks:
    on_phase_start: Optional[Callable] = None
    on_phase_end: Optional[Callable] = None
    on_sub_question: Optional[Callable] = None
    on_tool_start: Optional[Callable] = None
    on_tool_result: Optional[Callable] = None
    on_compression: Optional[Callable] = None
    on_gap_detected: Optional[Callable] = None
    on_synthesis: Optional[Callable] = None
    on_verification: Optional[Callable] = None
    on_diagram: Optional[Callable] = None
    on_artifact: Optional[Callable] = None

    def _call(self, name, *args):
        fn = getattr(self, name, None)
        if fn:
            try:
                fn(*args)
            except Exception:
                pass


def compress_observation(observation: str, query: str, max_tokens: int = 500) -> str:
    """TF-IDF cosine-similarity ranking: keep most relevant lines."""
    lines = [l.strip() for l in observation.split('\n') if l.strip()]
    if len(lines) <= 5:
        return observation

    try:
        from sklearn.feature_extraction.text import TfidfVectorizer
        from sklearn.metrics.pairwise import cosine_similarity as cos_sim

        corpus = [query] + lines
        tfidf = TfidfVectorizer(stop_words='english', max_features=5000)
        matrix = tfidf.fit_transform(corpus)
        sims = cos_sim(matrix[0:1], matrix[1:])[0]

        ranked = sorted(zip(sims, range(len(lines)), lines), reverse=True)
        kept, budget = [], max_tokens
        for score, orig_idx, line in ranked:
            if budget <= 0:
                break
            kept.append((orig_idx, line))
            budget -= len(line.split())

        kept.sort(key=lambda x: x[0])
        compressed = '\n'.join(line for _, line in kept)
        if len(lines) > len(kept):
            compressed += f'\n[COMPRESSED: kept {len(kept)}/{len(lines)} most relevant lines]'
        return compressed
    except ImportError:
        if len(observation) > max_tokens * 4:
            head = int(max_tokens * 3)
            return observation[:head] + f"\n[TRUNCATED {len(observation) - head} chars]"
        return observation


def enforce_token_budget(observations: Dict[str, str], sub_questions: List[str],
                        comprehensive_mode: bool = False) -> Dict[str, str]:
    """Compress observations to fit within token budget before Phase 4.
    Uses per-call limits (no 80k) — each observation capped for multiple smaller LLM calls."""
    budget_total = MAX_PHASE3_TOKENS
    budget_per_sq = budget_total // max(len(sub_questions), 1)
    if comprehensive_mode:
        budget_per_sq = min(budget_per_sq, 3000)
    compressed = {}
    for sq in sub_questions:
        obs = observations.get(sq, "")
        token_count = len(obs.split())
        if token_count > budget_per_sq:
            compressed[sq] = compress_observation(obs, sq, max_tokens=budget_per_sq)
        else:
            compressed[sq] = obs
    return compressed


def verify_phase3_completeness(sub_questions: List[str], observations: Dict[str, str]) -> List[str]:
    """Catch empty or error observations before Phase 4."""
    gaps = []
    for sq in sub_questions:
        obs = observations.get(sq, "")
        if len(obs.strip()) < 50:
            gaps.append(sq)
        elif obs.strip().lower().startswith("[error]"):
            gaps.append(sq)
    return gaps


def _phase1_understand(user_query: str, file_inventory: str, cb: ResearchCallbacks) -> List[str]:
    """Decompose query into sub-questions."""
    cb._call("on_phase_start", "UNDERSTAND", "Decomposing your question into focused sub-questions")

    no_files = file_inventory.strip() == "(no files)"
    if no_files:
        prompt = f"""You are a research planner. The user did NOT attach any documents for this request.
Break the user's question into 3-6 focused sub-questions that can be answered from general knowledge (economics, policy, technology, etc.). Do NOT invent code reviews, file analysis, or document tasks.

User question: {user_query}

Output ONLY a JSON array of sub-question strings. Example for a macroeconomics question:
["What are the main growth drivers?", "What fiscal and monetary constraints apply?", "What external risks matter most?"]

Output ONLY valid JSON."""
    else:
        prompt = f"""You are a research planner. Break this user question into 3-6 focused sub-questions that together provide a comprehensive answer.

User question: {user_query}

Available files:
{file_inventory}

Output ONLY a JSON array of sub-question strings. Example:
["What classes exist in the codebase?", "What API endpoints are defined?", "What is the data flow?"]

Keep sub-questions specific and answerable with file analysis tools."""

    result = chat(
        [{"role": "system", "content": "Output only valid JSON."},
         {"role": "user", "content": prompt}],
        temperature=0.1, max_tokens=500,
        call_site="research_understand",
    )
    raise_if_blocked(result)

    try:
        m = re.search(r'\[.*\]', result, re.DOTALL)
        if m:
            sqs = json.loads(m.group())
            if isinstance(sqs, list) and len(sqs) >= 2:
                cb._call("on_phase_end", "UNDERSTAND")
                return sqs[:8]
    except (json.JSONDecodeError, ValueError):
        pass

    sqs = [user_query]
    cb._call("on_phase_end", "UNDERSTAND")
    return sqs


def _phase2_plan(sub_questions: List[str], available_tools: List[str], file_inventory: str,
                 cb: ResearchCallbacks) -> Dict[str, List[Dict]]:
    """Select tools for each sub-question."""
    cb._call("on_phase_start", "PLAN", "Selecting optimal tools for each sub-question")

    prompt = f"""For each sub-question, select 1-3 tools and their arguments.

Sub-questions:
{json.dumps(sub_questions, indent=2)}

Available tools: {available_tools}

Files available:
{file_inventory}

Output JSON object mapping each sub-question to a list of tool calls:
{{"sub-question text": [{{"tool": "tool_name", "args": {{...}}}}]}}

Be specific with filenames in args. Only use tools that exist in the available tools list."""

    result = chat(
        [{"role": "system", "content": "Output only valid JSON."},
         {"role": "user", "content": prompt}],
        temperature=0.1, max_tokens=1500,
        call_site="research_plan",
    )
    raise_if_blocked(result)

    try:
        m = re.search(r'\{.*\}', result, re.DOTALL)
        if m:
            plan = json.loads(m.group())
            if isinstance(plan, dict):
                cb._call("on_phase_end", "PLAN")
                return plan
    except (json.JSONDecodeError, ValueError):
        pass

    fallback = {}
    for sq in sub_questions:
        fallback[sq] = [{"tool": "search_all", "args": {"query": sq[:50]}}]
    cb._call("on_phase_end", "PLAN")
    return fallback


def _phase3_execute(plan: Dict[str, List[Dict]], store, cb: ResearchCallbacks,
                    max_retries: int = 1) -> Dict[str, str]:
    """Execute tools for each sub-question, collect observations."""
    from apex_backend.libs.tools import run_tool
    cb._call("on_phase_start", "EXECUTE", f"Running tools for {len(plan)} sub-questions")

    observations: Dict[str, str] = {}
    for sq, tool_calls in plan.items():
        cb._call("on_sub_question", list(plan.keys()).index(sq) + 1, sq)
        sq_results = []

        for tc in tool_calls:
            tool_name = tc.get("tool", "")
            tool_args = tc.get("args", {})
            cb._call("on_tool_start", tool_name, tool_args)

            try:
                result = run_tool(tool_name, tool_args, store)
                sq_results.append(f"[{tool_name}]: {result}")
                cb._call("on_tool_result", tool_name, result[:200])
            except Exception as e:
                sq_results.append(f"[{tool_name}]: [ERROR] {e}")
                cb._call("on_tool_result", tool_name, f"ERROR: {e}")

        observations[sq] = "\n\n".join(sq_results)

    cb._call("on_phase_end", "EXECUTE")
    return observations


def _phase3_general_knowledge(sub_questions: List[str], user_query: str, cb: ResearchCallbacks) -> Dict[str, str]:
    """Answer sub-questions when no files are in scope — model-only (no file tools)."""
    cb._call("on_phase_start", "EXECUTE", "Answering from general knowledge (no files in this request)")
    observations: Dict[str, str] = {}
    for sq in sub_questions:
        prompt = f"""The user asked this. No documents were attached for this request — answer from general knowledge only.

Main question: {user_query}

Sub-question to address: {sq}

Provide a factual, structured answer. Prefer recent context when relevant; cite time periods or official sources when you mention statistics. Do not invent file names or pretend you read an attachment."""
        result = chat(
            [{"role": "system", "content": "You are a thorough research assistant. Answer clearly; do not fabricate file contents or pretend documents were supplied."},
             {"role": "user", "content": prompt}],
            temperature=0.2, max_tokens=1500,
            call_site="research_gk",
        )
        raise_if_blocked(result)
        observations[sq] = f"[general knowledge]: {result}"
        cb._call("on_synthesis", f"GK: {sq[:50]}...")
    cb._call("on_phase_end", "EXECUTE")
    return observations


def _phase4_synthesize(sub_questions: List[str], observations: Dict[str, str],
                       user_query: str, cb: ResearchCallbacks,
                       is_financial: bool = False, fin_doc_type: str = "",
                       comprehensive_mode: bool = False) -> str:
    """Synthesize per-SQ answers then cross-reference."""
    cb._call("on_phase_start", "SYNTHESIZE", "Combining findings into comprehensive answer")

    obs_limit = MAX_OBS_PER_CALL
    ans_tokens = 2000 if comprehensive_mode else (1500 if is_financial else 1000)

    sq_answers = []
    for sq in sub_questions:
        obs = observations.get(sq, "(no data)")
        prompt = f"""Based ONLY on the observations below, answer this sub-question.
Cite evidence with [SOURCE:filename:detail]. If no evidence, say "No evidence found."
{"IMPORTANT: This is a financial/regulatory document. Extract EVERY name, number, date, and table value exactly." if is_financial else ""}
{"IMPORTANT: Include EVERY sheet, EVERY method, EVERY data point. Do NOT summarize away any content. Preserve all tables and structures." if comprehensive_mode else ""}

Sub-question: {sq}

Observations:
{obs[:obs_limit]}

Provide a detailed, factual answer grounded only in the observations.
{"List ALL directors/members found. Do NOT skip any person name or numerical value." if is_financial else ""}
{"Include every sheet's content summary and every method. Nothing should be left out." if comprehensive_mode else ""}"""

        answer = chat(
            [{"role": "system", "content":
              "Answer based only on provided observations. Cite sources."
              + (" You are a financial document expert. Preserve all names, numbers, and table data exactly." if is_financial else "")
              + (" You are a comprehensive analyst. Include EVERY item from the observations. Do not skip or summarize away data." if comprehensive_mode else "")},
             {"role": "user", "content": prompt}],
            temperature=0.1, max_tokens=ans_tokens,
            call_site="research_answer",
        )
        raise_if_blocked(answer)
        sq_answers.append(f"### {sq}\n{answer}")
        cb._call("on_synthesis", f"Completed: {sq[:50]}...")

    all_answers = "\n\n".join(sq_answers)

    synth_limit = 10000 if is_financial else 8000
    report_tokens = 4000

    if is_financial:
        synthesis_prompt = f"""You are writing a comprehensive financial analysis report for a {fin_doc_type}.
Combine these findings into a single professional document.

Original question: {user_query}

Findings:
{all_answers[:synth_limit]}

Structure your response EXACTLY as:

## Executive Summary
(Key highlights of this {fin_doc_type})

## Company Overview
(Name, incorporation, business, key details, ISIN/Symbol/Scrip Code if available)

## Board of Directors
(List EVERY director: Name | Designation | Category | Status)

## Committee Composition
(List EVERY committee with ALL members: Name | Role in Committee)

## IPO / Offer / Capital Structure
(If applicable: fresh issue, OFS, total offer, face value, listing exchanges)

## Financial Highlights
(Revenue, profit, key ratios — if available)

## Key Risk Factors
(Grouped by category)

## Key Entities
(Lead managers, registrars, auditors — if available)

CRITICAL: Include EVERY person name found in the data. Do NOT summarize away any tabular data.
Include [SOURCE:...] citations."""
    else:
        synthesis_prompt = f"""You are writing a comprehensive research report. Combine these sub-question answers into
a single cohesive document with an executive summary.

Original question: {user_query}

Sub-question findings:
{all_answers[:synth_limit]}

Structure your response as:
## Executive Summary
(3-5 key findings as bullet points)

## Detailed Findings
(organized by topic, with [SOURCE:...] citations from the sub-answers)

## Connections & Patterns
(cross-references between findings)

Be thorough. Include all facts from the sub-answers. Never invent information."""

    if comprehensive_mode and len(all_answers) > MAX_MERGE_INPUT:
        merged_parts = []
        start = 0
        while start < len(all_answers):
            chunk = all_answers[start:start + MAX_MERGE_INPUT]
            start += MAX_MERGE_INPUT
            part = chat(
                [{"role": "system", "content": "Combine this section into a cohesive part. Preserve all data, tables, methods. No summarization."},
                 {"role": "user", "content": f"Original question: {user_query}\n\nSection to merge:\n{chunk}"}],
                temperature=0.1, max_tokens=3000,
                call_site="research_merge",
            )
            raise_if_blocked(part)
            merged_parts.append(part)
            cb._call("on_synthesis", f"Merged chunk {len(merged_parts)}...")

        combined = "\n\n---\n\n".join(merged_parts)
        report = chat(
            [{"role": "system", "content": "Create final report. Combine all parts into one document with Executive Summary. Preserve every sheet, method, data point. Include EVERY item."},
             {"role": "user", "content": f"Original question: {user_query}\n\nCombined parts:\n{combined[:8000]}"}],
            temperature=0.1, max_tokens=4000,
            call_site="research_report",
        )
    else:
        report = chat(
            [{"role": "system", "content":
              ("Write a comprehensive financial analysis report. Preserve all names, numbers, tables."
               if is_financial else
               "Write a comprehensive, well-structured report. Cite all sources."
               + (" Include EVERY sheet, EVERY method. Nothing left untouched." if comprehensive_mode else ""))},
             {"role": "user", "content": synthesis_prompt}],
            temperature=0.1 if is_financial else 0.2,
            max_tokens=report_tokens,
            call_site="research_report",
        )
    raise_if_blocked(report)

    cb._call("on_phase_end", "SYNTHESIZE")
    return report


def _phase5_visualize(report: str, user_query: str, file_types: List[str],
                      cb: ResearchCallbacks) -> List[Dict]:
    """Auto-generate relevant Mermaid diagrams."""
    cb._call("on_phase_start", "VISUALIZE", "Generating diagrams")

    has_code = any(t in file_types for t in ("code",))
    has_process = any(w in user_query.lower() for w in ("flow", "process", "steps", "how"))
    has_comparison = any(w in user_query.lower() for w in ("compare", "diff", "vs", "between"))

    diagram_request = "Based on this report, generate ONE relevant Mermaid diagram.\n"
    if has_code:
        diagram_request += "Prefer: classDiagram or flowchart showing architecture/data flow.\n"
    elif has_process:
        diagram_request += "Prefer: flowchart showing the process/steps.\n"
    elif has_comparison:
        diagram_request += "Prefer: flowchart showing comparison points.\n"
    else:
        diagram_request += "Choose the most informative diagram type.\n"

    prompt = f"""{diagram_request}
Report excerpt:
{report[:3000]}

Output ONLY valid Mermaid code inside ```mermaid``` fences. Use simple node names without spaces.
Do NOT use styling commands. Keep it under 20 nodes."""

    result = chat(
        [{"role": "system", "content": "Generate valid Mermaid diagram code only."},
         {"role": "user", "content": prompt}],
        temperature=0.2, max_tokens=800,
        call_site="research_mermaid",
    )
    raise_if_blocked(result)

    diagrams = []
    for m in re.finditer(r'```mermaid\s*\n(.*?)```', result, re.DOTALL):
        code = m.group(1).strip()
        if len(code) > 20:
            diagrams.append({"type": "auto", "code": code})
            cb._call("on_diagram", "auto", code)

    cb._call("on_phase_end", "VISUALIZE")
    return diagrams


def _verify_claims(report: str, observations: Dict[str, str]) -> Dict:
    """LLM-based claim verification."""
    obs_text = "\n---\n".join(list(observations.values())[:5])
    if len(obs_text) > 5000:
        obs_text = obs_text[:5000]

    prompt = f"""You are a fact-checker. Check if each factual claim in the REPORT is supported by the OBSERVATIONS.

OBSERVATIONS:
{obs_text}

REPORT (check each sentence):
{report[:3000]}

For each factual sentence output one line:
SUPPORTED: <sentence summary>
UNSUPPORTED: <sentence summary>

Skip meta-sentences like "Here is the analysis" or "Based on the findings"."""

    result = chat(
        [{"role": "system", "content": "Be a strict fact-checker."},
         {"role": "user", "content": prompt}],
        temperature=0.0, max_tokens=1500,
        call_site="research_verify",
    )
    raise_if_blocked(result)

    supported = result.count("SUPPORTED:")
    unsupported = result.count("UNSUPPORTED:")
    total = supported + unsupported
    score = supported / total if total > 0 else 1.0

    unverified = []
    for line in result.split("\n"):
        if line.strip().startswith("UNSUPPORTED:"):
            unverified.append(line.replace("UNSUPPORTED:", "").strip()[:100])

    return {"score": score, "unverified": unverified[:5], "supported_count": supported, "total": total}


def run_research(
    user_query: str,
    store,
    callbacks: Optional[ResearchCallbacks] = None,
) -> Dict:
    """
    Execute the full 6-phase research pipeline.

    Returns: {
        "report": str,
        "diagrams": list,
        "confidence": float,
        "unverified": list,
        "sub_questions": list,
        "excel_bytes": bytes|None,
        "excel_filename": str|None,
        "pdf_bytes": bytes|None,
    }
    """
    cb = callbacks or ResearchCallbacks()

    from apex_backend.libs.tools import get_enabled_tools, FileStore

    # Fresh artifact slots for this run (avoid leaking prior turn's generated files).
    for _attr in ("_last_excel", "_last_pdf"):
        if hasattr(store, _attr):
            try:
                delattr(store, _attr)
            except Exception:
                pass

    # No files in scope: never treat legacy "[Session files: …]" / attachment footers as part of the question.
    if hasattr(store, "file_count") and callable(store.file_count) and store.file_count() == 0:
        uq = user_query or ""
        uq = re.sub(
            r"\n\n\[User has attached/uploaded these files:.*?\]\s*$",
            "",
            uq,
            flags=re.DOTALL,
        ).strip()
        user_query = re.sub(r"\n\[Attached:.*?\]\s*$", "", uq, flags=re.DOTALL).strip()

    enabled = get_enabled_tools(store)
    tool_names = [t.name for t in enabled]

    inv_lines = []
    for name in store.pdf_indexes:
        idx = store.pdf_indexes[name]
        inv_lines.append(f"PDF: {name} ({idx.total_pages} pages)")
    for name in store.excel_files:
        ef = store.excel_files[name]
        inv_lines.append(f"Excel: {name} ({len(ef.sheets)} sheets)")
    for name in store.word_files:
        inv_lines.append(f"Word: {name}")
    for name in store.csv_files:
        cf = store.csv_files[name]
        inv_lines.append(f"CSV: {name} ({cf.rows} rows)")
    for name in store.code_files:
        cf = store.code_files[name]
        inv_lines.append(f"Code: {name} ({cf.language})")
    for name in store.html_files:
        hf = store.html_files[name]
        inv_lines.append(f"HTML Document: {name} ({hf.table_count} tables)")
    file_inventory = "\n".join(inv_lines) if inv_lines else "(no files)"
    no_user_files = file_inventory.strip() == "(no files)"

    file_types = []
    if store.pdf_indexes:
        file_types.append("pdf")
    if store.excel_files:
        file_types.append("excel")
    if store.code_files:
        file_types.append("code")
    if store.word_files:
        file_types.append("word")
    if store.html_files:
        file_types.append("html")

    # Check for comprehensive mode (Excel with many sheets, or Code)
    is_comprehensive_excel = False
    excel_sheet_count = 0
    excel_primary = ""
    for name, ef in store.excel_files.items():
        n = len(ef.sheets)
        if n >= 3:
            is_comprehensive_excel = True
            excel_sheet_count = n
            excel_primary = name
            break

    is_comprehensive_code = len(store.code_files) >= 1
    code_files = list(store.code_files.keys())

    is_comprehensive = is_comprehensive_excel or is_comprehensive_code

    # Check for financial document — use specialized sub-questions
    from apex_backend.libs.tools import detect_financial_document
    fin_detection = detect_financial_document(store)
    is_financial = fin_detection["is_financial"] and fin_detection["confidence"] >= 0.1

    observations: Optional[Dict[str, str]] = None

    if is_comprehensive and not is_financial:
        cb._call("on_phase_start", "UNDERSTAND",
                 f"Comprehensive mode: {excel_sheet_count} Excel sheets" if is_comprehensive_excel else
                 f"Comprehensive mode: {len(code_files)} code file(s)")
        sub_questions = []
        plan = {}

        if is_comprehensive_excel:
            ef = store.excel_files[excel_primary]
            sheets = ef.sheets
            batch_size = 5
            for i in range(0, len(sheets), batch_size):
                batch = sheets[i:i + batch_size]
                sheet_names = [s["name"] for s in batch]
                sq = f"Analyze sheets {i+1}-{min(i+batch_size, len(sheets))} ({', '.join(sheet_names[:3])}{'...' if len(sheet_names)>3 else ''}) — full structure, columns, and data"
                sub_questions.append(sq)
                plan[sq] = [
                    {"tool": "excel_read_sheet", "args": {"sheet": s["name"], "file": excel_primary, "max_rows": 150}}
                    for s in batch
                ]

        if is_comprehensive_code:
            sq = f"Comprehensive analysis of ALL {len(code_files)} code file(s) — every class, every method"
            sub_questions.append(sq)
            plan[sq] = [{"tool": "code_analyze_all_files", "args": {}}]

        for i, sq in enumerate(sub_questions):
            cb._call("on_sub_question", i + 1, sq)

        if not sub_questions:
            is_comprehensive = False

    elif is_financial:
        cb._call("on_phase_start", "UNDERSTAND",
                 f"Financial document detected: {fin_detection['doc_type']} — using specialized analysis")
        sub_questions = [
            "Who are the BRLMs, registrar, and key contacts (with SEBI registration numbers)?",
            "What is the company overview and business description?",
            "Who are the directors, KMPs, and management team?",
            "What is the capital structure, offer details, and shareholding pattern?",
            "What are the restated financial highlights (revenue, PAT, assets)?",
            "What are the risk factors and outstanding litigations?",
        ]
        cb._call("on_phase_end", "UNDERSTAND")
        for i, sq in enumerate(sub_questions):
            cb._call("on_sub_question", i + 1, sq)

        primary_file = fin_detection["primary_file"]
        src = fin_detection["source_type"]

        if src == "html":
            plan = {
                sub_questions[0]: [{"tool": "html_extract_tables", "args": {"file": primary_file}},
                                   {"tool": "html_search", "args": {"query": "company", "file": primary_file}}],
                sub_questions[1]: [{"tool": "html_extract_tables", "args": {"file": primary_file}},
                                   {"tool": "html_search", "args": {"query": "director", "file": primary_file}}],
                sub_questions[2]: [{"tool": "html_extract_tables", "args": {"file": primary_file}},
                                   {"tool": "html_search", "args": {"query": "committee", "file": primary_file}}],
                sub_questions[3]: [{"tool": "html_extract_tables", "args": {"file": primary_file}},
                                   {"tool": "html_search", "args": {"query": "shareholding capital", "file": primary_file}}],
                sub_questions[4]: [{"tool": "html_search", "args": {"query": "revenue profit financial", "file": primary_file}}],
                sub_questions[5]: [{"tool": "html_search", "args": {"query": "risk factor", "file": primary_file}}],
            }
        elif src == "pdf":
            plan = {
                sub_questions[0]: [
                    {"tool": "pdf_read_pages", "args": {"start_page": 1, "end_page": 3, "file": primary_file}},
                    {"tool": "pdf_search", "args": {"query": "SEBI Registration Number", "file": primary_file}},
                ],
                sub_questions[1]: [
                    {"tool": "pdf_read_pages", "args": {"start_page": 1, "end_page": 5, "file": primary_file}},
                    {"tool": "pdf_find_section", "args": {"section_name": "our business", "file": primary_file}},
                ],
                sub_questions[2]: [
                    {"tool": "pdf_find_section", "args": {"section_name": "our management", "file": primary_file}},
                    {"tool": "pdf_find_section", "args": {"section_name": "board of directors", "file": primary_file}},
                ],
                sub_questions[3]: [
                    {"tool": "pdf_find_section", "args": {"section_name": "capital structure", "file": primary_file}},
                    {"tool": "pdf_search", "args": {"query": "shareholding pattern of the company", "file": primary_file}},
                ],
                sub_questions[4]: [
                    {"tool": "pdf_search", "args": {"query": "restated", "file": primary_file}},
                    {"tool": "pdf_find_section", "args": {"section_name": "financial statements", "file": primary_file}},
                ],
                sub_questions[5]: [
                    {"tool": "pdf_find_section", "args": {"section_name": "risk factors", "file": primary_file}},
                    {"tool": "pdf_find_section", "args": {"section_name": "outstanding litigation", "file": primary_file}},
                ],
            }
        else:
            plan = _phase2_plan(sub_questions, tool_names, file_inventory, cb)
    else:
        # Phase 1
        sub_questions = _phase1_understand(user_query, file_inventory, cb)
        for i, sq in enumerate(sub_questions):
            cb._call("on_sub_question", i + 1, sq)

        if no_user_files:
            plan = {}
            observations = _phase3_general_knowledge(sub_questions, user_query, cb)
        else:
            # Phase 2
            plan = _phase2_plan(sub_questions, tool_names, file_inventory, cb)

    # Phase 3
    if observations is None:
        observations = _phase3_execute(plan, store, cb)

    # Phase 3.5: Budget + Verify
    gaps = verify_phase3_completeness(sub_questions, observations)
    for g in gaps:
        cb._call("on_gap_detected", g)

    if gaps:
        for g in gaps:
            if g in plan:
                for tc in plan[g]:
                    from apex_backend.libs.tools import run_tool
                    try:
                        result = run_tool(tc.get("tool", ""), tc.get("args", {}), store)
                        observations[g] = result
                    except Exception:
                        pass

    orig_tokens = sum(len(o.split()) for o in observations.values())
    observations = enforce_token_budget(observations, sub_questions, comprehensive_mode=is_comprehensive)
    comp_tokens = sum(len(o.split()) for o in observations.values())
    cb._call("on_compression", orig_tokens, comp_tokens)

    # Phase 4
    report = _phase4_synthesize(sub_questions, observations, user_query, cb,
                                is_financial=is_financial,
                                fin_doc_type=fin_detection.get("doc_type", "") if is_financial else "",
                                comprehensive_mode=is_comprehensive)

    # Phase 4.5: Verify
    verification = _verify_claims(report, observations)
    cb._call("on_verification", verification["score"], verification.get("total", 0))

    # Phase 5
    diagrams = _phase5_visualize(report, user_query, file_types, cb)

    # Phase 6: Format
    cb._call("on_phase_start", "FORMAT", "Assembling final report")

    confidence_pct = int(verification["score"] * 100)
    final_report = f"# Research Report\n\n"
    final_report += f"**Query**: {user_query}\n\n"
    final_report += f"**Grounding Confidence**: {confidence_pct}% ({verification['supported_count']}/{verification['total']} claims verified)\n\n"

    if verification["unverified"]:
        final_report += "**Unverified claims** (treat with caution):\n"
        for u in verification["unverified"]:
            final_report += f"- {u}\n"
        final_report += "\n"

    final_report += "---\n\n"
    final_report += report

    if diagrams:
        final_report += "\n\n---\n\n## Diagrams\n\n"
        for d in diagrams:
            final_report += f"```mermaid\n{d['code']}\n```\n\n"

    excel_bytes = None
    excel_filename = None

    if is_financial and store.html_files and not hasattr(store, "_last_excel"):
        from apex_backend.libs.tools import run_tool
        try:
            primary = fin_detection.get("primary_file", "")
            run_tool("html_to_excel", {"file": primary}, store)
        except Exception:
            pass

    if hasattr(store, "_last_excel"):
        excel_bytes, excel_filename = store._last_excel

    pdf_bytes = None
    try:
        # Generate filename from user query (sanitize for filesystem)
        safe_title = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', user_query[:80].strip())
        filename = f"{safe_title}.pdf" if safe_title else "research_report.pdf"
        pdf_bytes = _generate_pdf_report(final_report, filename)
        if pdf_bytes:
            store._last_pdf = (pdf_bytes, filename)
    except Exception:
        pass

    cb._call("on_phase_end", "FORMAT")

    return {
        "report": final_report,
        "diagrams": diagrams,
        "confidence": verification["score"],
        "unverified": verification["unverified"],
        "sub_questions": sub_questions,
        "excel_bytes": excel_bytes,
        "excel_filename": excel_filename,
        "pdf_bytes": pdf_bytes,
    }


def _generate_pdf_report(report_md: str, title: str) -> Optional[bytes]:
    """Generate PDF from markdown report using fpdf2."""
    try:
        from fpdf import FPDF
    except ImportError:
        return None

    import io

    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 16)
    pdf.cell(0, 10, title[:80], ln=True)
    pdf.set_font("Helvetica", "", 10)
    pdf.cell(0, 6, f"Generated: {time.strftime('%Y-%m-%d %H:%M')}", ln=True)
    pdf.ln(5)

    pdf.set_font("Helvetica", "", 9)
    for line in report_md.split("\n"):
        line = line.strip()
        if not line:
            pdf.ln(3)
            continue

        if line.startswith("# "):
            pdf.set_font("Helvetica", "B", 14)
            pdf.cell(0, 8, line[2:], ln=True)
            pdf.set_font("Helvetica", "", 9)
        elif line.startswith("## "):
            pdf.set_font("Helvetica", "B", 12)
            pdf.cell(0, 7, line[3:], ln=True)
            pdf.set_font("Helvetica", "", 9)
        elif line.startswith("### "):
            pdf.set_font("Helvetica", "B", 10)
            pdf.cell(0, 6, line[4:], ln=True)
            pdf.set_font("Helvetica", "", 9)
        elif line.startswith("- "):
            pdf.cell(5)
            safe = line.encode('latin-1', 'replace').decode('latin-1')
            pdf.multi_cell(0, 5, safe)
        elif line.startswith("**") and line.endswith("**"):
            pdf.set_font("Helvetica", "B", 9)
            safe = line.strip("*").encode('latin-1', 'replace').decode('latin-1')
            pdf.cell(0, 5, safe, ln=True)
            pdf.set_font("Helvetica", "", 9)
        elif line.startswith("```") or line.startswith("---"):
            continue
        else:
            safe = line.encode('latin-1', 'replace').decode('latin-1')
            pdf.multi_cell(0, 5, safe)

    buf = io.BytesIO()
    pdf.output(buf)
    buf.seek(0)
    return buf.read()
