"""Regression tests for explicit slide counts, sample data and requested visuals."""
import copy
import io
import logging
from types import SimpleNamespace

import pytest
from pptx import Presentation
import apex_backend.libs.llm as llm_client

from apex_backend.core.logging.structured_logging import _StdoutStderrRedirector
from apex_backend.libs.apex_ppt import content, llm_json, operations, pipeline, planner, profile, renderer, requirements
from apex_backend.libs.apex_ppt.context import AssembledContext, InsightPool
from apex_backend.libs.apex_ppt.state import DeckState, SessionState

QUERY = ("Create a 20-slide executive briefing about AI platform evaluation. Cover accuracy, "
         "latency, security, cost, and recommendations. feed imaginary data add grahs and supporting imge")


def empty_context():
    return AssembledContext([], {}, InsightPool(), 0, "")


def sample_dataset():
    return {"quantitative_facts": ["Platform A accuracy is 91% in the fictional scenario."],
            "key_claims": ["The sample compares fictional alternatives."], "topics": ["accuracy", "latency"],
            "tabular_data": [{"title": "Accuracy (%)", "headers": ["Platform", "Accuracy (%)"],
                              "rows": [["Platform A", 91], ["Platform B", 87], ["Platform C", 89]]}]}


@pytest.mark.parametrize("text", ["20-slide", "20 slides", "20 slide", "20-page", "20\u2011slide", "20\u2013slide"])
@pytest.mark.parametrize("model_result", [None, {"slide_count": 5, "depth": "summary"},
                                         {"slide_count": 20, "depth": "summary"}])
def test_explicit_twenty_overrides_provider_defaults(monkeypatch, text, model_result):
    monkeypatch.setenv("LLM_API_URL", "https://api.groq.com/openai/v1/chat/completions")
    monkeypatch.setenv("APEX_PPT_MAX_SLIDES", "6")
    monkeypatch.setattr(profile.llm_json, "call_json", lambda *a, **kw: model_result)
    result = profile.profile_request(f"Create a {text} executive briefing")
    assert result.slide_count == 20
    assert result.depth == "deep_dive"


def test_inferred_count_still_respects_default_limit(monkeypatch):
    monkeypatch.setenv("APEX_PPT_MAX_SLIDES", "6")
    monkeypatch.setattr(profile.llm_json, "call_json", lambda *a, **kw: None)
    assert profile.profile_request("Create a detailed presentation").slide_count <= 6


def test_authorized_sample_dataset_is_shared_and_labeled(monkeypatch):
    dataset = sample_dataset()
    dataset["tabular_data"].append({"title": "Recommendations", "headers": ["Platform", "Use case"],
                                    "rows": [["Platform A", "Production"], ["Platform B", "Research"]]})
    monkeypatch.setattr(requirements.llm_json, "call_json", lambda *a, **kw: dataset)
    original = empty_context()
    result = requirements.prepare_sample_context(original, requirements.parse_requirements(QUERY))
    assert result.insights.tabular_data[0]["rows"][0][1] == 91
    assert requirements.SAMPLE_LABEL in result.full_text_preview
    assert not original.chunks and original.insights.is_empty()


@pytest.mark.parametrize("query", ["Use real data and charts", "Without imaginary data", "Do not invent synthetic data"])
def test_no_sample_data_without_authorization(monkeypatch, query):
    def forbidden(*a, **kw):
        pytest.fail("No sample-data model call should occur")
    monkeypatch.setattr(requirements.llm_json, "call_json", forbidden)
    ctx = empty_context()
    assert requirements.prepare_sample_context(ctx, requirements.parse_requirements(query)) is ctx


def test_failed_sample_generation_is_an_error(monkeypatch):
    monkeypatch.setattr(requirements.llm_json, "call_json", lambda *a, **kw: None)
    with pytest.raises(ValueError, match="Sample data generation failed"):
        requirements.prepare_sample_context(empty_context(), requirements.parse_requirements(QUERY))


def test_error_response_is_not_retried_as_bad_json(monkeypatch):
    calls = []
    monkeypatch.setattr(llm_json, "chat", lambda *a, **kw: calls.append(kw) or "[ERROR] Invalid argument")
    assert llm_json.call_json("system", "user") is None
    assert len(calls) == 1





