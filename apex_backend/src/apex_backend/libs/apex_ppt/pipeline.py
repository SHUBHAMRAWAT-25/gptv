"""
Pipeline orchestrator (Stage 6 + glue).

Single public entry point: `run_pipeline(user_query, store, history, callbacks)`.

Flow:
    1. get_or_create_session(store)
    2. assemble context (chunks + insights) — also used by ops below
    3. classify intent
    4. dispatch by intent:
         generate_new         -> profile + plan + content + render + commit
         set_base             -> import uploaded .pptx as active_deck
         slide_operation      -> parse op + operations.apply_operation + render
         slot_edit            -> narrow slot rewrite
         followup_refinement  -> targeted refinement across active_deck
         edit_active_deck     -> treat as refinement for now
         undo                 -> restore from history
    5. always: render the final active_deck -> bytes, build the user
       facing report (deck stats + outline + QA findings + suggestions)

Every stage emits progress through `callbacks.phase(code, message)` so the
chat UI can stream status updates.
"""

from __future__ import annotations

import io
import logging
import os
import re
import time
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Tuple

from . import content as content_mod
from . import context as context_mod
from . import intent as intent_mod
from . import llm_json, operations, planner, profile as profile_mod, prompts, qa as qa_mod
from . import trace as ppt_trace
from . import requirements as requirements_mod
from . import pdf_source
from .layout_variants import assign_variants
from .renderer import render_deck
from .schemas import LAYOUT_SPECS, word_count_of_slide
from .state import (
    DeckState,
    SessionState,
    SourceUpload,
    clone_deck,
    get_or_create_session,
)
from .themes import DEFAULT_THEME, all_theme_names, canonical_theme, get_theme

logger = logging.getLogger(__name__)


def _render_checked_deck(deck: DeckState, *, footer_text: str = "") -> bytes:
    """Render, then (only when APEX_PPT_VISUAL_QA=1) run the optional AI visual review."""
    blob = render_deck(deck, footer_text=footer_text)
    if os.environ.get("APEX_PPT_VISUAL_QA", "").strip().lower() in {"1", "true", "yes"}:
        from .visual_qa import review_and_repair
        candidate = clone_deck(deck)
        blob, findings = review_and_repair(
            candidate, blob, lambda d: render_deck(d, footer_text=footer_text),
        )
        deck.slides = candidate.slides
        ppt_trace.trace("DESIGN", "Visual review completed", findings=len(findings))
    return blob


def _option(options: Any, name: str, default: Any = None) -> Any:
    """Read a wizard option from a PptOptions model or a plain dict."""
    if options is None:
        return default
    if isinstance(options, dict):
        value = options.get(name, default)
    else:
        value = getattr(options, name, default)
    return default if value is None else value


def _layout_bias(options: Any) -> str:
    bias = str(_option(options, "layout_bias", "auto") or "auto").strip().lower()
    return bias if bias in planner.LAYOUT_BIAS_CHOICES else "auto"


def _request_pdf_names(store) -> List[str]:
    """PDFs attached to THIS chat request (never older session uploads)."""
    return [name for name in (getattr(store, "request_scoped_file_names", None) or [])
            if str(name).lower().endswith(".pdf")]


NO_DATA_RE = re.compile(
    r"\b(no\s*data|don'?t\s+have\s+(any\s+)?(data|notes|content|files?)|do\s+not\s+have|"
    r"general\s+knowledge|use\s+your\s+knowledge|you\s+decide|just\s+(make|create|build|generate)|"
    r"go\s+ahead|from\s+scratch|skip|nothing)\b", re.I)

from .prompts import PPT_ASK_MARKER
from .template_chooser import choose_template


def _store_has_sources(store) -> bool:
    for attr in ("pdf_indexes", "word_files", "excel_files", "csv_files", "email_files", "html_files", "code_files"):
        if getattr(store, attr, None):
            return True
    return False


def _awaiting_data(history, session) -> str:
    """Return the original request if the previous assistant turn asked for data."""
    if getattr(session, "pending_ppt_query", None):
        return session.pending_ppt_query
    for i in range(len(history) - 1, -1, -1):
        m = history[i]
        if m.get("role") == "assistant":
            if PPT_ASK_MARKER in (m.get("content") or ""):
                for j in range(i - 1, -1, -1):
                    if history[j].get("role") == "user":
                        return history[j].get("content") or ""
            break
    return ""


def _ask_for_data(session: SessionState, query: str) -> Dict[str, Any]:
    session.pending_ppt_query = query
    topic = " ".join(query.split())[:120]
    text = (f"{PPT_ASK_MARKER} Paste the notes or transcript for \"{topic}\" here, or attach a file "
            "(.docx, .txt, .pdf, .vtt). I'll use only what you give me, plus structure like the agenda "
            "and summary. Or tap **No data, use general knowledge** and I'll draft a standard deck.")
    return {
        "report": text,
        "ppt_bytes": b"",
        "ppt_filename": "",
        "followup_questions": ["No data, use general knowledge"],
        "confidence": 1.0,
        "unverified": [],
    }


