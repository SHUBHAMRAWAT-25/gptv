"""Offline regression coverage for semantic layouts and persisted compositions."""
import copy
import io
import time
from types import SimpleNamespace

import pytest
from pptx import Presentation

from apex_backend.libs.apex_ppt import operations, pipeline, planner, qa, renderer
from apex_backend.libs.apex_ppt.context import AssembledContext, InsightPool
from apex_backend.libs.apex_ppt.layout_variants import assign_variants, get_variants
from apex_backend.libs.apex_ppt.profile import Profile
from apex_backend.libs.apex_ppt.state import DeckState, SessionState, clone_deck
from apex_backend.libs.apex_ppt.themes import all_theme_names, get_theme


def slide_data(layout="executive_summary", count=3):
    return {
        "index": 1, "layout": layout,
        "action_title": "Evaluate AI platforms against measurable business requirements",
        "lead": "Balance accuracy, latency, security and operating cost.",
        "cards": [{"headline": f"Finding {i}", "body": f"Evidence {i} supports the evaluation."}
                  for i in range(count)],
        "speaker_notes": "Present the evidence and explain the recommendation.",
    }


def context():
    return AssembledContext(chunks=[], idf={}, insights=InsightPool(),
                            total_chars=0, full_text_preview="")


def test_selector_is_reproducible_varied_and_preserves_content():
    slides = [slide_data() for _ in range(6)]
    before = copy.deepcopy(slides)
    selected = assign_variants(slides, "nse_indigo", seed=0)
    assert slides == before
    assert selected == assign_variants(slides, "nse_indigo", seed=0)
    assert selected != assign_variants(slides, "nse_indigo", seed=1)
    variants = [s["layout_variant"] for s in selected]
    assert len(set(variants)) == 2
    assert all(a != b for a, b in zip(variants, variants[1:]))
    assert [{k: v for k, v in s.items() if k != "layout_variant"} for s in selected] == before
    assert assign_variants(selected, "nse_indigo", seed=9) == selected


def test_dense_content_prefers_wider_rows():
    slide = slide_data()
    slide["cards"][0]["body"] = "Detailed evidence. " * 30
    assert assign_variants([slide], "nse_indigo")[0]["layout_variant"] == "vertical_insights"


def test_only_implemented_themes_and_layouts_are_enabled():
    for theme in all_theme_names():
        assert get_variants("executive_summary", theme) == ["numbered_insights", "vertical_insights"]
        assert assign_variants([slide_data()], theme)[0]["layout_variant"] in get_variants("executive_summary", theme)
    assert get_variants("bar_chart_slide", "nse_indigo") == []
    assert get_variants("unknown", "nse_indigo") == []


def test_state_clone_serialization_and_undo_preserve_design():
    deck = DeckState(theme="nse_indigo", design_seed=3, bg_style="dark",
                     slides=assign_variants([slide_data()], "nse_indigo", seed=3))
    session = SessionState()
    session.set_active_deck(deck, "initial generation")
    edited = clone_deck(deck)
    edited.slides[0]["cards"][0]["body"] = "Updated evidence."
    session.commit(edited, "edit content")
    assert deck.slides[0]["cards"][0]["body"] != "Updated evidence."
    assert session.undo()
    assert session.active_deck.to_dict() == deck.to_dict()
    assert DeckState.from_dict({"theme": "nse_indigo"}).design_seed == 0
    assert DeckState.from_dict({"theme": "nse_indigo"}).bg_style == "auto"


@pytest.mark.parametrize("background", ["auto", "dark", "light", "brand", "neon"])
def test_background_does_not_replace_explicit_theme(background):
    # Merged Apex: the wizard sends template + bg_style; the backend keeps both as sent.
    from apex_backend.models import PptOptions
    opts = PptOptions(template="nse_corporate", bg_style=background)
    assert (opts.template, opts.bg_style, pipeline._layout_bias(opts)) == ("nse_corporate", background, "auto")


def test_planner_receives_layout_style_bias(monkeypatch):
    # Merged Apex keeps its own layout de-duplication; the wizard's layout style
    # reaches the planner prompt.
    seen = {}
    def fake(system, user, **kw):
        seen["user"] = user
        return None
    monkeypatch.setattr(planner.llm_json, "call_json", fake)
    planner.plan_deck("Create a 6 slide briefing", context(), Profile(slide_count=6),
                      layout_bias="data", requested_theme="nse_indigo")
    assert "LAYOUT STYLE BIAS (data)" in seen["user"]