def test_sample_chart_edit_retains_dataset_and_label(monkeypatch):
    chart = requirements._table_chart(sample_dataset()["tabular_data"][0])
    slide = {"layout": "bar_chart_slide", "chart": chart,
             "action_title": "Illustrative accuracy helps compare the fictional platform alternatives",
             "source_anchors": ["Shared illustrative accuracy dataset"], "data_notice": requirements.SAMPLE_LABEL}
    deck = DeckState(slides=[slide], generation_request=requirements.parse_requirements(QUERY))
    monkeypatch.setattr(operations.content_mod, "generate_all_slides", lambda plan, *a, **kw:
        ([content._merge_plan_and_content(plan.slides[0], {"chart": {"series": [{"values": [999]}]}})], []))
    result = operations.enrich_slide(deck, 1, empty_context())
    assert result.slides[0]["chart"]["series"] == chart["series"]
    assert result.slides[0]["data_notice"] == requirements.SAMPLE_LABEL
    assert result.slides[0]["generation_request"]["synthetic_data"]


def test_diagram_under_image_ref_is_normalized():
    slide = {"layout": "image_left_text_right", "image_ref": {
        "title": "Architecture", "nodes": [{"label": "Inference", "description": "Process a request"}]}}
    content._normalize_merged_slide(slide)
    assert slide["visual"]["nodes"][0]["label"] == "Inference"
    assert "image_ref" not in slide


@pytest.mark.parametrize("count", [1, 4, 7])
def test_timeline_labels_stay_on_canvas(count):
    data = {"layout": "timeline", "action_title": "Sequence implementation milestones to deliver value while managing rollout risk",
            "timeline": [{"date": f"Month {i + 1}", "title": "Implementation milestone",
                          "description": "Validate performance, security and cost before expanding the implementation."}
                         for i in range(count)]}
    prs = Presentation(io.BytesIO(renderer.render_deck(DeckState(theme="nse_indigo", slides=[data]))))
    for shape in prs.slides[0].shapes:
        assert shape.left >= 0
        assert shape.left + shape.width <= prs.slide_width


def test_fishbone_connector_coordinates_are_valid_integers():
    data = {"layout": "fishbone_diagram", "action_title": "Several causes explain the complexity of selecting an appropriate platform",
            "fishbone": {"effect": "Selection complexity", "bones": [
                {"name": f"Cause {i}", "causes": ["Performance", "Security", "Cost"]} for i in range(5)]}}
    prs = Presentation(io.BytesIO(renderer.render_deck(DeckState(theme="nse_indigo", slides=[data]))))
    # Reading geometry fails on invalid decimal EMU values in connectors.
    assert all(isinstance(shape.left, int) for shape in prs.slides[0].shapes)


@pytest.mark.parametrize("theme", ["nse_indigo", "mckinsey_blue"])
def test_supporting_illustration_and_sample_labels_render(theme):
    data = {"layout": "image_left_text_right", "action_title": "Evaluation gates align the platform decision with measurable business requirements",
            "bullets": ["Define the business requirement and document the evaluation evidence." for _ in range(5)],
            "visual": {"title": "Evaluation workflow", "nodes": [
                {"label": label, "description": "Use the shared evaluation criteria."}
                for label in ("Measure accuracy", "Validate security", "Compare cost")]},
            "speaker_notes": "A conceptual illustration accompanies the discussion."}
    requirements.finalize_content([data], {"synthetic_data": True})
    before = copy.deepcopy(data)
    ppt = Presentation(io.BytesIO(renderer.render_deck(DeckState(theme=theme, slides=[data]))))
    text = "\n".join(s.text for s in ppt.slides[0].shapes if s.has_text_frame)
    assert "Measure accuracy" in text and "Compare cost" in text
    assert requirements.SAMPLE_LABEL in text
    assert "placeholder" not in text and "Renderer error:" not in text
    assert requirements.SAMPLE_LABEL in ppt.slides[0].notes_slide.notes_text_frame.text
    assert data == before