def _generate_fast(
    query: str,
    store,
    history: List[Dict[str, str]],
    cb: PipelineCallbacks,
    t0: float,
    source: str = "documents",
    extra_text: str = "",
) -> Dict[str, Any]:
    cb.phase("GATHER", "Ingesting sources and extracting grounding facts…")
    try:
        context = context_mod.assemble_context(
            user_query=query,
            store=store if source == "documents" else None,
            run_insight_pass=(source == "documents"),
            extra_text=extra_text,
            use_store=(source == "documents"),
        )
    except Exception:
        logger.exception("[apex_ppt.pipeline] context assembly failed; continuing without grounding")
        context = context_mod.AssembledContext(
            chunks=[], idf={}, insights=context_mod.InsightPool(),
            total_chars=0, full_text_preview="",
        )

    intent = intent_mod.IntentResult(
        intent="generate_new",
        requested_theme=intent_mod._extract_requested_theme(query),
    )
    return _handle_generate_new(
        query,
        get_or_create_session(store),
        context,
        intent,
        cb,
        history,
        t0,
        grounding="strict" if source == "documents" else "open",
        source=source,
    )


# ── Callbacks ─────────────────────────────────────────────────────────────


@dataclass
class PipelineCallbacks:
    """Progress callback wrapper. The parent layer passes something that
    eventually calls `q.put(("research_phase", {...}))` — we don't care
    about the transport as long as on_phase is callable.
    """
    on_phase: Optional[Callable[[str, str], None]] = None

    def phase(self, code: str, message: str) -> None:
        if self.on_phase:
            try:
                self.on_phase(code, message)
            except Exception:
                pass


# ── Entry point ──────────────────────────────────────────────────────────


def run_pipeline(
    user_query: str,
    store,
    conversation_history: Optional[List[Dict[str, str]]] = None,
    callbacks: Optional[PipelineCallbacks] = None,
    options: Optional[Any] = None,
) -> Dict[str, Any]:
    """Main entry. Returns the dict shape expected by routes_chat.py:

        {
          "report": markdown summary for chat UI,
          "ppt_bytes": bytes (maybe empty),
          "ppt_filename": str,
          "followup_questions": list[str],
          "confidence": float,
          "unverified": list[str],
        }
    """
    cb = callbacks or PipelineCallbacks()
    history = conversation_history or []
    session = get_or_create_session(store)
    t0 = time.time()

    source_mode = getattr(options, "source_mode", None) if options else None
    force_new = getattr(options, "force_new", False) if options else False
    if isinstance(options, dict):
        source_mode = options.get("source_mode")
        force_new = options.get("force_new", False)
    ppt_trace.trace(
        "START", "run_pipeline",
        query=user_query, history_turns=len(history), active_deck=session.has_active_deck(),
        template=_option(options, "template", "-"), source_mode=source_mode or "-",
        layout_bias=_layout_bias(options), bg_style=_option(options, "bg_style", "auto"),
    )

    # PDF attached to this request → PDF-grounded generation: verified numbers,
    # tables and citations only. Failures stop here; no source-free fallback deck.
    pdf_names = _request_pdf_names(store) if source_mode != "none" else []
    if pdf_names:
        cb.phase("GATHER", "Ingesting sources and extracting grounding facts…")
        try:
            context = pdf_source.prepare_pdf_context(store, pdf_names, user_query, cb)
            ppt_trace.trace("PDF", "source prepared", files="|".join(map(str, pdf_names)),
                            chunks=len(getattr(context, "chunks", []) or []))
        except Exception as exc:
            logger.exception("[apex_ppt.pipeline] PDF processing failed")
            from apex_backend.libs.pdf.presentation import PDFPresentationError
            message = str(exc) if isinstance(exc, PDFPresentationError) else (
                "PDF processing failed. Please retry, or remove the PDF to continue without it.")
            return _error_result(message, pdf_failed=True)
        skipped = [n for n in (getattr(store, "request_scoped_file_names", None) or [])
                   if not str(n).lower().endswith(".pdf")]
        if skipped and context.presentation_source is not None:
            context.presentation_source["limitations"].append(
                "Only the attached PDF(s) were used as the source; these other files were not used: "
                + ", ".join(map(str, skipped)) + "."
            )
        intent = intent_mod.IntentResult(intent="generate_new", requested_theme="")
        try:
            return _handle_generate_new(
                user_query, session, context, intent, cb, history, t0,
                options=options, grounding="strict", source="documents",
            )
        except Exception as exc:
            logger.exception("[apex_ppt.pipeline] PDF presentation generation failed: %s", exc)
            return _error_result(
                "Presentation generation from the PDF failed. Please retry, or remove the PDF to continue "
                "without it. No presentation was generated without your source.", pdf_failed=True)

    # Fast gate before assemble_context (for conversational flow when options not explicitly passed)
    if not options and not session.has_active_deck() and not intent_mod._has_pptx_upload(store):
        pending = _awaiting_data(history, session)
        has_files = _store_has_sources(store)
        msg = (user_query or "").strip()
        if pending:                                   # this turn is the reply to our question
            session.pending_ppt_query = None
            if NO_DATA_RE.search(msg) and not has_files:
                return _generate_fast(pending, store, history, cb, t0, source="none", extra_text="")
            if has_files or len(msg) >= 40:
                return _generate_fast(pending, store, history, cb, t0, source="documents", extra_text=msg if len(msg) >= 40 else "")
            return _ask_for_data(session, pending)    # too little, ask again
        # fresh request
        if NO_DATA_RE.search(msg) and not has_files:
            return _generate_fast(msg, store, history, cb, t0, source="none", extra_text="")
        if not has_files and len(msg) < 600:
            return _ask_for_data(session, msg)
        return _generate_fast(msg, store, history, cb, t0, source="documents", extra_text=msg if len(msg) >= 600 else "")

    use_store = False if source_mode == "none" else True

    # A PDF that is not attached to this request (chip removed) must not be read
    # from the session uploads; other session sources stay available.
    source_store = store
    if getattr(store, "request_scoped_file_names", None) is not None and getattr(store, "pdf_indexes", None):
        import copy
        source_store = copy.copy(store)
        source_store.pdf_indexes = {}
        source_store.raw_bytes = {k: v for k, v in store.raw_bytes.items() if not str(k).lower().endswith(".pdf")}

    cb.phase("GATHER", "Ingesting sources and extracting grounding facts…")
    try:
        context = context_mod.assemble_context(
            user_query=user_query,
            store=source_store,
            run_insight_pass=True,
            use_store=use_store,
        )
    except Exception:
        logger.exception("[apex_ppt.pipeline] context assembly failed; continuing without grounding")
        context = context_mod.AssembledContext(
            chunks=[], idf={}, insights=context_mod.InsightPool(),
            total_chars=0, full_text_preview="",
        )

    # Any readable text counts: a short pasted outline is still a valid source.
    if source_mode == "documents" and context.total_chars < 20:
        return _error_result("No source documents were attached or they contained no readable text. Upload files or choose 'No data'.")

    if force_new:
        intent = intent_mod.IntentResult(intent="generate_new", requested_theme="")
    else:
        cb.phase("INTENT", "Classifying the request…")
        intent = intent_mod.classify(
            user_query, store,
            has_active_deck=session.has_active_deck(),
            active_slide_count=len(session.active_deck.slides) if session.active_deck else 0,
            conversation_history=history,
        )
        logger.info("[apex_ppt] intent=%s confidence=%.2f", intent.intent, intent.confidence)

    # Dispatch
    try:
        if intent.intent == "undo":
            return _handle_undo(session, intent, cb)

        if intent.intent == "set_base":
            return _handle_set_base(user_query, session, context, intent, store, cb, history)

        if intent.intent in ("slide_operation", "slot_edit"):
            return _handle_operation(user_query, session, context, intent, cb)

        # Follow-up / "edit deck" often means a concrete slide op (replace 4th slide…).
        # Run the same parse+apply path as `slide_operation` when regex/LLM yields an op.
        if session.has_active_deck() and intent.intent in (
            "followup_refinement",
            "edit_active_deck",
        ):
            op = operations.parse_operation(user_query, session.active_deck)
            if str(op.get("op") or "").lower() not in ("noop", ""):
                return _handle_operation(
                    user_query, session, context, intent, cb, pre_parsed=op
                )

        if intent.intent == "followup_refinement":
            return _handle_refinement(user_query, session, context, intent, cb)

        if intent.intent == "edit_active_deck":
            return _handle_refinement(user_query, session, context, intent, cb)

        # Default: generate_new
        return _handle_generate_new(user_query, session, context, intent, cb, history, t0, options=options)

    except Exception as exc:
        logger.exception("[apex_ppt.pipeline] dispatch failed: %s", exc)
        return _error_result(f"Pipeline error: {exc}")


