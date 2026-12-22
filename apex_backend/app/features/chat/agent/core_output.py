"""Agent output handling: observation compression, parsing the model output, cleaning the answer for the UI, file artifacts.

Moved out of core.py unchanged; core.py re-imports every name here.
"""

import json
import os
import re
from typing import List, Dict


PIPELINE_TOOLS = {
    "financial_document_analysis", "code_review_pipeline", "test_case_generator",
    "cross_file_impact_analysis", "excel_issue_mapper", "summarize_everything",
    "generate_pdf_report", "pdf_summarize_document",
    "excel_analyze_all_sheets",  # Returns full report — passthrough for detailed output
    "bhavcopy_query",  # Complete tabular report — return directly; avoids slow 2nd LLM turn
    "diff_files",  # PDF pair diff can be huge; return report directly after tool
}


def _compress_observation(obs: str, query: str, tool_name: str = "") -> str:
    """Compress large observations using TF-IDF relevance ranking.
    Pipeline tools get much higher limits since they return complete reports.
    excel_analyze_all_sheets and excel_read_sheet get high limits for full data passthrough.
    """
    rich_output_tools = PIPELINE_TOOLS | {"excel_read_sheet", "excel_pdf_find_terms"}
    if tool_name in rich_output_tools:
        if len(obs) <= 20000:
            return obs
        return obs[:18000] + f"\n\n[TRUNCATED {len(obs)-18000} chars — full report above]\n"

    if len(obs) <= 8000:
        return obs
    try:
        from app.features.research.orchestrator import compress_observation
        return compress_observation(obs, query, max_tokens=2500)
    except ImportError:
        head = int(7000 * 0.8)
        tail = int(7000 * 0.1)
        return obs[:head] + f"\n\n[TRUNCATED {len(obs)-head-tail} chars]\n\n" + obs[-tail:]


