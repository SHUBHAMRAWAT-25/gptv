"""
Knowledge Base chat turn: rewrite (follow-ups only) → retrieve → answer + citations.

Called from ``chat/agent_thread.py`` only when the Knowledge Base item is selected and the flag
is on. One streamed answer per question (no ReAct loop); one extra short LLM call rewrites
follow-ups into a standalone question. Uses the existing LLM client (``LLM_*`` keys).
Never logs the question text.
"""

from __future__ import annotations

import logging
import re
from typing import Callable, Dict, List, Optional

from apex_backend.libs.llm import client as llm

from .config import KnowledgeBaseSettings, get_knowledge_base_settings
from .prompts import ANSWER_SYSTEM, EXTRACT_SYSTEM, REWRITE_SYSTEM, build_context, format_doc, sources_block
from .retrieval import DocContext, RetrievalResult, Retriever, parse_iso
from .store.qdrant_store import KnowledgeStore

logger = logging.getLogger(__name__)

NOT_FOUND = (
    "I couldn't find anything about that in the NSE circulars knowledge base. "
    "Try naming the circular number (e.g. NSE/CD/78050), a date, or the department."
)
UNAVAILABLE = "The NSE circulars knowledge base is unavailable right now. Please try again in a few minutes."

_FOLLOWUP_RE = re.compile(
    r"\b(it|its|this|that|these|those|them|they|above|previous|same|the circular|the deadline|the date|"
    r"what about|and for|also)\b",
    re.I,
)
_HISTORY_TURNS = 6


def _needs_rewrite(question: str, history: List[Dict[str, str]]) -> bool:
    return bool(history) and (len(question.split()) <= 12 or bool(_FOLLOWUP_RE.search(question)))


def _rewrite(question: str, history: List[Dict[str, str]]) -> str:
    convo = "\n".join(
        f"{h.get('role', 'user')}: {str(h.get('content') or '')[:800]}" for h in history[-_HISTORY_TURNS:]
    )
    out = llm.chat(
        [
            {"role": "system", "content": REWRITE_SYSTEM},
            {"role": "user", "content": f"Conversation:\n{convo}\n\nLatest message: {question}"},
        ],
        temperature=0.0,
        max_tokens=150,
        call_site="knowledge_base_rewrite",
    )
    text = (out or "").strip().strip('"')
    if not text or text.startswith("[ERROR]") or len(text) > 500:
        return question
    return text


def _cited(answer: str, docs: List[DocContext]) -> List[DocContext]:
    """Circulars the answer actually cites; all retrieved ones if it cites none."""
    text = answer.upper()
    cited = [d for d in docs if str(d.meta.get("display_no") or d.doc_key).upper() in text]
    return cited or list(docs)


def _listing_answer(res: RetrievalResult) -> str:
    rows = res.listing
    scope = []
    if res.date_range:
        a, b = res.date_range
        scope.append(a.strftime("%d %b %Y") if a == b else f"{a:%d %b %Y} – {b:%d %b %Y}")
    if res.departments:
        scope.append(", ".join(res.departments))
    where = f" ({'; '.join(scope)})" if scope else ""
    if not rows:
        return f"No circulars found in the knowledge base{where}."
    lines = [
        f"Found {len(rows)} circular{'s' if len(rows) != 1 else ''}{where}:",
        "",
        "| Circular | Date | Department | Subject |",
        "|---|---|---|---|",
    ]
    for r in rows:
        p = r.payload
        num = p.get("display_no") or p.get("doc_key")
        link = f"[{num}]({p.get('file_url')})" if p.get("file_url") else str(num)
        d = parse_iso(str(p.get("date") or ""))
        subj = str(p.get("subject") or "").replace("|", "/")
        lines.append(f"| {link} | {d:%d %b %Y} | {p.get('department') or ''} | {subj} |" if d else
                     f"| {link} |  | {p.get('department') or ''} | {subj} |")
    if len(rows) >= 50:
        lines.append("\nShowing the 50 most recent; narrow the date or department to see others.")
    return "\n".join(lines)