# ── generate_new ──────────────────────────────────────────────────────────


def _handle_generate_new(
    user_query: str,
    session: SessionState,
    context: context_mod.AssembledContext,
    intent: intent_mod.IntentResult,
    cb: PipelineCallbacks,
    history: List[Dict[str, str]],
    t0: float,
    options: Optional[Any] = None,
    grounding: str = "open",
    source: str = "documents",
) -> Dict[str, Any]:
    source_mode = getattr(options, "source_mode", None) if options else None
    if isinstance(options, dict):
        source_mode = options.get("source_mode")
    if source_mode:
        grounding = "strict" if source_mode == "documents" else "open"

    opt_theme = getattr(options, "template", None) if options else None
    if isinstance(options, dict):
        opt_theme = options.get("template")

    layout_bias = _layout_bias(options)
    bg_style = str(_option(options, "bg_style", "auto") or "auto").strip().lower()
    pdf_mode = bool(getattr(context, "presentation_source", None))

    cb.phase("PROFILE", "Classifying audience, tone, and depth…")
    generation_request = requirements_mod.parse_requirements(user_query)
    if pdf_mode:
        # A PDF remains the factual authority even if the prompt asks for samples.
        generation_request["synthetic_data"] = False
        if re.search(r"\b(?:no|without|avoid)\s+(?:any\s+)?charts?\b", user_query, re.I):
            generation_request["charts"] = False
        elif generation_request.get("charts") and not any(
            pdf_source.dataset_chart(d) for d in context.presentation_source["datasets"]
        ):
            generation_request["charts"] = False
            context.presentation_source["limitations"].append(
                "The PDF did not yield a verified dataset suitable for a chart; source facts and tables are used instead."
            )
    prof = profile_mod.profile_request(
        user_query,
        context_excerpt=context.full_text_preview,
        conversation_history=history,
    )
    logger.info("[apex_ppt] profile=%s", prof.to_dict())
    ppt_trace.trace(
        "PROFILE", "request profiled",
        slides=prof.slide_count, audience=prof.audience, tone=prof.tone,
        depth=prof.depth, purpose=prof.purpose, t=f"{time.time() - t0:.1f}s",
    )

    if generation_request.get("synthetic_data"):
        cb.phase("DATA", "Creating a consistent illustrative dataset for the requested sample scenario…")
        try:
            context = requirements_mod.prepare_sample_context(context, generation_request)
        except Exception as exc:
            # Sample data is optional: continue without it rather than failing the deck.
            logger.warning("[apex_ppt.pipeline] sample data generation failed: %s", exc)
            ppt_trace.warn("DATA", "sample dataset unavailable; continuing without it", error=exc)
            generation_request["synthetic_data"] = False

    brief = planner.extract_deck_brief(
        user_query=user_query,
        context=context,
        profile=prof,
        requested_theme=intent.requested_theme or opt_theme or "",
    )

    cb.phase("PLAN", f"Planning a {brief.maximum_slide_count}-slide deck following the SCR arc…")
    plan = planner.plan_deck(
        user_query=user_query,
        context=context,
        profile=prof,
        prior_deck=session.active_deck,
        conversation_history=history,
        requested_theme=intent.requested_theme,
        grounding=grounding,
        deck_brief=brief,
        layout_bias=layout_bias,
    )
    try:
        requirements_mod.apply_plan_requirements(plan, generation_request, context)
    except ValueError as exc:
        # Not enough slides for every requested visual: keep the planner's layouts.
        ppt_trace.warn("PLAN", "requested visuals not fully applied", error=exc)
    if pdf_mode:
        pdf_source.apply_source_plan(plan, context, user_query)
        cb.phase("PPT_GENERATING", "Generating presentation")
    _layouts = [str(s.get("layout")) for s in plan.slides]
    ppt_trace.trace(
        "PLAN", "deck planned",
        title=plan.title, slides=len(plan.slides), layout_bias=layout_bias,
        distinct_layouts=len(set(_layouts)), layouts="|".join(_layouts),
    )

    def _progress(i: int, total: int, title: str) -> None:
        cb.phase("CONTENT", f"Generating slide {i} of {total} — {title[:60]}")

    _groq = "groq.com" in (os.environ.get("LLM_API_URL") or "").lower()
    cb.phase(
        "CONTENT",
        f"Generating content for {len(plan.slides)} slides "
        f"({'one at a time (Groq-friendly)' if _groq else 'in parallel'})…",
    )
    slides, reports = content_mod.generate_all_slides(
        plan, context, on_progress=_progress, grounding=grounding,
    )
    # Stable link back to the plan entry; QA may thin, merge or reorder slides.
    for _pos, _slide in enumerate(slides):
        _slide["_plan_pos"] = _pos
    if pdf_mode:
        pdf_source.enforce_source_slides(slides, plan, context)
    for r in reports:
        if not r.ok:
            ppt_trace.warn("CONTENT", "slide failed validation / LLM",
                           slide=r.index, attempts=r.attempts, problems=",".join(r.problems))

    cb.phase("QA", "Running QA: titles, depth, MECE, annotations, dedup…")
    slides, qa_report = qa_mod.run_qa(
        slides, context.insights, run_llm_pass=True, grounding=grounding, context=context, brief=brief,
    )

    if qa_report.geometric_violations:
        cb.phase("REWRITE", "Resolving geometric density and boundary violations…")
        slides, qa_report = _run_geometric_rewrite_loop(
            slides, qa_report, context, grounding=grounding, max_passes=3,
        )

    requirements_mod.finalize_content(slides, generation_request)
    if pdf_mode:
        # Re-apply after QA / rewrites so locked PDF values and citations survive.
        pdf_source.enforce_source_slides(slides, plan, context)
    for _slide in slides:
        _slide.pop("_plan_pos", None)

    # Ensure closing slide is present before render
    if not any(s.get("layout") == "closing_slide" for s in slides):
        closing_stub = content_mod._safe_stub({
            "layout": "closing_slide",
            "action_title": "Key Takeaways & Open Discussion",
            "index": len(slides) + 1,
        })
        slides.append(closing_stub)
        for i, s in enumerate(slides, start=1):
            s["index"] = i

    auto_theme, auto_reason = choose_template(user_query)
    theme = canonical_theme(intent.requested_theme or auto_theme or plan.theme_suggestion or DEFAULT_THEME)
    if opt_theme and opt_theme != "auto" and opt_theme in all_theme_names():
        theme = opt_theme
        auto_reason = ""
    if theme not in all_theme_names():
        theme = DEFAULT_THEME

    slides = assign_variants(slides, theme=theme, seed=0)
    cb.phase("DESIGN", "Measuring content and checking slide layouts…")
    from .layout_engine import fit_overflowing_slides, preflight_slides
    theme_obj = get_theme(theme)
    try:
        slides, split_count = fit_overflowing_slides(slides, theme_obj)
        if split_count:
            ppt_trace.trace("DESIGN", "Split slides that could not fit at a readable size",
                            added=split_count, slides=len(slides))
    except Exception as exc:
        # A slide that cannot be measured is drawn by the classic renderer instead.
        ppt_trace.warn("DESIGN", "measured pagination skipped", reason=exc)
    try:
        preflight_slides(slides, theme_obj)
    except Exception as exc:
        ppt_trace.warn("DESIGN", "layout preflight found a slide that needs the classic renderer", reason=exc)
    ppt_trace.trace("THEME", "deck theme chosen", theme=theme, design=theme_obj.design,
                    bg_style=bg_style, layout_bias=layout_bias)

    new_deck = DeckState(
        title=plan.title,
        subtitle=plan.subtitle,
        theme=theme,
        narrative_arc=plan.narrative_arc,
        situation=plan.situation,
        complication=plan.complication,
        resolution=plan.resolution,
        audience=prof.audience,
        tone=prof.tone,
        depth=prof.depth,
        purpose=prof.purpose,
        slides=slides,
        version=1,
        last_action="initial generation",
        grounding=grounding,
        bg_style=bg_style,
        layout_bias=layout_bias,
        generation_request=generation_request,
    )

    cb.phase("RENDER", "Rendering PowerPoint (.pptx)…")
    footer = os.environ.get("PPT_FOOTER", getattr(new_deck, "footer_text", ""))
    # Commit the deck only after rendering succeeds.
    ppt_bytes = _render_checked_deck(new_deck, footer_text=footer)
    session.set_active_deck(new_deck, action="initial generation")
    fname = _safe_filename(new_deck.title) + ".pptx"

    elapsed = time.time() - t0
    result = _build_result(
        session=session, deck=new_deck, ppt_bytes=ppt_bytes, ppt_filename=fname,
        intent=intent, qa_report=qa_report, content_reports=reports,
        elapsed_seconds=elapsed, headline=f"Generated **{new_deck.title}**",
        grounding=grounding, source_mode=source_mode or source,
    )

    report = result.get("report", "")
    theme_info = get_theme(theme)
    theme_label = getattr(theme_info, "label", theme)
    theme_line = f"\n\nTemplate: {theme_label}" + (f" ({auto_reason})" if auto_reason and not intent.requested_theme else "") + '. Say "change theme to NSE Blue" to switch.'

    if grounding == "strict":
        source_line = "\nBuilt only from your content. Structure and framing were added by APEX."
    elif source == "none" or source_mode == "none":
        source_line = "\nBuilt from your prompt and general knowledge. Review figures before you present."
    else:
        source_line = ""

    result["report"] = report 
    if pdf_mode:
        limitations = context.presentation_source["limitations"]
        result["unverified"] = list(limitations)
        if limitations:
            result["report"] += "\n\n### PDF extraction limitations\n" + "\n".join(f"- {item}" for item in limitations)
    ppt_trace.trace("DONE", "generate_new finished", file=fname, bytes=len(ppt_bytes or b""),
                    slides=len(new_deck.slides), theme=new_deck.theme, total=f"{time.time() - t0:.1f}s")
    return result


