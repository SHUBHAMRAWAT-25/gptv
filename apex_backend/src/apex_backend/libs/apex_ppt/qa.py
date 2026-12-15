"""
QA pass (Stage 8, LLM Call 3).

Two layers:
  1. Deterministic checks — fast, cheap, don't need the LLM:
       - action-title length (full sentences)
       - max bullet length / count
       - insight annotation required for data layouts
       - speaker notes present
       - word-count depth minimums
       - duplicate content detection (near-verbatim bullets across slides)
       - MECE range (3-7 items for list-type layouts)
  2. LLM corrective pass — rewrites flagged slides. Only called when the
     deterministic layer finds problems, so we don't pay for a QA round
     on already-clean decks.

The result is (repaired_slides, qa_report). The pipeline attaches the
report to the user-facing output so error transparency is honored.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from . import llm_json, prompts
from .context import InsightPool
from .schemas import DeckBrief, LAYOUT_SPECS, validate_slide, word_count_of_slide

logger = logging.getLogger(__name__)


# Max bullet word count the QA layer enforces. Matches prompts but we
# duplicate here so QA passes are independent of prompt drift.
BULLET_MAX_WORDS = 18
SPEAKER_NOTES_MIN_WORDS = 20

# Threshold for on-slide word count. Below this, a slide is "shallow"
# regardless of the layout-specific minimum.
ABSOLUTE_SHALLOW_FLOOR = 40


@dataclass
class QAFinding:
    slide_index: int
    flags: List[str]
    note: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {"slide_index": self.slide_index, "flags": list(self.flags), "note": self.note}


@dataclass
class QAReport:
    findings: List[QAFinding] = field(default_factory=list)
    confidence_scores: List[float] = field(default_factory=list)
    deck_word_count: int = 0
    layouts_used: List[str] = field(default_factory=list)
    llm_pass_ran: bool = False
    unverified: List[str] = field(default_factory=list)
    geometric_violations: List[Dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "findings": [f.to_dict() for f in self.findings],
            "confidence_scores": list(self.confidence_scores),
            "deck_word_count": self.deck_word_count,
            "layouts_used": list(self.layouts_used),
            "llm_pass_ran": self.llm_pass_ran,
            "unverified": list(self.unverified),
            "geometric_violations": list(self.geometric_violations),
        }

    def average_confidence(self) -> float:
        if not self.confidence_scores:
            return 1.0
        return sum(self.confidence_scores) / len(self.confidence_scores)


# ── Deterministic checks ───────────────────────────────────────────────────


def deterministic_check(slides: List[Dict[str, Any]]) -> List[QAFinding]:
    findings: List[QAFinding] = []
    # Track bullet signatures across the deck to catch duplicates.
    seen_bullets: Dict[str, int] = {}

    for slide in slides:
        idx = int(slide.get("index") or 0)
        layout = slide.get("layout", "")
        spec = LAYOUT_SPECS.get(layout, {})
        flags: List[str] = []

        # Schema-level validation reuses the shared validator.
        schema_problems = validate_slide(slide)
        for p in schema_problems:
            if p.startswith("depth_low"):
                flags.append("shallow_slide")
            elif p.startswith("missing_insight"):
                flags.append("missing_insight")
            elif p == "action_title_too_short":
                flags.append("non_action_title")
            elif p.startswith("mece_range"):
                flags.append("mece_violation")
            elif p.startswith("missing:"):
                flags.append(f"missing_field:{p.split(':', 1)[1]}")
            elif p.startswith("too_few:"):
                flags.append(p)

        # Bullet length.
        for b in slide.get("bullets") or []:
            if len(str(b).split()) > BULLET_MAX_WORDS:
                flags.append("overfull_bullets")
                break

        # Absolute depth floor (narrative covers excluded).
        if layout not in ("title_slide", "section_divider", "appendix_data"):
            wc = word_count_of_slide(slide)
            if wc < ABSOLUTE_SHALLOW_FLOOR:
                flags.append("shallow_slide")

        # Speaker notes required except for appendix.
        notes = str(slide.get("speaker_notes") or "").strip()
        if layout not in ("appendix_data",) and len(notes.split()) < SPEAKER_NOTES_MIN_WORDS:
            flags.append("missing_speaker_notes")

        # Duplicate detection: normalized bullets across the deck.
        for b in slide.get("bullets") or []:
            sig = _normalize_for_dedup(str(b))
            if len(sig) < 20:
                continue
            if sig in seen_bullets and seen_bullets[sig] != idx:
                flags.append("duplicate_content")
                break
            seen_bullets.setdefault(sig, idx)

        # Dedup flag list preserving order.
        seen = set()
        unique_flags = [f for f in flags if not (f in seen or seen.add(f))]

        if unique_flags:
            findings.append(QAFinding(slide_index=idx, flags=unique_flags))

    return findings


def _normalize_for_dedup(s: str) -> str:
    return " ".join(s.lower().split())


def _near_duplicate(a: Any, b: Any) -> bool:
    """True when one text repeats the other (containment or >=70% word overlap)."""
    wa = re.findall(r"[a-z0-9]+", str(a or "").lower())
    wb = re.findall(r"[a-z0-9]+", str(b or "").lower())
    if not wa or not wb:
        return False
    ja, jb = " ".join(wa), " ".join(wb)
    if ja in jb or jb in ja:
        return True
    sa, sb = set(wa), set(wb)
    return len(sa & sb) / min(len(sa), len(sb)) >= 0.7


# ── Lightweight repair layer (no LLM required) ─────────────────────────────
# These fixes are safe to apply without going back to the model: they only
# tighten/trim content, never fabricate new facts.


def lightweight_repair(slides: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    out = []
    for slide in slides:
        s = dict(slide)
        # Trim overlong bullets to BULLET_MAX_WORDS words.
        bullets = s.get("bullets")
        if isinstance(bullets, list):
            new_bullets = []
            for b in bullets:
                # Trim on sentence/clause boundaries; never leave "..." fragments.
                from .schemas import trim_words
                new_bullets.append(trim_words(b, BULLET_MAX_WORDS))
            s["bullets"] = new_bullets

        # Drop items that repeat another item on the same slide (e.g. a sentence
        # and its tail fragment), as long as at least two items remain.
        for key, field_name in (("bullets", None), ("steps", "description")):
            lst = s.get(key)
            if not isinstance(lst, list) or len(lst) < 3:
                continue
            kept: List[Any] = []
            for item in lst:
                text = item.get(field_name, "") if (field_name and isinstance(item, dict)) else item
                if any(_near_duplicate(text, (k.get(field_name, "") if (field_name and isinstance(k, dict)) else k))
                       for k in kept):
                    continue
                kept.append(item)
            if len(kept) >= 2:
                s[key] = kept

        # Clamp list sizes that exceed maximum density (max 6 items per slide).
        for key in ("bullets", "cards", "steps", "timeline", "pyramid", "items"):
            lst = s.get(key)
            if isinstance(lst, list) and len(lst) > 6:
                s[key] = lst[:6]

        out.append(s)
    return out


def validate_topic_and_sources(
    slides: List[Dict[str, Any]],
    brief: Optional[DeckBrief] = None,
) -> List[QAFinding]:
    """Validate that slides do not contain prohibited/excluded topics or ungrounded claims."""
    if not brief or not brief.excluded_concepts:
        return []

    findings: List[QAFinding] = []
    patterns = [re.compile(r'\b' + re.escape(e.lower()) + r'\b') for e in brief.excluded_concepts]

    for s in slides:
        idx = int(s.get("index") or 0)
        if s.get("layout") in ("title_slide", "closing_slide"):
            continue
        text = f"{s.get('action_title', '')} {s.get('content_brief', '')} {s.get('kicker', '')}".lower()
        matched = [e for e, p in zip(brief.excluded_concepts, patterns) if p.search(text)]
        if matched:
            findings.append(QAFinding(
                slide_index=idx,
                flags=["excluded_concept_present"],
                note=f"Slide addresses excluded topic: {', '.join(matched)}",
            ))

    return findings


def geometric_check(slides: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Deterministic geometric QA: check overlap, clipping, readability limits, and text overflow."""
    from .responsive_layout import SlideCanvas, measure_text_capacity
    violations: List[Dict[str, Any]] = []
    for idx, slide in enumerate(slides):
        canvas = SlideCanvas()
        # Register header region
        hx, hy, hw, hh = canvas.header_region()
        canvas.register_shape(name=f"header_s{idx+1}", left=hx, top=hy, width=hw, height=hh, shape_type="header")

        # Register body elements based on layout
        cards = slide.get("cards") or slide.get("items") or []
        bullets = slide.get("bullets") or []
        if cards and isinstance(cards, list):
            n_cards = max(1, min(len(cards), 4))
            cols = canvas.split_columns(n_cards)
            for c_idx, (cx, cy, cw, ch) in enumerate(cols):
                canvas.register_shape(
                    name=f"card_{c_idx+1}_s{idx+1}",
                    left=cx, top=cy, width=cw, height=ch,
                    shape_type="card",
                    font_size_pt=16,
                )
                if c_idx < len(cards) and isinstance(cards[c_idx], dict):
                    c_text = f"{cards[c_idx].get('headline', '')} {cards[c_idx].get('body', '')}"
                    m = measure_text_capacity(c_text, width_in=cw, height_in=ch, font_size_pt=16)
                    if m.is_overflowing:
                        violations.append({
                            "rule": "text_overflow",
                            "severity": "error",
                            "shape_name": f"card_{c_idx+1}_s{idx+1}",
                            "message": f"Card content overflows capacity (overflow ratio {m.overflow_ratio:.2f})",
                            "recommended_action": "compress_text_or_split_slide",
                            "slide_index": idx + 1,
                        })
        elif bullets and isinstance(bullets, list):
            bx, by, bw, bh = canvas.body_region()
            canvas.register_shape(
                name=f"bullets_s{idx+1}",
                left=bx, top=by, width=bw, height=bh,
                shape_type="text_box",
                font_size_pt=18,
            )
            all_b_text = "\n".join(str(b) for b in bullets)
            m = measure_text_capacity(all_b_text, width_in=bw, height_in=bh, font_size_pt=18)
            if m.is_overflowing:
                violations.append({
                    "rule": "text_overflow",
                    "severity": "error",
                    "shape_name": f"bullets_s{idx+1}",
                    "message": f"Bullet text overflows body capacity (overflow ratio {m.overflow_ratio:.2f})",
                    "recommended_action": "compress_text_or_split_slide",
                    "slide_index": idx + 1,
                })

        # Register footer region
        fx, fy, fw, fh = canvas.footer_region()
        canvas.register_shape(name=f"footer_s{idx+1}", left=fx, top=fy, width=fw, height=fh, shape_type="footer")

        v_list = canvas.check_collisions()
        for v in v_list:
            d = v.to_dict()
            d["slide_index"] = idx + 1
            violations.append(d)
    return violations


