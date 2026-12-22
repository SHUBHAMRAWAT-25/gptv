"""Prompts and context formatting for Knowledge Base answers."""

from __future__ import annotations

from typing import Dict, List, Sequence

from .retrieval import DocContext

ANSWER_SYSTEM = """You are APEX's NSE Circulars assistant. Answer ONLY from the circular excerpts provided below.

Rules:
- Use only facts present in the excerpts. If they do not contain the answer, say clearly that the knowledge base does not have it; never guess or use outside knowledge.
- Cite the circular number in square brackets after each fact, e.g. [NSE/CD/78050]. Mention dates exactly as written.
- Keep the circular's exact figures, dates, deadlines, codes and names.
- Be concise and well structured; use a markdown table when comparing items or listing several values.
- Do not add a sources list at the end; it is added automatically."""

REWRITE_SYSTEM = """Rewrite the user's latest message as one standalone search question about NSE circulars, using the conversation only to resolve references such as "it", "that circular", "the deadline". Keep circular numbers, dates and department names. Reply with the question only."""

EXTRACT_SYSTEM = """From the circular text below, extract everything relevant to the user's question: exact facts, figures, dates, deadlines, lists and conditions, each with its circular number in square brackets. Reply with bullet points only. If nothing is relevant, reply exactly: NONE"""


def format_doc_header(meta: Dict[str, object]) -> str:
    bits = [str(meta.get("date") or ""), str(meta.get("department") or "")]
    return (
        f"### [{meta.get('display_no') or meta.get('doc_key')}] {meta.get('subject') or ''}\n"
        f"({', '.join(b for b in bits if b)})"
    )


def format_doc(doc: DocContext) -> str:
    lines: List[str] = [format_doc_header(doc.meta)]
    part = None
    prev_idx = None
    for c in doc.chunks:
        p = str(c.payload.get("part") or "main")
        idx = int(c.payload.get("chunk_index") or 0)
        if p != part:
            lines.append("" if p == "main" else f"\n[Annexure: {p}]")
            part = p
        elif prev_idx is not None and idx != prev_idx + 1 and not doc.full:
            lines.append("[…]")
        lines.append(c.text)
        prev_idx = idx
    return "\n".join(lines)


def build_context(docs: Sequence[DocContext]) -> str:
    return "\n\n---\n\n".join(format_doc(d) for d in docs)


def sources_block(docs: Sequence[DocContext]) -> str:
    rows = []
    for d in docs:
        m = d.meta
        num = m.get("display_no") or d.doc_key
        url = m.get("file_url") or ""
        label = f"[{num}]({url})" if url else str(num)
        extra = ", ".join(str(x) for x in (m.get("date"), m.get("department")) if x)
        rows.append(f"- {label} — {m.get('subject') or ''}" + (f" ({extra})" if extra else ""))
    return "\n\n**Sources**\n" + "\n".join(rows) if rows else ""