def _run_geometric_rewrite_loop(
    slides: List[Dict[str, Any]],
    qa_report: qa_mod.QAReport,
    context: Any,
    grounding: str = "open",
    max_passes: int = 3,
) -> Tuple[List[Dict[str, Any]], qa_mod.QAReport]:
    """Stage G: Bounded 3-pass repair loop for slides with geometric violations.

    Pass 1: Content compression & rebalancing (tighten phrasing, clamp density).
    Pass 2: Layout switch or slide split (generate continuation slides).
    Pass 3: Deterministic fallback to safe single-column layout or clamp. Capped at 3 passes.
    """
    current_slides = [dict(s) for s in slides]
    current_report = qa_report

    for pass_num in range(1, max_passes + 1):
        if not current_report.geometric_violations:
            break

        violating_indices = {
            int(v.get("slide_index"))
            for v in current_report.geometric_violations
            if v.get("slide_index") is not None
        }

        repaired_slides: List[Dict[str, Any]] = []
        for s in current_slides:
            idx = int(s.get("index") or 0)
            layout = str(s.get("layout") or "")
            role = str(s.get("role_in_arc") or "")
            # Never rewrite title slides, closing slides, or section dividers
            if layout in ("title_slide", "closing_slide", "section_divider") or role in ("cover", "closing", "divider"):
                repaired_slides.append(s)
                continue

            if idx not in violating_indices:
                repaired_slides.append(s)
                continue

            s_copy = dict(s)
            if pass_num == 1:
                # Pass 1: Content compression & density rebalance
                compressed = content_mod.compress_slide_content(s_copy)
                repaired_slides.append(compressed)
            elif pass_num == 2:
                # Pass 2: Tighten density without altering slide count
                compressed = content_mod.compress_slide_content(s_copy, max_words_per_item=14)
                repaired_slides.append(compressed)
            else:
                # Pass 3: Final deterministic clamp / tight compression while preserving layout
                compressed = content_mod.compress_slide_content(s_copy, max_words_per_item=10)
                repaired_slides.append(compressed)

        for i, s in enumerate(repaired_slides, start=1):
            s["index"] = i

        current_slides = repaired_slides
        new_violations = qa_mod.geometric_check(current_slides)
        current_report = qa_mod.QAReport(
            findings=current_report.findings,
            confidence_scores=current_report.confidence_scores,
            deck_word_count=sum(word_count_of_slide(s) for s in current_slides),
            layouts_used=sorted({str(s.get("layout", "")) for s in current_slides if s.get("layout")}),
            llm_pass_ran=current_report.llm_pass_ran,
            unverified=current_report.unverified,
            geometric_violations=new_violations,
        )

    return current_slides, current_report