def sanitize_answer_for_ui(text: str) -> str:
    """Remove ReAct scaffolding and fix common markdown glitches before showing the user."""
    if not text or not text.strip():
        return text
    t = text.strip()
    # Prefer explicit Final Answer section
    fa = re.search(r"Final Answer:\s*(.+)", t, re.DOTALL | re.IGNORECASE)
    if fa:
        t = fa.group(1).strip()
    else:
        # Only if the model pasted a full ReAct trace at the start (avoid touching tool-only output)
        if t.startswith("Thought:"):
            t = re.sub(
                r"^Thought:\s*[\s\S]*?^Action:\s*[\s\S]*?^Observation:\s*[\s\S]*?(?=\[SOURCE:|\n##\s|##\s)",
                "",
                t,
                count=1,
                flags=re.MULTILINE,
            ).strip()

    # FIX: Remove MCP tool Thought/Action lines that appear inline in the answer
    # These are added by the system prompt for MCP tool usage (NSE queries)
    # Pattern: "Thought: ... Action: {\"tool\": \"...\", \"args\": {...}}"
    t = re.sub(
        r"Thought:\s*[\s\S]*?Action:\s*\{\"tool\"\s*:\s*\"[^\"]+\"\s*,\s*\"args\"\s*:\s*\{[^\}]*\}\}",
        "",
        t,
        flags=re.IGNORECASE
    )
    # Also remove standalone Action lines with tool calls
    t = re.sub(
        r"Action:\s*\{\"tool\"\s*:\s*\"[^\"]+\"\s*,\s*\"args\"\s*:\s*\{[^\}]*\}\}",
        "",
        t,
        flags=re.IGNORECASE
    )

    # FIX 4.4 — Remove leaked ReAct scaffolding lines.
    # IMPORTANT: The regex must match the ENTIRE stripped line to be a ReAct keyword,
    # not merely a line that starts with those words in user-visible prose.
    # We require the pattern to be followed immediately by ': ' (colon-space) so that
    # "Action taken by the board..." is NOT stripped — only bare "Action: {json}" lines are.
    drop_line = re.compile(
        # Strict ReAct scaffolding: keyword immediately followed by colon then content
        r"^(?:Thought|Action|Observation)\s*:.+"
        r"|^Action\s+results\s*:?\s*.+"
        r"|^Let me run\s+(?:the\s+)?(?:tool|pdf_|excel_|code_|html_)\S+.*"
        r"|^I will use\s+(?:the\s+)?(?:tool|pdf_|excel_|code_|html_)\S+.*"
        r"|^To find\b.+\b(?:I will use|will call|pdf_|excel_)\b.*"
        r"|^Tool calls?\s*:?\s*(?:pdf_|excel_|html_|code_)\S+.*"
        r"|^Args\s*:\s*\{.+\}\s*$",
        re.IGNORECASE,
    )
    kept: List[str] = []
    for line in t.splitlines():
        stripped = line.strip()
        if drop_line.match(stripped):
            continue
        # Drop standalone tool-invocation lines (tool_name followed directly by [ or {)
        if re.match(
            r"^\s*(?:Action:\s*)?(?:pdf_|excel_|html_|code_)[a-z_]+\s*[\[{].*$",
            line,
            re.I,
        ):
            continue
        kept.append(line)
    t = "\n".join(kept)

    # Remove inline "Action: tool ..." fragments anywhere in paragraph
    t = re.sub(r"(?is)\bAction:\s*\{[^\n}]+\}\s*", "", t)
    t = re.sub(r"(?is)\bAction:\s*[A-Za-z_][A-Za-z0-9_]*\s*(?:Args?:\s*)?\{[^\n}]+\}\s*", "", t)
    t = re.sub(r"(?is)\bAction:\s*[A-Za-z_][A-Za-z0-9_]*\b", "", t)

    # Drop coaching phrases like "The final answer is:" (keep the content after it)
    t = re.sub(r"(?is)\s*(?:The\s+)?[Ff]inal\s+[Aa]nswer\s+is\s*:\s*", "\n\n", t)
    # Remove redundant "various pages" filler often added when pages were omitted
    t = re.sub(
        r"(?is)\n+\s*These\s+(?:\w+\s+)?(?:numbers|values)\s+are\s+found\s+on\s+various\s+pages\s+of\s+the\s+PDF[^\n]*\n*",
        "\n",
        t,
    )

    # Regex / ID answers: strip hedging, tool branding, and "waiting" placeholders
    t = re.sub(r"(?i)\bwaiting\s+for\s+the\s+tool\s+output\.?\s*", "", t)
    t = re.sub(r"(?im)^.*\bThe\s+pdf_\w+\s+tool\s+found\b.*$\n?", "", t)
    t = re.sub(
        r"(?is)\bPlease\s+note\s+that\s+the\s+actual\s+(?:PAN|DIN|CIN|GSTIN)?\s*(?:numbers?\s+|IDs?\s+)?may\s+be\s+different[^.]*\.?",
        "",
        t,
    )
    t = re.sub(
        r"(?is)\bfor\s+illustration\s+only\b[^.]*\.?",
        "",
        t,
    )
    t = re.sub(
        r"(?is)\b(?:these\s+)?results\s+are\s+based\s+on\s+the\s+tool'?s?\s+output\b[^.]*\.?",
        "",
        t,
    )
    t = re.sub(r"(?is)\n*If\s+you\s+need\s+more\s+information[^.]{0,200}\.\s*$", "", t)
    # Friendlier citation line instead of raw tool:file:pattern
    t = re.sub(
        r"(?im)^\s*pdf_regex_search:([^\s:]+\.(?:pdf|PDF)):([A-Z0-9_]+)\s*$",
        r"**Source:** \1 (pattern: \2)",
        t,
    )
    t = re.sub(
        r"\bpdf_regex_search:([^\s:]+\.(?:pdf|PDF)):([A-Z0-9_]+)\b",
        r"PDF \1 (\2)",
        t,
    )

    # Remove LLM-generated filler sections that pad summaries with no value
    t = re.sub(
        r"(?ism)\n+##?\s*(?:Future\s+Actions?|Recommendation|Conclusion)\s*\n+"
        r"(?:.*?(?:use\s+(?:pdf_|excel_|financial_|code_)[a-z_]+|call\s+(?:another|the)\s+tool)[^\n]*\n?)+",
        "\n",
        t,
    )
    t = re.sub(
        r"(?im)^.*\bTo gain\s+further\s+insights?\b.*$\n?",
        "",
        t,
    )
    t = re.sub(
        r"(?im)^.*\b(?:it would be|it is)\s+(?:necessary|recommended)\s+to\s+(?:call|use)\s+(?:another|the|pdf_|excel_)\b.*$\n?",
        "",
        t,
    )

    # Unstick markdown headers jammed against SOURCE tags, e.g. ]## Introduction
    t = re.sub(r"\]\s*##\s*", "]\n\n## ", t)
    t = re.sub(r"\]\s*###\s*", "]\n\n### ", t)
    t = re.sub(r"\n{3,}", "\n\n", t)
    return t.strip()