# ── LLM repair ─────────────────────────────────────────────────────────────


def llm_repair(
    slides: List[Dict[str, Any]],
    insights: InsightPool,
    *,
    findings: List[QAFinding],
) -> Tuple[List[Dict[str, Any]], List[float]]:
    """Run the QA LLM pass to rewrite flagged slides.

    Only sends slides that have findings — we send the whole deck as
    context (to catch cross-slide duplication) but the model is told to
    keep non-flagged slides unchanged.
    """
    if not findings:
        return slides, [1.0] * len(slides)

    finding_map = {f.slide_index: f.flags for f in findings}
    flagged_only = len(slides) > 10
    annotated = []
    for s in slides:
        idx = int(s.get("index") or 0)
        if flagged_only and idx not in finding_map:
            continue
        s_copy = dict(s)
        if idx in finding_map:
            s_copy["_qa_flags"] = finding_map[idx]
        annotated.append(s_copy)
        if flagged_only and len(annotated) >= 6:
            break

    if not annotated:
        return slides, [0.9] * len(slides)

    deck_json = json.dumps({"slides": annotated}, ensure_ascii=False)
    if len(deck_json) > 18000:
        # Trim to fewer slides cleanly rather than corrupting JSON via mid-string slicing
        while len(annotated) > 1 and len(deck_json) > 18000:
            annotated.pop()
            deck_json = json.dumps({"slides": annotated}, ensure_ascii=False)
    insights_json = insights.to_compact_json(max_chars=3000)

    result = llm_json.call_json(
        prompts.qa_system_prompt(),
        prompts.qa_user_prompt(deck_json, insights_json),
        temperature=0.2,
        max_tokens=4096,
        fallback=None,
        call_site="ppt_qa",
    )

    if not isinstance(result, dict):
        logger.warning("[apex_ppt.qa] LLM repair failed; returning lightly repaired slides")
        return slides, [0.7] * len(slides)

    fixed = result.get("fixed_deck") or {}
    if isinstance(fixed, dict) and isinstance(fixed.get("slides"), list):
        fixed_slides = fixed["slides"]
    elif isinstance(fixed, list):
        fixed_slides = fixed
    else:
        fixed_slides = []

    fixed_by_idx: Dict[int, Dict[str, Any]] = {}
    for fs in fixed_slides:
        if isinstance(fs, dict) and fs.get("index") is not None:
            try:
                fixed_by_idx[int(fs["index"])] = fs
            except (TypeError, ValueError):
                pass

    # Preserve our strict schema: re-run validation on fixed slides and
    # fall back to the original for anything that still fails.
    repaired: List[Dict[str, Any]] = []
    for pos, original in enumerate(slides):
        orig_idx = int(original.get("index") or (pos + 1))
        fixed_slide = fixed_by_idx.get(orig_idx)
        if fixed_slide is None and not flagged_only and pos < len(fixed_slides) and isinstance(fixed_slides[pos], dict):
            fixed_slide = fixed_slides[pos]
        if not isinstance(fixed_slide, dict):
            repaired.append(original)
            continue
        # Ensure layout/index not accidentally changed.
        fixed_slide["layout"] = original.get("layout", fixed_slide.get("layout"))
        fixed_slide["index"] = original.get("index", fixed_slide.get("index"))
        for key in ("data_notice", "generation_request", "generation_failed", "visual", "image_ref", "_plan_pos"):
            if key in original:
                fixed_slide[key] = original[key]
        if (original.get("generation_request") or {}).get("synthetic_data") and original.get("chart"):
            fixed_slide["chart"] = original["chart"]
        # Design metadata is owned by the variant selector, never by content repair.
        if original.get("layout_variant"):
            fixed_slide["layout_variant"] = original["layout_variant"]
        else:
            fixed_slide.pop("layout_variant", None)
        if validate_slide(fixed_slide):
            # Still bad — keep a merge so we at least get any title/bullet
            # improvements the model made.
            merged = dict(original)
            for k in ("action_title", "bullets", "insight", "speaker_notes"):
                if k in fixed_slide and fixed_slide[k]:
                    merged[k] = fixed_slide[k]
            repaired.append(merged)
        else:
            repaired.append(fixed_slide)

    raw_scores = result.get("confidence_scores") or []
    scores: List[float] = []
    for i in range(len(repaired)):
        try:
            v = float(raw_scores[i])
        except (IndexError, TypeError, ValueError):
            v = 0.9 if (i + 1) not in finding_map else 0.75
        v = max(0.0, min(1.0, v))
        scores.append(v)

    return repaired, scores