# ── set_base ──────────────────────────────────────────────────────────────


def _handle_set_base(
    user_query: str,
    session: SessionState,
    context: context_mod.AssembledContext,
    intent: intent_mod.IntentResult,
    store,
    cb: PipelineCallbacks,
    history: List[Dict[str, str]],
) -> Dict[str, Any]:
    """Import the uploaded .pptx as the new active_deck.

    We extract text content per slide into our canonical shape, pick a
    default layout by structure, and then apply the QA pass on top so
    the imported deck immediately meets the McKinsey Standard (or at
    least gets its warts flagged).
    """
    cb.phase("IMPORT", "Importing uploaded .pptx as the new active deck…")
    raw_bytes = getattr(store, "raw_bytes", {}) or {}
    pptx_name = None
    pptx_data = None
    for k, v in raw_bytes.items():
        if str(k).lower().endswith(".pptx") and v:
            pptx_name, pptx_data = str(k), v
            break
    if not pptx_data:
        return _error_result("No .pptx upload found to use as base.")

    imported_slides = _import_pptx_as_slides(pptx_data)
    if not imported_slides:
        return _error_result(f"Could not extract slide content from {pptx_name}.")

    title_slide = imported_slides[0] if imported_slides else {}
    deck_title = title_slide.get("action_title") or pptx_name.replace(".pptx", "")

    new_deck = DeckState(
        title=deck_title,
        subtitle=title_slide.get("subtitle", ""),
        theme=intent.requested_theme if intent.requested_theme in all_theme_names() else DEFAULT_THEME,
        narrative_arc="SCR",
        audience="c_suite", tone="consulting", depth="standard", purpose="inform",
        slides=imported_slides,
        version=1,
        last_action=f"imported from {pptx_name}",
    )

    # Archive the raw upload in SessionState so 'go back to original' works.
    source_upload = SourceUpload(
        filename=pptx_name,
        raw_bytes_key=pptx_name,
        slides_snapshot=list(imported_slides),
    )
    session.set_base(source_upload, new_deck)

    cb.phase("QA", "Running QA on the imported deck…")
    repaired, qa_report = qa_mod.run_qa(new_deck.slides, context.insights, run_llm_pass=True)
    new_deck.slides = repaired

    cb.phase("RENDER", "Rendering PowerPoint (.pptx)…")
    footer = os.environ.get("PPT_FOOTER", getattr(new_deck, "footer_text", ""))
    ppt_bytes = _render_checked_deck(new_deck, footer_text=footer)
    fname = _safe_filename(new_deck.title) + ".pptx"

    return _build_result(
        session=session, deck=new_deck, ppt_bytes=ppt_bytes, ppt_filename=fname,
        intent=intent, qa_report=qa_report, content_reports=[],
        elapsed_seconds=0, headline=f"Imported **{pptx_name}** as the active deck",
    )