def parse_agent_output(text: str) -> Dict:
    """Parse LLM output to extract Thought, Action, Reflection, or Final Answer."""
    final_match = re.search(r'Final Answer:\s*(.+)', text, re.DOTALL)
    if final_match:
        return {"type": "final_answer", "answer": final_match.group(1).strip()}

    action_match = re.search(r'Action:\s*(\{.*?\})', text, re.DOTALL)
    if action_match:
        try:
            action_json = json.loads(action_match.group(1))
            return {"type": "action", "tool": action_json.get("tool", ""),
                    "args": action_json.get("args", {})}
        except json.JSONDecodeError:
            tool_match = re.search(r'"tool"\s*:\s*"(\w+)"', text)
            args_match = re.search(r'"args"\s*:\s*(\{[^\}]*\})', text)
            if tool_match:
                args = {}
                if args_match:
                    try:
                        args = json.loads(args_match.group(1))
                    except json.JSONDecodeError:
                        pass
                return {"type": "action", "tool": tool_match.group(1), "args": args}

    # Accept plain ReAct action syntax too, e.g.:
    #   Action: list_files
    #   Action: pdf_get_toc {"file":"x.pdf"}
    # Some models drift into this style; treat it as a valid tool call instead of
    # leaking "Action: ..." text to end users.
    plain_action = re.search(
        r'Action:\s*([A-Za-z_][A-Za-z0-9_]*)\s*(\{[^\n]*\})?',
        text,
    )
    if plain_action:
        tool_name = plain_action.group(1)
        args = {}
        raw_args = (plain_action.group(2) or "").strip()
        if raw_args:
            try:
                args = json.loads(raw_args)
            except json.JSONDecodeError:
                args = {}
        return {"type": "action", "tool": tool_name, "args": args}

    thought_match = re.search(r'Thought:\s*(.+?)(?=Action:|Final Answer:|Reflection:|$)', text, re.DOTALL)
    if thought_match:
        return {"type": "thought_only", "thought": thought_match.group(1).strip()}

    if len(text.strip()) > 50:
        return {"type": "final_answer", "answer": text.strip()}

    return {"type": "thought_only", "thought": text.strip()}


# When verification flags many unsupported claims, rewrite once using only Observation text
GROUNDING_REPAIR_THRESHOLD = float(os.environ.get("APEX_GROUNDING_REPAIR_THRESHOLD", "0.78"))


def _check_excel_markers(answer: str, store, excel_result: Dict):
    if "[EXCEL_GENERATE]" in answer:
        try:
            from app.shared.parsers.file_parsers import parse_excel_generate_block, generate_excel, generate_excel_from_raw_block
            sheets_data = parse_excel_generate_block(answer)
            if sheets_data:
                eb, ef = generate_excel(sheets_data, "generated.xlsx")
                excel_result["bytes"] = eb
                excel_result["filename"] = ef
            else:
                eb, ef = generate_excel_from_raw_block(answer, "generated.xlsx")
                if eb:
                    excel_result["bytes"] = eb
                    excel_result["filename"] = ef
        except Exception:
            pass
    if hasattr(store, "_last_excel") and not excel_result.get("bytes"):
        eb, ef = store._last_excel
        excel_result["bytes"] = eb
        excel_result["filename"] = ef


def _check_pdf_store(store, pdf_result: Dict):
    if hasattr(store, "_last_pdf") and not pdf_result.get("bytes"):
        pb, pf = store._last_pdf
        pdf_result["bytes"] = pb
        pdf_result["filename"] = pf


def _finalize_store_artifacts(excel_result: Dict, pdf_result: Dict, store) -> None:
    """Merge store._last_excel / _last_pdf into result dicts; consume so the next turn cannot reuse."""
    if not excel_result.get("bytes") and getattr(store, "_last_excel", None):
        try:
            eb, ef = store._last_excel
            if eb:
                excel_result["bytes"] = eb
                excel_result["filename"] = ef
        except Exception:
            pass
    if not pdf_result.get("bytes") and getattr(store, "_last_pdf", None):
        try:
            pb, pf = store._last_pdf
            if pb:
                pdf_result["bytes"] = pb
                pdf_result["filename"] = pf
        except Exception:
            pass
    for _attr in ("_last_excel", "_last_pdf"):
        if hasattr(store, _attr):
            try:
                delattr(store, _attr)
            except Exception:
                pass
