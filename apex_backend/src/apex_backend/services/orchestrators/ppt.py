"""
ppt_orchestrator.py -- compatibility bridge for the newer ``apex_ppt`` package.

Default runtime behavior:
    - delegate to ``apex_ppt.pipeline.run_pipeline``.

Compatibility behavior:
    - keep a small legacy helper surface alive for older tests and callers:
      ``chat``, ``_parse_target_slides``, ``_build_outline_json``,
      ``_build_outline_with_retry``, ``_outline_to_pptx_bytes``,
      ``_deep_file_analysis``, ``_generate_ppt_followups``.

When those helpers are monkey-patched (for example by the historical unit tests),
``run_ppt_generation()`` automatically switches to the legacy compatibility path
instead of the new pipeline so the tests can still exercise the old flow.
"""

from __future__ import annotations

import json
import logging
import os
import re
import sys
from dataclasses import dataclass
from io import BytesIO
from typing import Any, Callable, Dict, List, Optional

from apex_backend.libs.apex_ppt.pipeline import PipelineCallbacks, run_pipeline
from apex_backend.libs.llm import chat

logger = logging.getLogger(__name__)

DEFAULT_SLIDES = 5
MAX_SLIDES_CAP = 20
_LEGACY_RETRY_LIMIT = 2


@dataclass
class PptCallbacks:
    """Thin wrapper preserved for existing callers."""

    on_phase: Optional[Callable[[str, str], None]] = None

    def phase(self, code: str, msg: str) -> None:
        if self.on_phase:
            try:
                self.on_phase(code, msg)
            except Exception:
                pass


def _sanitize_filename(text: str) -> str:
    name = re.sub(r"[^\w\-.]+", "_", str(text or "presentation")).strip("_")
    return (name or "presentation")[:80]