def _import_pptx_as_slides(pptx_bytes: bytes) -> List[Dict[str, Any]]:
    """Extract slide content from uploaded .pptx into our canonical shape.

    We map PowerPoint slides onto our layout taxonomy using a few simple
    heuristics:
      - slide 1 with only a title/subtitle -> title_slide
      - has a table -> data_table
      - many bullets and text -> title_bullets
      - else -> title_body
    """
    try:
        from pptx import Presentation
        prs = Presentation(io.BytesIO(pptx_bytes))
    except Exception:
        return []

    slides: List[Dict[str, Any]] = []
    total = len(prs.slides)
    for i, slide in enumerate(prs.slides, start=1):
        title = ""
        try:
            if slide.shapes.title and getattr(slide.shapes.title, "has_text_frame", False):
                title = (slide.shapes.title.text or "").strip()
        except Exception:
            pass
        bullets: List[str] = []
        body_parts: List[str] = []
        tables: List[Dict[str, Any]] = []
        for shape in slide.shapes:
            try:
                if getattr(shape, "has_table", False) and shape.has_table:
                    headers = [c.text.strip() for c in shape.table.rows[0].cells] if shape.table.rows else []
                    rows = [[c.text.strip() for c in row.cells] for row in list(shape.table.rows)[1:]]
                    if headers or rows:
                        tables.append({"headers": headers, "rows": rows})
                    continue
                if shape.has_text_frame and shape != slide.shapes.title:
                    for p in shape.text_frame.paragraphs:
                        text = (p.text or "").strip()
                        if not text:
                            continue
                        if len(text.split()) <= 30:
                            bullets.append(text)
                        else:
                            body_parts.append(text)
            except Exception:
                continue
        notes = ""
        try:
            if slide.has_notes_slide and slide.notes_slide:
                notes = (slide.notes_slide.notes_text_frame.text or "").strip()
        except Exception:
            pass

        # Decide layout.
        if i == 1 and (not bullets and not tables):
            layout = "title_slide"
            slide_dict: Dict[str, Any] = {
                "layout": layout, "index": i,
                "action_title": title or "Title",
                "subtitle": " ".join(body_parts)[:240],
                "speaker_notes": notes,
            }
        elif tables:
            layout = "data_table"
            slide_dict = {
                "layout": layout, "index": i,
                "action_title": title or f"Data table (slide {i})",
                "table": {
                    "headers": tables[0]["headers"],
                    "rows": tables[0]["rows"],
                    "footnote": "Imported from original deck.",
                },
                "speaker_notes": notes or "Speaker notes imported from original deck.",
            }
        elif bullets:
            layout = "title_bullets"
            slide_dict = {
                "layout": layout, "index": i,
                "action_title": title or f"Slide {i}",
                "bullets": bullets[:6],
                "speaker_notes": notes or "Speaker notes imported from original deck.",
            }
        else:
            layout = "title_body"
            slide_dict = {
                "layout": layout, "index": i,
                "action_title": title or f"Slide {i}",
                "body_text": " ".join(body_parts)[:2000],
                "speaker_notes": notes or "Speaker notes imported from original deck.",
            }
        slides.append(slide_dict)

    return slides


# ── slide_operation / slot_edit ──────────────────────────────────────────


