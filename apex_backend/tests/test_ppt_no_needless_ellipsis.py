"""Slide text is only shortened when it cannot fit, and briefs never leak."""
from pptx import Presentation
from pptx.util import Inches

from app.features.ppt.apex_ppt import content
from app.features.ppt.apex_ppt.layouts_diagrams import _render_timeline
from app.features.ppt.apex_ppt.render_helpers import _clip_bullets_for_box, _fit_bullet_items
from app.features.ppt.apex_ppt.themes import get_theme

LONG = ("Naruto trains at the Ninja Academy, struggles to earn recognition from the village, "
        "and forms Team 7 with Sasuke and Sakura under the guidance of Kakashi Hatake.")


def test_long_bullet_is_kept_whole_when_box_has_room():
    kept, _ = _fit_bullet_items([LONG], width=Inches(2.2), height=Inches(2.24), size_pt=12)
    assert kept == [LONG]


def test_long_quadrant_bullet_is_kept_whole_when_box_has_room():
    kept, _ = _clip_bullets_for_box([LONG], width=Inches(5), height=Inches(1.6), size_pt=13)
    assert kept == [LONG]


def test_real_overflow_is_still_bounded():
    kept, _ = _fit_bullet_items([LONG * 5], width=Inches(2), height=Inches(0.8), size_pt=12)
    assert kept[0].endswith("…") and len(kept[0]) < len(LONG * 5)


def test_timeline_renders_six_complete_milestones():
    prs = Presentation()
    prs.slide_width, prs.slide_height = Inches(13.333), Inches(7.5)
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    items = [{"date": f"Era {i}", "title": f"Milestone {i}", "description": LONG} for i in range(1, 7)]
    _render_timeline(slide, {"action_title": "Story arc", "timeline": items}, get_theme(None))
    text = "\n".join(s.text_frame.text for s in slide.shapes if s.has_text_frame)
    assert "…" not in text
    assert text.count("Kakashi Hatake") == 6


def test_fallback_does_not_print_planner_instructions():
    brief = "Create a timeline with 5-6 milestones."
    for layout in ("timeline", "comparison", "kpi_dashboard", "process_flow", "title_body"):
        stub = content._safe_stub({"layout": layout, "action_title": "Story arc", "content_brief": brief})
        assert brief not in str(stub)


def test_workers_do_not_exceed_llm_slots(monkeypatch):
    monkeypatch.delenv("APEX_PPT_CONTENT_WORKERS", raising=False)
    monkeypatch.setenv("LLM_API_URL", "http://llm.internal:8000/chat/completions")
    monkeypatch.setenv("APEX_LLM_MAX_PARALLEL_TEXT_CALLS", "2")
    assert content._default_content_workers() == 2