# ── Strict Grounding Check ─────────────────────────────────────────────────


def grounding_check(
    slides: List[Dict[str, Any]],
    context: Optional[Any],
) -> Tuple[List[Dict[str, Any]], List[str]]:
    """Strict grounding QA check.
    Removes ungrounded numeric tokens/bullets/cards and returns (surviving_slides, unverified).
    """
    if not context:
        return slides, []

    source_chunks = " ".join(c.text for c in getattr(context, "chunks", []))
    source_insights = ""
    if hasattr(context, "insights") and context.insights:
        try:
            source_insights = json.dumps(context.insights.to_compact_json(max_chars=5000))
        except Exception:
            source_insights = ""
    full_source = f"{source_chunks} {source_insights}"

    def norm(text: str) -> str:
        t = re.sub(r'[, \t\r\n]+', '', text.lower())
        for sym in ('₹', 'rs.', 'rs', 'inr', '$', '€', '£'):
            t = t.replace(sym, '')
        return t

    norm_source = norm(full_source)
    current_year = str(datetime.now().year)

    def extract_numeric_tokens(text: str) -> List[str]:
        cleaned = re.sub(
            r'\b(?:Q[1-4]|Quarter\s*[1-4]|Step\s*\d+|Phase\s*\d+|Slide\s*\d+)\b',
            '',
            text,
            flags=re.IGNORECASE,
        )
        pattern = re.compile(
            r'(?:[₹$€£]|(?:Rs\.?|INR)\s*)?\d+(?:[.,]\d+)*(?:\s*(?:%|percent|crore|cr|lakh|lac|bn|billion|mn|million|k|thousand))?',
            re.IGNORECASE,
        )
        tokens = []
        for m in pattern.finditer(cleaned):
            raw = m.group(0).strip()
            if not raw:
                continue
            has_symbol_or_unit = bool(
                re.search(
                    r'[₹$€£%]|(?:Rs\.?|INR|percent|crore|cr|lakh|lac|bn|billion|mn|million|k|thousand)',
                    raw,
                    re.IGNORECASE,
                )
            )
            digits_only = re.sub(r'\D', '', raw)
            if not digits_only or digits_only == current_year:
                continue
            if has_symbol_or_unit or '.' in raw or ',' in raw or len(digits_only) >= 2:
                tokens.append(raw)
        return tokens

    surviving_slides: List[Dict[str, Any]] = []
    unverified: List[str] = []

    # Source sentences used to top up a list that lost items to grounding,
    # so a slide is thinned rather than deleted (or left empty).
    _src_sentences: List[str] = []
    _src_seen: set = set()
    for _chunk in getattr(context, "chunks", []) or []:
        _text = str(getattr(_chunk, "text", "") or "")
        # Re-join lines wrapped by the PDF extractor so a sentence is not split
        # into fragments ("...replies in" / "seconds."); bullets/blank lines stay breaks.
        _text = re.sub(r"(?<![.!?:\n])\n(?![\n•*\-\u2022]|\s*\d+[.)]\s)", " ", _text)
        for _sent in re.split(r"(?<=[.!?])\s+|\n+", _text):
            _sent = re.sub(r"\s+", " ", _sent).strip(" -•*\t")
            _key = _sent.lower()
            if (40 <= len(_sent) <= 220 and _key not in _src_seen and _sent[:1].isupper()
                    and not _sent.lstrip().startswith(("{", "["))):
                _src_seen.add(_key)
                _src_sentences.append(_sent)
    # Overlapping chunks yield tail fragments of sentences seen in full elsewhere.
    _src_sentences = [x for x in _src_sentences
                      if not any(x is not y and _near_duplicate(x, y) and len(y) > len(x)
                                 for y in _src_sentences)]

    def _top_up(slide_obj: Dict[str, Any], existing: List[str], need: int) -> List[str]:
        if need <= 0 or not _src_sentences:
            return []
        stop = {"with", "from", "that", "this", "their", "about", "into", "across", "slide", "key"}
        words = set(re.findall(r"[a-z]{4,}", str(slide_obj.get("action_title") or "").lower())) - stop
        have = [str(x).strip() for x in existing]
        ranked = sorted(
            _src_sentences,
            key=lambda t: -len(words & set(re.findall(r"[a-z]{4,}", t.lower()))),
        )
        picked: List[str] = []
        for cand in ranked:
            if any(_near_duplicate(cand, h) for h in have):
                continue
            picked.append(cand)
            have.append(cand)
            if len(picked) >= need:
                break
        return picked

    def _strip_unsupported_sentences(text: str) -> str:
        keep = []
        for sent in re.split(r"(?<=[.!?])\s+", str(text or "")):
            bad = [t for t in extract_numeric_tokens(sent) if norm(t) not in norm_source]
            if bad:
                unverified.extend(bad)
            elif sent.strip():
                keep.append(sent.strip())
        return " ".join(keep)

    for s in slides:
        layout = str(s.get("layout", ""))
        role = str(s.get("role_in_arc", ""))
        if layout in ("title_slide", "section_divider") or role in ("cover", "agenda"):
            surviving_slides.append(s)
            continue

        slide_copy = dict(s)
        spec = LAYOUT_SPECS.get(layout, {})
        min_counts = spec.get("min_counts", {})

        # 1. Bullets
        if "bullets" in slide_copy and isinstance(slide_copy["bullets"], list):
            valid_bullets = []
            for b in slide_copy["bullets"]:
                b_str = str(b)
                tokens = extract_numeric_tokens(b_str)
                bad_tokens = [t for t in tokens if norm(t) not in norm_source]
                if bad_tokens:
                    unverified.extend(bad_tokens)
                else:
                    valid_bullets.append(b)
            min_b = min_counts.get("bullets", 0)
            if min_b > 0 and len(valid_bullets) < min_b:
                valid_bullets.extend(_top_up(slide_copy, [str(b) for b in valid_bullets], min_b - len(valid_bullets)))
            slide_copy["bullets"] = valid_bullets

        # 2. Cards
        if "cards" in slide_copy and isinstance(slide_copy["cards"], list):
            valid_cards = []
            for c in slide_copy["cards"]:
                if isinstance(c, dict):
                    card_text = " ".join([
                        str(c.get("headline", "")),
                        str(c.get("body", "")),
                        str(c.get("number", "")),
                        str(c.get("value", "")),
                    ])
                    tokens = extract_numeric_tokens(card_text)
                    bad_tokens = [t for t in tokens if norm(t) not in norm_source]
                    if not bad_tokens:
                        valid_cards.append(c)
                        continue
                    head_bad = [t for t in extract_numeric_tokens(
                        f"{c.get('headline', '')} {c.get('number', '')} {c.get('value', '')}")
                        if norm(t) not in norm_source]
                    if head_bad:
                        unverified.extend(head_bad)
                        continue
                    # Keep the card, minus the sentences carrying unsupported figures.
                    card = dict(c)
                    card["body"] = _strip_unsupported_sentences(card.get("body", ""))
                    if isinstance(card.get("bullets"), list):
                        card["bullets"] = [b for b in (_strip_unsupported_sentences(x) for x in card["bullets"]) if b]
                    if str(card.get("body") or "").strip() or card.get("bullets"):
                        valid_cards.append(card)
                else:
                    valid_cards.append(c)
            min_c = min_counts.get("cards", 0)
            if min_c > 0 and len(valid_cards) < min_c:
                for sent in _top_up(slide_copy, [str(x.get("body", "")) for x in valid_cards if isinstance(x, dict)],
                                    min_c - len(valid_cards)):
                    head = " ".join(re.sub(r"[^\w\s&-]", "", sent).split()[:4]).title()
                    valid_cards.append({"headline": head or "Source Insight", "body": sent})
            slide_copy["cards"] = valid_cards

        surviving_slides.append(slide_copy)

    for idx, s in enumerate(surviving_slides, start=1):
        s["index"] = idx

    return surviving_slides, unverified