def _handle_operation(
    user_query: str,
    session: SessionState,
    context: context_mod.AssembledContext,
    intent: intent_mod.IntentResult,
    cb: PipelineCallbacks,
    *,
    pre_parsed: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    if not session.has_active_deck():
        return _error_result("There's no active deck yet. Generate or upload one first.")

    cb.phase("PARSE", "Parsing slide operation…")
    operation = pre_parsed if pre_parsed is not None else operations.parse_operation(
        user_query, session.active_deck
    )
    if intent.requested_theme and (operation.get("op") or "").lower() not in ("change_theme",):
        # Apply theme change as a secondary side-effect if user mentioned it.
        operation.setdefault("new_theme", intent.requested_theme)

    cb.phase("APPLY", f"Applying operation: {operation.get('op')}")
    new_deck, action_desc = operations.apply_operation(session.active_deck, operation, context)

    if new_deck is session.active_deck:
        return _error_result(f"Couldn't interpret your operation: {operation.get('op', 'unknown')}.")

    # Light QA pass on the new/changed slides only (saves cost).
    cb.phase("QA", "Running QA on the updated deck…")
    repaired, qa_report = qa_mod.run_qa(new_deck.slides, context.insights, run_llm_pass=False)
    new_deck.slides = repaired

    session.commit(new_deck, action=action_desc)
    cb.phase("RENDER", "Rendering PowerPoint (.pptx)…")
    footer = getattr(new_deck, "footer_text", "")
    ppt_bytes = _render_checked_deck(new_deck, footer_text=footer)
    fname = _safe_filename(new_deck.title) + f"_v{new_deck.version}.pptx"

    return _build_result(
        session=session, deck=new_deck, ppt_bytes=ppt_bytes, ppt_filename=fname,
        intent=intent, qa_report=qa_report, content_reports=[],
        elapsed_seconds=0,
        headline=f"Applied operation: **{action_desc}**",
    )


# ── followup_refinement ──────────────────────────────────────────────────


def _handle_refinement(
    user_query: str,
    session: SessionState,
    context: context_mod.AssembledContext,
    intent: intent_mod.IntentResult,
    cb: PipelineCallbacks,
) -> Dict[str, Any]:
    """Refinement applies user-requested stylistic / depth changes across the
    active deck without regenerating it from scratch.

    Strategy:
      - Change theme if requested.
      - Re-run QA with the LLM pass so the repair layer picks up the user's
        style/tone cues via the insight pool.
      - If the user asked to "make shorter/longer", trim/add slides.
    """
    if not session.has_active_deck():
        return _error_result("There's no active deck yet to refine.")

    new_deck = clone_deck(session.active_deck)

    if intent.requested_theme in all_theme_names():
        new_deck.theme = intent.requested_theme

    low = (user_query or "").lower()
    if "shorter" in low or "concise" in low:
        # Trim to ~70%, preserving cover + last recommendation.
        target = max(5, int(len(new_deck.slides) * 0.7))
        keep_last = new_deck.slides[-1] if new_deck.slides else None
        new_deck.slides = new_deck.slides[:target]
        if keep_last and new_deck.slides[-1] is not keep_last:
            new_deck.slides[-1] = keep_last
        for i, s in enumerate(new_deck.slides, start=1):
            s["index"] = i
    elif "longer" in low or "more detail" in low or "more detailed" in low:
        # Ask operations to enrich the middle 3 slides.
        if len(new_deck.slides) >= 3:
            mid = len(new_deck.slides) // 2
            for idx in (mid - 1, mid, mid + 1):
                try:
                    new_deck = operations.enrich_slide(new_deck, idx + 1, context)
                except Exception:
                    pass

    cb.phase("QA", "Running QA with style refinement…")
    repaired, qa_report = qa_mod.run_qa(new_deck.slides, context.insights, run_llm_pass=True)
    new_deck.slides = repaired

    session.commit(new_deck, action=f"refinement: {user_query[:80]}")

    cb.phase("RENDER", "Rendering PowerPoint (.pptx)…")
    ppt_bytes = _render_checked_deck(new_deck)
    fname = _safe_filename(new_deck.title) + f"_v{new_deck.version}.pptx"

    return _build_result(
        session=session, deck=new_deck, ppt_bytes=ppt_bytes, ppt_filename=fname,
        intent=intent, qa_report=qa_report, content_reports=[],
        elapsed_seconds=0,
        headline="Applied refinement across the deck",
    )


# ── undo ──────────────────────────────────────────────────────────────────


def _handle_undo(
    session: SessionState,
    intent: intent_mod.IntentResult,
    cb: PipelineCallbacks,
) -> Dict[str, Any]:
    ok = False
    if intent.requested_version is not None:
        ok = session.restore_version(intent.requested_version)
        action = f"restored to version {intent.requested_version}"
    else:
        ok = session.undo()
        action = "undone last change"

    if not ok or not session.active_deck:
        return _error_result("Nothing to undo — version history is empty.")

    cb.phase("RENDER", "Rendering restored deck…")
    footer = os.environ.get("PPT_FOOTER", getattr(session.active_deck, "footer_text", ""))
    ppt_bytes = render_deck(session.active_deck, footer_text=footer)
    fname = _safe_filename(session.active_deck.title) + f"_v{session.active_deck.version}.pptx"

    return _build_result(
        session=session, deck=session.active_deck, ppt_bytes=ppt_bytes, ppt_filename=fname,
        intent=intent, qa_report=None, content_reports=[], elapsed_seconds=0,
        headline=action,
    )


# ── Result assembly ──────────────────────────────────────────────────────


def _build_result(
    *,
    session: SessionState,
    deck: DeckState,
    ppt_bytes: bytes,
    ppt_filename: str,
    intent: intent_mod.IntentResult,
    qa_report: Optional[qa_mod.QAReport],
    content_reports: List[content_mod.GenerationReport],
    elapsed_seconds: float,
    headline: str,
    grounding: str = "open",
    source_mode: Optional[str] = None,
) -> Dict[str, Any]:
    """report_lines: List[str] = [f"# {headline}", ""]
    if grounding == "strict":
        report_lines.append("> Built only from your uploaded content. Structure and framing were added by APEX.\n")
    elif source_mode == "none":
        report_lines.append("> Built from your prompt and general knowledge. Review figures before you present.\n")
    report_lines.append(
        f"**{deck.title}**  \n"
        f"Theme: `{get_theme(deck.theme).label}`  |  "
        f"Slides: `{len(deck.slides)}`  |  "
        f"Version: `{deck.version}`  |  "
        f"Audience: `{deck.audience}`  |  Tone: `{deck.tone}`  |  Depth: `{deck.depth}`"
    )
    report_lines.append("")

    # Slide preview summary — user sees every slide's title + layout
    # before they click Download.
    report_lines.append("### Slide outline")
    report_lines.append("")
    for s in deck.slides:
        conf = ""
        if qa_report and qa_report.confidence_scores:
            try:
                c = qa_report.confidence_scores[(s.get("index") or 1) - 1]
                conf = f"  _(confidence: {c:.2f})_"
            except (IndexError, TypeError):
                conf = ""
        report_lines.append(
            f"{s.get('index')}. **{s.get('action_title','(no title)')}** "
            f"(`{s.get('layout', '')}`){conf}"
        )
    report_lines.append("")

    # Deck stats
    total_wc = qa_report.deck_word_count if qa_report else _word_count_deck(deck)
    read_time = max(1, total_wc // 130)  # ~130 wpm presentation pace
    report_lines.append("### Deck stats")
    report_lines.append(
        f"- Word count: **{total_wc}** (≈ {read_time} min read-through)  \n"
        f"- Layouts used: `{', '.join(sorted({s.get('layout','') for s in deck.slides}))}`"
    )
    if qa_report:
        avg_conf = qa_report.average_confidence()
        report_lines.append(f"- Average slide confidence: **{avg_conf:.2f}**")
    report_lines.append("")

    # QA findings
    if qa_report and qa_report.findings:
        report_lines.append("### QA findings (auto-corrected)")
        for f in qa_report.findings[:10]:
            report_lines.append(f"- Slide {f.slide_index}: {', '.join(f.flags)}")
        report_lines.append("")

    # Content-generator retries
    failed = [r for r in (content_reports or []) if not r.ok]
    if failed:
        report_lines.append("### Heads-up: slides that needed extra attention")
        for r in failed:
            report_lines.append(f"- Slide {r.index} (after {r.attempts} attempts): {', '.join(r.problems)}")
        report_lines.append("")

    report_lines.append(f"Download **{ppt_filename}** from the attachments below.")
    """
    report_lines: List[str] = [
        f"Your presentation **{ppt_filename}** is ready (Theme: `{get_theme(deck.theme).label}`). Download it from the attachments below."
    ]
    # Follow-up suggestions
    followups = _suggest_followups(deck)

    # Confidence for the top-level chat UI (prefer QA's avg).
    confidence = qa_report.average_confidence() if qa_report else 0.9

    unverified = list(qa_report.unverified) if qa_report and hasattr(qa_report, "unverified") else []
    if unverified:
        penalty = min(0.5, len(unverified) * 0.1)
        confidence = max(0.1, confidence - penalty)

    return {
        "report": "\n".join(report_lines),
        "ppt_bytes": ppt_bytes,
        "ppt_filename": ppt_filename,
        "followup_questions": followups,
        "confidence": confidence,
        "unverified": unverified,
    }


def _error_result(msg: str, *, pdf_failed: bool = False) -> Dict[str, Any]:
    result = {
        "report": f"# Presentation pipeline\n\n> {msg}",
        "ppt_bytes": b"",
        "ppt_filename": "",
        "followup_questions": [],
        "confidence": 0.0,
        "unverified": [],
    }
    if pdf_failed:
        # Callers must not fall back to a source-free deck when the user's PDF failed.
        result["pdf_failed"] = True
    return result


def _suggest_followups(deck: DeckState) -> List[str]:
    """Use the LLM to propose 3 inline edit suggestions, with a static fallback."""
    titles = [str(s.get("action_title") or "") for s in deck.slides]
    try:
        result = llm_json.call_json(
            "You suggest follow-up edits for a slide deck. Return a JSON array of 3 short strings.",
            prompts.followup_suggestion_prompt(deck.title, titles),
            temperature=0.5, max_tokens=300,
            fallback=None,
            call_site="ppt_followup",
        )
        if isinstance(result, list):
            cleaned = [str(s).strip() for s in result if str(s).strip()][:3]
            if len(cleaned) >= 3:
                return cleaned
    except Exception:
        pass

    return [
        f"Convert slide {max(1, len(deck.slides)//2)} in the deck to a SWOT matrix",
        "Add a competitor analysis slide at the end of the deck",
        "Change the deck theme to NSE Green and tighten bullet copy",
    ]


def _word_count_deck(deck: DeckState) -> int:
    from .schemas import word_count_of_slide
    return sum(word_count_of_slide(s) for s in deck.slides)


def _safe_filename(title: str) -> str:
    """Filesystem-safe filename derived from deck title."""
    s = re.sub(r"[^\w\-.]+", "_", str(title or "presentation").strip())[:80]
    return s or "presentation"
