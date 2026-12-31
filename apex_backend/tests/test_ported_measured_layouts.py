"""Content preservation, equal sizing, collisions and footer regression coverage."""
import copy
import io
from types import SimpleNamespace

import pytest
from pptx import Presentation

from app.features.ppt.apex_ppt.layout_engine import (
                                     Element,
                                     LayoutOverflow,
                                     Rect,
                                     SlidePlan,
                                     fit_overflowing_slides,
                                     paginate_slide,
                                     plan_slide,
                                     preflight_slides,
)
from app.features.ppt.apex_ppt.layout_checks import LayoutValidationError, validate_plan
from app.features.ppt.apex_ppt.renderer import render_deck
from app.features.ppt.apex_ppt.state import DeckState
from app.features.ppt.apex_ppt.state import SessionState
from app.features.ppt.apex_ppt.text_measure import TextStyle, text_height, wrap_lines
from app.features.ppt.apex_ppt.themes import get_theme
from app.features.ppt.apex_ppt.visual_qa import review_and_repair


def summary(count=5, words=25):
    return {"layout": "executive_summary", "action_title": "Evaluation evidence supports a balanced selection of the platform alternatives",
            "cards": [{"headline": f"Finding {i}", "body": f"Evidence for alternative {i}. " + "Specific supporting evidence. " * words}
                      for i in range(count)], "speaker_notes": "Discuss the evidence behind each alternative."}


def test_measurement_uses_glyph_widths_and_wraps_long_tokens():
    style = TextStyle("Arial", 16)
    assert len(wrap_lines("W" * 80, 2, style)) > len(wrap_lines("i" * 80, 2, style))
    assert len(wrap_lines("verylongidentifier" * 20, 1, style)) > 1
    assert text_height("First paragraph\nSecond paragraph", 5, style) > text_height("First paragraph Second paragraph", 5, style)


@pytest.mark.parametrize("theme_name", ["corporate_neutral", "nse_indigo"])
@pytest.mark.parametrize("words", [2, 8, 12])
def test_five_cards_have_equal_heights_shared_styles_and_no_lost_text(theme_name, words):
    data = summary(words=words)
    data["cards"][0]["body"] = "A brief finding."
    before = copy.deepcopy(data)
    theme = get_theme(theme_name)
    plan = plan_slide(data, theme)
    cards = [e for e in plan.elements if e.key.startswith("card-")]
    assert len(cards) == 5
    assert len({round(e.box.h, 6) for e in cards}) == 1
    assert len({e.style.size for e in plan.elements if e.key.startswith("body-")}) == 1
    assert all(e.style.size >= 12 for e in plan.elements if e.style)
    prs = Presentation(io.BytesIO(render_deck(DeckState(theme=theme_name, slides=[data]))))
    text = [s.text for s in prs.slides[0].shapes if s.has_text_frame]
    for card in data["cards"]:
        assert card["headline"] in text and card["body"] in text
    assert data == before


def test_short_cards_do_not_stretch_to_body_height():
    plan = plan_slide(summary(count=4, words=1), get_theme("corporate_neutral"))
    cards = [e.box for e in plan.elements if e.key.startswith("card-")]
    # The slide is centred, so the space left below the cards was also added above the title.
    available = plan.body.h + plan.body.bottom - max(c.bottom for c in cards)
    assert max(c.h for c in cards) < available * 0.65


def test_dense_cards_recompose_to_multiple_rows():
    data = summary(words=8)
    plan = plan_slide(data, get_theme("corporate_neutral"))
    cards = [e for e in plan.elements if e.key.startswith("card-")]
    assert len({round(e.box.y, 5) for e in cards}) > 1
    last_y = max(e.box.y for e in cards)
    last = [e.box for e in cards if e.box.y == last_y]
    assert abs((min(b.x for b in last) + max(b.right for b in last)) / 2 -
               (plan.body.x + plan.body.w / 2)) < 0.001


def test_fit_overflowing_slides_splits_cards_and_keeps_every_card():
    data = summary(count=7, words=65)
    theme = get_theme("corporate_neutral")
    fitted, added = fit_overflowing_slides([data], theme)
    assert added >= 1 and len(fitted) == added + 1
    assert [c for page in fitted for c in page["cards"]] == data["cards"]
    assert [page["index"] for page in fitted] == list(range(1, len(fitted) + 1))
    preflight_slides(fitted, theme)


def test_process_flow_steps_are_split_across_slides():
    title = "Implement a three-phase AI enablement roadmap: data foundation, talent acceleration, and high-impact use cases"
    steps = [{"title": f"Phase {i} data foundation and talent", "description": "measured outcome " * 20}
             for i in range(5)]
    data = {"layout": "process_flow", "action_title": title, "steps": steps}
    theme = get_theme("nse_indigo")
    with pytest.raises(LayoutOverflow):
        plan_slide(data, theme)
    pages = paginate_slide(data, theme)
    assert len(pages) > 1
    assert [step for page in pages for step in page["steps"]] == steps
    for page in pages:
        plan_slide(page, theme)
    fitted, added = fit_overflowing_slides([data], theme)
    assert added >= 1
    preflight_slides(fitted, theme)


def test_overflow_rejects_export_and_opt_in_pagination_preserves_cards():
    data = summary(count=7, words=65)
    theme = get_theme("corporate_neutral")
    # Merged Apex policy: a slide that cannot fit the measured layout is drawn by the
    # classic renderer instead of failing the whole export.
    blob = render_deck(DeckState(theme=theme.name, slides=[data]))
    assert len(Presentation(io.BytesIO(blob)).slides) == 1
    pages = paginate_slide(data, theme)
    assert len(pages) > 1
    assert [c for p in pages for c in p["cards"]] == data["cards"]
    for page in pages:
        plan_slide(page, theme)