# ── Orchestrator ───────────────────────────────────────────────────────────


def run_qa(
    slides: List[Dict[str, Any]],
    insights: InsightPool,
    *,
    run_llm_pass: bool = True,
    grounding: str = "open",
    context: Optional[Any] = None,
    brief: Optional[DeckBrief] = None,
) -> Tuple[List[Dict[str, Any]], QAReport]:
    """Run the full QA pipeline: check, light-repair, LLM-repair.

    Short-circuits the LLM pass when the deterministic layer found no
    problems. This keeps QA cheap on well-generated decks.
    """
    unverified_snippets: List[str] = []
    if grounding == "strict":
        slides, unverified_snippets = grounding_check(slides, context)

    findings = deterministic_check(slides)
    if brief:
        topic_findings = validate_topic_and_sources(slides, brief)
        findings.extend(topic_findings)

    # Always apply the lightweight repair even when the LLM pass is
    # disabled — it's pure trimming and can never make things worse.
    repaired = lightweight_repair(slides)

    # Re-check after lightweight repair to update findings.
    findings = deterministic_check(repaired)
    if brief:
        findings.extend(validate_topic_and_sources(repaired, brief))

    ran_llm = False
    if run_llm_pass and findings:
        repaired, scores = llm_repair(repaired, insights, findings=findings)
        ran_llm = True
        # Update findings after repair — some may have been resolved, new
        # ones may have been introduced (rare but possible).
        findings = deterministic_check(repaired)
        if brief:
            findings.extend(validate_topic_and_sources(repaired, brief))
    else:
        scores = [1.0 if all((f.slide_index != int(s.get("index") or 0)) for f in findings)
                  else 0.75 for s in repaired]

    geometric_violations = geometric_check(repaired)

    report = QAReport(
        findings=findings,
        confidence_scores=scores,
        deck_word_count=sum(word_count_of_slide(s) for s in repaired),
        layouts_used=sorted({str(s.get("layout", "")) for s in repaired if s.get("layout")}),
        llm_pass_ran=ran_llm,
        unverified=unverified_snippets,
        geometric_violations=geometric_violations,
    )
    return repaired, report