def _staged_context(question: str, docs: List[DocContext], budget: int, on_phase) -> str:
    """Full circulars longer than the budget: extract what's relevant part by part, then answer."""
    pieces: List[str] = []
    for d in docs:
        text = format_doc(d)
        for start in range(0, len(text), budget):
            pieces.append(text[start : start + budget])
    notes: List[str] = []
    for i, piece in enumerate(pieces, 1):
        on_phase(f"Reading the full circular ({i}/{len(pieces)})…")
        out = llm.chat(
            [
                {"role": "system", "content": EXTRACT_SYSTEM},
                {"role": "user", "content": f"Question: {question}\n\nCircular text:\n{piece}"},
            ],
            temperature=0.0,
            max_tokens=900,
            call_site="knowledge_base_extract",
        )
        out = (out or "").strip()
        if out and out.upper() != "NONE" and not out.startswith("[ERROR]"):
            notes.append(out)
    header = "\n".join(f"{d.meta.get('display_no')}: {d.meta.get('subject')} ({d.meta.get('date')})" for d in docs)
    return f"Circulars read in full:\n{header}\n\nRelevant extracts:\n" + ("\n\n".join(notes) or "(nothing relevant found)")


def run_chat_turn(
    question: str,
    history: Optional[List[Dict[str, str]]] = None,
    on_token: Optional[Callable[[str], None]] = None,
    on_phase: Optional[Callable[[str], None]] = None,
    settings: Optional[KnowledgeBaseSettings] = None,
    retriever: Optional[Retriever] = None,
) -> Dict[str, object]:
    settings = settings or get_knowledge_base_settings()
    history = history or []
    emit = on_token or (lambda _t: None)
    phase = on_phase or (lambda _m: None)

    mode = "none"
    sources: List[DocContext] = []
    try:
        phase("Searching the NSE circulars knowledge base…")
        standalone = question
        if _needs_rewrite(question, history):
            standalone = _rewrite(question, history)
        retriever = retriever or Retriever(settings, KnowledgeStore(settings))
        res = retriever.retrieve(standalone)
        mode = res.mode

        if res.mode == "listing":
            answer = _listing_answer(res)
            emit(answer)
        elif res.mode == "none" or not res.docs:
            answer = NOT_FOUND
            emit(answer)
        else:
            sources = res.docs
            ctx = build_context(res.docs)
            if len(ctx) > settings.max_context_chars:
                ctx = _staged_context(standalone, res.docs, settings.max_context_chars, phase)
            phase("Writing the answer from the circulars…")
            messages = [{"role": "system", "content": ANSWER_SYSTEM}]
            messages += [
                {"role": h.get("role", "user"), "content": str(h.get("content") or "")[:2000]}
                for h in history[-_HISTORY_TURNS:]
                if h.get("role") in ("user", "assistant")
            ]
            messages.append(
                {"role": "user", "content": f"Circular excerpts:\n\n{ctx}\n\n---\n\nQuestion: {standalone}"}
            )
            answer = llm.stream_chat(
                messages,
                temperature=0.1,
                max_tokens=settings.max_answer_tokens,
                on_token=emit,
                call_site="knowledge_base_answer",
            ) or ""
            if not answer.startswith("[ERROR]"):
                sources = _cited(answer, res.docs)
                tail = sources_block(sources)
                emit(tail)
                answer += tail
    except Exception as exc:
        logger.warning("[knowledge_base] turn failed: %s", type(exc).__name__, exc_info=True)
        answer = UNAVAILABLE
        emit(answer)
        mode = "error"

    logger.info("[knowledge_base] turn mode=%s sources=%s", mode, len(sources))
    return {
        "answer": answer,
        "tool_calls": [{"tool": "knowledge_base_search", "args": {"mode": mode, "sources": len(sources)}}],
        "confidence": 1.0 if sources or mode == "listing" else 0.0,
        "confidence_label": "Grounded in NSE circulars" if sources or mode == "listing" else "Unverified",
        "unverified": [],
        "followup_questions": [],
        "excel_bytes": None,
        "excel_filename": None,
        "pdf_bytes": None,
        "thinking_steps": [],
        "reflections": [],
        "knowledge_base": {
            "mode": mode,
            "sources": [
                {
                    "circular": d.meta.get("display_no") or d.doc_key,
                    "date": d.meta.get("date"),
                    "department": d.meta.get("department"),
                    "subject": d.meta.get("subject"),
                    "url": d.meta.get("file_url"),
                }
                for d in sources
            ],
        },
    }