def test_same_layout_replacement_preserves_variant(monkeypatch):
    original = slide_data()
    original["layout_variant"] = "vertical_insights"
    deck = DeckState(theme="nse_indigo", slides=[original])
    monkeypatch.setattr(operations.content_mod, "generate_all_slides",
                        lambda *a, **kw: ([slide_data()], []))
    updated = operations.enrich_slide(deck, 1, context())
    assert updated.slides[0]["layout_variant"] == "vertical_insights"
    changed = operations.change_layout(deck, 1, "three_column_cards", context())
    assert "layout_variant" not in changed.slides[0]


def test_qa_cannot_drop_or_change_design_metadata(monkeypatch):
    original = slide_data()
    original["layout_variant"] = "vertical_insights"
    fixed = slide_data()
    fixed["layout_variant"] = "numbered_insights"
    monkeypatch.setattr(qa.llm_json, "call_json", lambda *a, **kw: {"fixed_deck": {"slides": [fixed]}})
    monkeypatch.setattr(qa, "validate_slide", lambda s: [])
    repaired, _ = qa.llm_repair([original], InsightPool(),
                               findings=[qa.QAFinding(slide_index=1, flags=["shallow_slide"])])
    assert repaired[0]["layout_variant"] == "vertical_insights"


def test_generation_assigns_variants_after_qa(monkeypatch):
    slides = [slide_data(), slide_data()]
    plan = planner.NarrativePlan("AI platform evaluation", "", "SCR", "", "", "",
                                  "nse_indigo", slides)
    monkeypatch.setattr(pipeline.profile_mod, "profile_request", lambda *a, **kw: Profile(slide_count=2))
    monkeypatch.setattr(pipeline.planner, "plan_deck", lambda *a, **kw: plan)
    monkeypatch.setattr(pipeline.content_mod, "generate_all_slides", lambda *a, **kw: (slides, []))
    monkeypatch.setattr(pipeline.qa_mod, "run_qa", lambda *a, **kw: (copy.deepcopy(slides), qa.QAReport()))
    monkeypatch.setattr(pipeline, "_build_result", lambda **kw: kw)
    session = SessionState()
    pipeline._handle_generate_new("AI briefing", session, context(),
        SimpleNamespace(requested_theme="nse_indigo"),
        pipeline.PipelineCallbacks(), [], time.time(), options={"bg_style": "brand"})
    assert session.active_deck.design_seed == 0
    assert session.active_deck.bg_style == "brand"
    # Merged Apex appends a closing slide, which has no visual variant.
    content = [s for s in session.active_deck.slides if s.get("layout") != "closing_slide"]
    assert len({s["layout_variant"] for s in content}) == 2


@pytest.mark.parametrize("layout", ["executive_summary", "three_column_cards"])
def test_registered_variants_produce_distinct_geometry_and_keep_notes(layout):
    geometries = []
    for variant in get_variants(layout, "nse_indigo"):
        data = slide_data(layout)
        data["layout_variant"] = variant
        deck = DeckState(title="AI evaluation", theme="nse_indigo", slides=[data])
        before = copy.deepcopy(deck.to_dict())
        prs = Presentation(io.BytesIO(renderer.render_deck(deck)))
        assert deck.to_dict() == before
        slide = prs.slides[0]
        texts = [s.text for s in slide.shapes if s.has_text_frame]
        assert not any("Renderer error:" in text for text in texts)
        for card in data["cards"]:
            assert card["headline"] in texts
            assert card["body"] in texts
        assert slide.notes_slide.notes_text_frame.text == data["speaker_notes"]
        geometries.append([(s.text, s.left, s.top, s.width, s.height)
                           for s in slide.shapes if s.has_text_frame])
    assert geometries[0] != geometries[1]


@pytest.mark.parametrize("count", [0, 1, 3, 6])
def test_stacked_rows_stay_within_slide(count):
    data = slide_data(count=count)
    data["layout_variant"] = "vertical_insights"
    prs = Presentation(io.BytesIO(renderer.render_deck(DeckState(theme="nse_indigo", slides=[data]))))
    for shape in prs.slides[0].shapes:
        assert shape.width > 0 and shape.height > 0
        assert shape.left >= 0 and shape.top >= 0
        assert shape.left + shape.width <= prs.slide_width
        assert shape.top + shape.height <= prs.slide_height
