"""
When a chat turn should go to the PDF Summarizer service, and how a stored summary is
handed to the agent for follow-up questions.

Routing rule (agreed design):
  * The "PDF Summary" bubble (hint ``"pdf summary"``) with a PDF attached to this message, OR
  * an explicit summary request typed in the chat input with a PDF attached to this message.
Every other question about a PDF keeps going to the normal agent.
"""

from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Optional

PDF_SUMMARY_HINT = "pdf summary"

# Explicit "summarize this" asks. Kept deliberately specific: questions *about* a document
# ("what is the dividend in this report?") must keep going to the agent.
_SUMMARY_REQUEST_RE = re.compile(
    r"\b("
    r"summari[sz]e|summari[sz]ing|summari[sz]ation|summary|summaries|"
    r"key\s+(?:points|takeaways|highlights)|"
    r"overview|gist|tl;?\s?dr|"
    r"what(?:'s|\s+is)\s+(?:in|inside)\s+(?:this|the|attached|uploaded)\s+(?:pdf|document|file|report)"
    r")\b",
    re.I,
)

# Requests that mention a summary but want something else produced.
_OTHER_OUTPUT_RE = re.compile(
    r"\b(ppt|pptx|powerpoint|presentation|slides?|deck|excel|xlsx|spreadsheet|translate|translation)\b",
    re.I,
)

# Follow-up context limits (keeps the agent prompt within budget).
_CONTEXT_MAX_SUMMARY_CHARS = 12000
_CONTEXT_MAX_FACTS = 150
_CONTEXT_MAX_FACT_CHARS = 9000


def is_pdf_summary_hint(hint: Optional[str]) -> bool:
    return (hint or "").strip().lower() == PDF_SUMMARY_HINT


def is_explicit_summary_request(text: str) -> bool:
    t = (text or "").strip()
    if not t:
        return False
    return bool(_SUMMARY_REQUEST_RE.search(t)) and not _OTHER_OUTPUT_RE.search(t)


def attached_pdf_names(attached_files: Iterable[str], raw_bytes: Dict[str, bytes]) -> List[str]:
    """PDFs attached to *this* message whose original bytes are in the session store."""
    out: List[str] = []
    lower_map = {k.lower(): k for k in raw_bytes}
    for raw in attached_files or []:
        name = str(raw or "").strip()
        if not name.lower().endswith(".pdf"):
            continue
        key = name if name in raw_bytes else lower_map.get(name.lower())
        if key and key not in out:
            out.append(key)
    return out


def wants_pdf_summary(text: str, hint: Optional[str], pdf_names: List[str]) -> bool:
    """True when this turn should be answered by the PDF Summarizer service."""
    if not pdf_names:
        return False
    if is_pdf_summary_hint(hint):
        return True
    return is_explicit_summary_request(text)


def build_followup_context(summaries: Dict[str, Dict[str, Any]], available_files: Iterable[str]) -> str:
    """System-prompt block with stored summaries + verified facts for follow-up questions.

    Only summaries whose PDF is still in the session are included (most recent first).
    """
    available = {str(f) for f in available_files or []}
    entries = [s for name, s in summaries.items() if name in available and s.get("markdown")]
    if not entries:
        return ""
    entries.sort(key=lambda s: s.get("created_at") or 0, reverse=True)

    parts: List[str] = [
        "## Previously generated PDF summaries (verified against the documents)",
        "Use these to answer follow-up questions about the uploaded PDF(s). Facts below were "
        "verified against the PDF text, with page numbers; cite pages when helpful. If the answer "
        "is not covered here, read the PDF with the PDF tools instead of guessing.",
    ]
    summary_budget = _CONTEXT_MAX_SUMMARY_CHARS
    fact_budget = _CONTEXT_MAX_FACT_CHARS
    facts_left = _CONTEXT_MAX_FACTS
    for s in entries:
        if summary_budget <= 0:
            break
        md = str(s.get("markdown") or "")
        if len(md) > summary_budget:
            md = md[:summary_budget] + "\n\n[… summary truncated …]"
        summary_budget -= len(md)
        parts.append(f"### File: {s.get('file_name') or ''} — {s.get('title') or ''}\n\n{md}")

        fact_lines: List[str] = []
        for f in s.get("facts") or []:
            if facts_left <= 0 or fact_budget <= 0:
                break
            if not isinstance(f, dict) or not f.get("text"):
                continue
            line = f"- (page {f.get('page', '?')}) {f.get('text')}"
            fact_budget -= len(line)
            facts_left -= 1
            fact_lines.append(line)
        if fact_lines:
            parts.append("Verified facts:\n" + "\n".join(fact_lines))
    return "\n\n".join(parts)