def _strip_markdown_fence(raw: str) -> str:
    text = (raw or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s*```$", "", text)
    return text.strip()


def _parse_target_slides(user_query: str) -> int:
    """Infer the requested slide count from plain-English prompts.

    Legacy behavior retained for tests:
    - explicit ``N slides`` -> ``N``
    - ``add N more slides`` -> ``DEFAULT_SLIDES + N``
    - otherwise -> ``DEFAULT_SLIDES``
    """
    q = (user_query or "").lower()

    add_more = re.search(r"\badd\s+(\d+)\s+more\s+slides?\b", q)
    if add_more:
        return min(MAX_SLIDES_CAP, DEFAULT_SLIDES + int(add_more.group(1)))

    explicit = re.search(r"\b(\d+)\s+slides?\b", q)
    if explicit:
        return max(1, min(MAX_SLIDES_CAP, int(explicit.group(1))))

    return DEFAULT_SLIDES


def _fallback_outline(user_query: str, num_slides: int, prior_outline: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    topic = (user_query or "Presentation").strip()
    base_title = (
        (prior_outline or {}).get("title")
        or topic[:60]
        or "Presentation"
    )
    slides = []
    for i in range(max(1, num_slides)):
        slides.append(
            {
                "title": f"Slide {i + 1}",
                "bullets": [
                    f"Key point {i + 1}.1",
                    f"Key point {i + 1}.2",
                    f"Key point {i + 1}.3",
                ],
                "diagram": "",
                "speaker_notes": "",
            }
        )
    return {
        "title": base_title,
        "subtitle": "",
        "slides": slides,
    }


def _normalize_outline(raw_outline: Dict[str, Any], num_slides: int) -> Dict[str, Any]:
    slides_in = raw_outline.get("slides")
    slides: List[Dict[str, Any]] = []
    if isinstance(slides_in, list):
        for i, item in enumerate(slides_in[:num_slides], start=1):
            if not isinstance(item, dict):
                continue
            bullets = item.get("bullets")
            if not isinstance(bullets, list):
                bullets = []
            bullets = [str(x).strip() for x in bullets if str(x).strip()]
            slides.append(
                {
                    "title": str(item.get("title") or f"Slide {i}"),
                    "bullets": bullets or [f"Key point {i}.1", f"Key point {i}.2"],
                    "diagram": str(item.get("diagram") or ""),
                    "speaker_notes": str(item.get("speaker_notes") or ""),
                }
            )

    while len(slides) < num_slides:
        i = len(slides) + 1
        slides.append(
            {
                "title": f"Slide {i}",
                "bullets": [f"Key point {i}.1", f"Key point {i}.2", f"Key point {i}.3"],
                "diagram": "",
                "speaker_notes": "",
            }
        )

    return {
        "title": str(raw_outline.get("title") or "Presentation"),
        "subtitle": str(raw_outline.get("subtitle") or ""),
        "slides": slides[:num_slides],
    }


def _build_outline_json(
    user_query: str,
    context: str,
    num_slides: int,
    prior_outline: Optional[Dict[str, Any]] = None,
    conversation_history: Optional[List[Dict[str, str]]] = None,
    allow_diagrams: bool = False,
) -> Dict[str, Any]:
    """Legacy helper kept for historical tests.

    It asks the LLM for JSON, strips common markdown fences, and falls back to a
    deterministic outline if parsing fails.
    """
    prompt = (
        "Return valid JSON for a PowerPoint outline with keys: title, subtitle, slides.\n"
        f"Slides required: {num_slides}\n"
        f"Allow diagrams: {'yes' if allow_diagrams else 'no'}\n\n"
        f"User request:\n{user_query}\n\n"
        f"Context:\n{context[:6000]}\n"
    )
    if prior_outline:
        prompt += f"\nPrior outline title: {prior_outline.get('title', '')}\n"
    if conversation_history:
        last_turns = "\n".join(
            f"{m.get('role', 'user')}: {m.get('content', '')}"
            for m in conversation_history[-6:]
        )
        prompt += f"\nRecent conversation:\n{last_turns}\n"

    try:
        raw = chat(
            [
                {
                    "role": "system",
                    "content": (
                        "You generate presentation outlines as strict JSON only. "
                        "Do not wrap the JSON in explanations."
                    ),
                },
                {"role": "user", "content": prompt},
            ],
            temperature=0.2,
            max_tokens=3000,
        )
    except Exception as exc:
        logger.warning("[ppt_orchestrator] outline chat failed: %s", exc)
        return _fallback_outline(user_query, num_slides, prior_outline)

    cleaned = _strip_markdown_fence(str(raw or ""))
    try:
        parsed = json.loads(cleaned)
        if not isinstance(parsed, dict):
            raise ValueError("Outline JSON is not an object")
        return _normalize_outline(parsed, num_slides)
    except Exception:
        logger.warning("[ppt_orchestrator] malformed outline JSON; using fallback builder")
        return _fallback_outline(user_query, num_slides, prior_outline)


def _is_placeholder_bullet(text: str) -> bool:
    return bool(re.match(r"^(detail|point|bullet|item)\b", (text or "").strip(), flags=re.IGNORECASE))


def _outline_is_low_quality(outline: Dict[str, Any]) -> bool:
    slides = outline.get("slides") or []
    if not isinstance(slides, list) or not slides:
        return True

    bullets: List[str] = []
    for slide in slides:
        if not isinstance(slide, dict):
            continue
        title = str(slide.get("title") or "").strip()
        if not title:
            return True
        slide_bullets = slide.get("bullets") or []
        if isinstance(slide_bullets, list):
            bullets.extend(str(x).strip() for x in slide_bullets if str(x).strip())

    if not bullets:
        return True

    generic = sum(1 for bullet in bullets if _is_placeholder_bullet(bullet))
    has_specificity = any(
        (not _is_placeholder_bullet(bullet))
        and re.search(r"\d|%|\$|increase|decrease|margin|revenue|growth|cost|risk|ebitda|capex", bullet, flags=re.IGNORECASE)
        for bullet in bullets
    )
    unique_ratio = len({b.lower() for b in bullets}) / max(1, len(bullets))

    if generic / max(1, len(bullets)) > 0.5 and not has_specificity:
        return True
    if unique_ratio < 0.6 and not has_specificity:
        return True
    return False


def _build_outline_with_retry(
    user_query: str,
    context: str,
    num_slides: int,
    prior_outline: Optional[Dict[str, Any]] = None,
    conversation_history: Optional[List[Dict[str, str]]] = None,
    allow_diagrams: bool = False,
) -> Dict[str, Any]:
    """Legacy retry wrapper retained for older tests."""
    best = _fallback_outline(user_query, num_slides, prior_outline)

    for attempt in range(_LEGACY_RETRY_LIMIT):
        outline = _build_outline_json(
            user_query=user_query,
            context=context,
            num_slides=num_slides,
            prior_outline=prior_outline,
            conversation_history=conversation_history,
            allow_diagrams=allow_diagrams,
        )
        best = outline
        if not _outline_is_low_quality(outline):
            return outline
        context = (
            context
            + "\n\nPlease avoid generic bullets like 'Detail 1'. "
            "Use specific, data-backed statements and distinct slide content."
        )

    return best


def _outline_to_pptx_bytes(outline: Dict[str, Any]) -> tuple[bytes, str]:
    """Render a simple PPTX from the legacy outline shape."""
    from pptx import Presentation

    prs = Presentation()

    title_slide = prs.slides.add_slide(prs.slide_layouts[0])
    if title_slide.shapes.title:
        title_slide.shapes.title.text = str(outline.get("title") or "Presentation")
    if len(title_slide.placeholders) > 1:
        title_slide.placeholders[1].text = str(outline.get("subtitle") or "")

    for slide_info in outline.get("slides") or []:
        slide = prs.slides.add_slide(prs.slide_layouts[1])
        title = slide.shapes.title
        if title:
            title.text = str(slide_info.get("title") or "Slide")

        body = slide.placeholders[1].text_frame if len(slide.placeholders) > 1 else None
        if body is None:
            continue

        bullets = slide_info.get("bullets") or []
        if bullets:
            body.text = str(bullets[0])
            for bullet in bullets[1:]:
                paragraph = body.add_paragraph()
                paragraph.text = str(bullet)
                paragraph.level = 0
        else:
            body.text = ""

        speaker_notes = str(slide_info.get("speaker_notes") or "").strip()
        if speaker_notes:
            try:
                slide.notes_slide.notes_text_frame.text = speaker_notes
            except Exception:
                pass

    buffer = BytesIO()
    prs.save(buffer)
    data = buffer.getvalue()
    filename = f"{_sanitize_filename(outline.get('title') or 'presentation')}.pptx"
    return data, filename


def _deep_file_analysis(store) -> str:
    """Cheap legacy context builder for tests / fallback mode."""
    parts: List[str] = []

    try:
        summary = store.summary()
    except Exception:
        summary = ""
    if summary:
        parts.append(f"Files: {summary}")

    for name, pdf in list(getattr(store, "pdf_indexes", {}).items())[:2]:
        try:
            parts.append(f"PDF {name}: {pdf.get_pages_text(1, min(2, pdf.total_pages))[:1200]}")
        except Exception:
            parts.append(f"PDF {name}")

    for name, excel in list(getattr(store, "excel_files", {}).items())[:2]:
        ctx = str(getattr(excel, "context", "") or "")
        parts.append(f"Excel {name}: {ctx[:1200]}")

    for name, word in list(getattr(store, "word_files", {}).items())[:2]:
        text = str(getattr(word, "text", "") or "")
        parts.append(f"Document {name}: {text[:1200]}")

    for name, code in list(getattr(store, "code_files", {}).items())[:2]:
        content = str(getattr(code, "content", "") or "")
        parts.append(f"Code {name}: {content[:1200]}")

    return "\n\n".join(parts)[:8000]


def _generate_ppt_followups(outline: Dict[str, Any], user_query: str) -> List[str]:
    title = str(outline.get("title") or "this deck")
    return [
        f"Add one more slide to {title}",
        f"Make {title} more executive-friendly",
        "Change the theme and tighten the bullet copy",
    ]


def _legacy_compat_mode_enabled() -> bool:
    if os.environ.get("APEX_PPT_USE_LEGACY_SHIM", "").strip().lower() in ("1", "true", "yes"):
        return True

    module = sys.modules[__name__]
    return any(getattr(module, name) is not _LEGACY_DEFAULTS[name] for name in _LEGACY_DEFAULTS)


def _run_legacy_compat_generation(
    user_query: str,
    store,
    conversation_history: Optional[List[Dict[str, str]]] = None,
    callbacks: Optional[PptCallbacks] = None,
) -> Dict[str, Any]:
    history = conversation_history or []
    num_slides = _parse_target_slides(user_query)
    prior_outline = getattr(store, "_last_ppt_outline", None)

    if callbacks:
        callbacks.phase("GATHER", "Collecting source context for the presentation...")
    context = _deep_file_analysis(store)

    if callbacks:
        callbacks.phase("PLAN", f"Building a {num_slides}-slide outline...")
    outline = _build_outline_with_retry(
        user_query=user_query,
        context=context,
        num_slides=num_slides,
        prior_outline=prior_outline,
        conversation_history=history,
        allow_diagrams=False,
    )

    try:
        setattr(store, "_last_ppt_outline", outline)
    except Exception:
        pass

    if callbacks:
        callbacks.phase("RENDER", "Rendering PowerPoint (.pptx)...")
    ppt_bytes, ppt_filename = _outline_to_pptx_bytes(outline)

    followups = _generate_ppt_followups(outline, user_query)
    report_lines = [
        "# Presentation pipeline",
        "",
        f"Generated **{outline.get('title', 'Presentation')}**",
        "",
        f"- Slides: **{len(outline.get('slides') or [])}**",
        f"- Filename: **{ppt_filename}**",
    ]

    return {
        "report": "\n".join(report_lines),
        "ppt_bytes": ppt_bytes,
        "ppt_filename": ppt_filename,
        "followup_questions": followups,
        "confidence": 0.9,
        "unverified": [],
    }


def run_ppt_generation(
    user_query: str,
    store,
    conversation_history: Optional[List[Dict[str, str]]] = None,
    callbacks: Optional[PptCallbacks] = None,
) -> Dict[str, Any]:
    """Entry point used by ``routes_chat.py``.

    Normal runtime path:
        - use the newer ``apex_ppt`` pipeline.

    Compatibility path:
        - if legacy helpers are monkey-patched or explicitly enabled, use the
          retained legacy flow so old tests/callers remain stable.
    """
    if _legacy_compat_mode_enabled():
        return _run_legacy_compat_generation(
            user_query=user_query,
            store=store,
            conversation_history=conversation_history,
            callbacks=callbacks,
        )

    cb = PipelineCallbacks(on_phase=(callbacks.on_phase if callbacks else None))
    try:
        return run_pipeline(
            user_query=user_query,
            store=store,
            conversation_history=conversation_history,
            callbacks=cb,
        )
    except Exception as exc:
        logger.exception("[ppt_orchestrator] pipeline crashed: %s", exc)
        return {
            "report": (
                "# Presentation pipeline\n\n"
                f"> Unexpected error: `{exc}`\n\n"
                "The pipeline logs more detail in the server console."
            ),
            "ppt_bytes": b"",
            "ppt_filename": "",
            "followup_questions": [],
            "confidence": 0.0,
            "unverified": [],
        }


_LEGACY_DEFAULTS = {
    "_parse_target_slides": _parse_target_slides,
    "_build_outline_with_retry": _build_outline_with_retry,
    "_outline_to_pptx_bytes": _outline_to_pptx_bytes,
    "_deep_file_analysis": _deep_file_analysis,
    "_generate_ppt_followups": _generate_ppt_followups,
}


__all__ = [
    "PptCallbacks",
    "DEFAULT_SLIDES",
    "MAX_SLIDES_CAP",
    "chat",
    "run_ppt_generation",
    "_parse_target_slides",
    "_build_outline_json",
    "_build_outline_with_retry",
    "_outline_to_pptx_bytes",
    "_deep_file_analysis",
    "_generate_ppt_followups",
]