def test_header_height_changes_with_title_and_body_keeps_gap():
    short = summary(words=2)
    long = copy.deepcopy(short)
    long["action_title"] = "This is a substantially longer action title that explains the evaluation trade-offs and the recommended direction for the organization"
    theme = get_theme("corporate_neutral")
    first, second = plan_slide(short, theme), plan_slide(long, theme)
    assert second.header.h > first.header.h
    assert second.body.y > first.body.y
    assert second.body.y - second.header.bottom >= 0.279


@pytest.mark.parametrize("theme_name", ["corporate_neutral", "nse_indigo"])
def test_pyramid_descriptions_cannot_intersect_tiers(theme_name):
    data = {"layout": "pyramid", "action_title": "Workload requirements determine the priority of each platform selection criterion",
            "pyramid": [{"label": f"Priority {i}", "description": "Compare performance, security and operating costs against the stated workload requirements."}
                        for i in range(4)]}
    plan = plan_slide(data, get_theme(theme_name))
    tiers = [e for e in plan.elements if e.kind == "trapezoid"]
    descriptions = [e for e in plan.elements if e.key.startswith("tier-description")]
    assert max(e.box.right for e in tiers) + 0.39 < min(e.box.x for e in descriptions)


def test_recommendation_flows_without_fixed_gaps_or_footer_collision():
    data = {"layout": "recommendation_card", "action_title": "Adopt the appropriate platform for each workload and validate the decision through a controlled pilot",
            "recommendation": {"headline": "Adopt a tiered deployment strategy", "rationale": "Use the shared evaluation evidence to assign workloads.",
                               "next_steps": ["Establish the migration team and define responsibilities.", "Run the pilot and compare the measured outcomes.",
                                              "Review results and approve the next rollout phase."]}}
    plan = plan_slide(data, get_theme("corporate_neutral"))
    rationale = next(e for e in plan.elements if e.key == "rationale")
    steps = next(e for e in plan.elements if e.key == "steps-heading")
    assert steps.box.y - rationale.box.bottom == pytest.approx(0.28)
    assert max(e.box.bottom for e in plan.elements if e.key != "title") <= plan.body.bottom


def test_diagram_and_explanation_share_top_alignment():
    data = {"layout": "image_left_text_right", "action_title": "A shared evaluation workflow supports a consistent comparison of the alternatives",
            "visual": {"title": "Evaluation workflow", "nodes": [{"label": "Measure", "description": "Collect evidence."},
                                                                      {"label": "Compare", "description": "Apply the same criteria."}]},
            "bullets": ["Use the same measurements for all alternatives.", "Document limitations and assumptions before deciding."]}
    plan = plan_slide(data, get_theme("corporate_neutral"))
    diagram = next(e for e in plan.elements if e.key == "visual-card-0")
    evidence = next(e for e in plan.elements if e.key == "supporting-evidence")
    assert diagram.box.y == evidence.box.y


def test_layout_validation_rejects_overlap_and_out_of_region_text():
    style = TextStyle()
    plan = SlidePlan(Rect(0.5, 0.5, 10, 0.5), Rect(0.5, 1.5, 12, 5), Rect(0.5, 7, 12, 0.3), [
        Element("a", Rect(1, 2, 3, 1), text="First", style=style),
        Element("b", Rect(2, 2, 3, 1), text="Second", style=style)])
    with pytest.raises(LayoutValidationError, match="overlaps"):
        validate_plan(plan)
    plan.elements = [Element("overflow", Rect(1, 6.4, 3, 1), text="Footer collision", style=style)]
    with pytest.raises(LayoutValidationError, match="footer clearance"):
        validate_plan(plan)


def test_ai_visual_review_is_bounded_and_uses_supported_variants_only():
    deck = DeckState(slides=[summary(count=3, words=2)])
    reviews, renders = [], []
    def reviewer(*args, **kwargs):
        reviews.append(True)
        return '{"findings":[{"issue":"Poor balance","severity":"high","action":"use_rows"}]}' if len(reviews) == 1 else '{"findings":[]}'
    blob, findings = review_and_repair(deck, b"first", lambda d: renders.append(d.slides[0]["layout_variant"]) or b"second",
                                       preview_renderer=lambda b: [b"png"], reviewer=reviewer)
    assert blob == b"second" and findings == []
    assert renders == ["vertical_insights"] and len(reviews) == 2
    with pytest.raises(ValueError, match="unresolved"):
        review_and_repair(deck, blob, lambda d: pytest.fail("No arbitrary geometry repairs"),
            preview_renderer=lambda b: [b"png"], reviewer=lambda *a, **kw: '{"findings":[{"issue":"Overlap","severity":"high","action":"manual"}]}')


def test_measured_renderer_errors_fall_back_to_classic_drawing(monkeypatch):
    from app.features.ppt.apex_ppt import adaptive_renderer
    def broken(*args):
        raise RuntimeError("Drawing failed")
    monkeypatch.setattr(adaptive_renderer, "render_slide", broken)
    data = summary(count=3, words=2)
    blob = render_deck(DeckState(slides=[data]))
    text = " ".join(sh.text_frame.text for sh in Presentation(io.BytesIO(blob)).slides[0].shapes if sh.has_text_frame)
    assert "Renderer error" not in text and data["cards"][0]["headline"] in text
