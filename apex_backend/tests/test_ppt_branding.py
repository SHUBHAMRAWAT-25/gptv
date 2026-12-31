"""Every slide of an NSE-branded deck shows the NSE logo with the 'NSE' wordmark beside it."""
import hashlib
import io

import pytest
from pptx import Presentation
from pptx.util import Inches

from app.features.ppt.apex_ppt import renderer as R
from app.features.ppt.apex_ppt.state import DeckState

N = "Notes."
SLIDES = [
    {"layout": "title_slide", "action_title": "NSE-GPT Overview", "subtitle": "Board briefing", "speaker_notes": N},
    {"layout": "title_bullets", "action_title": "Why it matters", "speaker_notes": N,
     "bullets": ["Colleagues search circulars in plain language.", "Answers cite the source document.",
                 "Processing stays on premise.", "Teams draft emails faster."]},
    {"layout": "bar_chart_slide", "action_title": "Usage is growing", "speaker_notes": N,
     "chart": {"categories": ["Q1", "Q2", "Q3"], "series": [{"name": "Users", "values": [10, 20, 30]}]}},
    {"layout": "swot_matrix", "action_title": "Strengths and risks", "speaker_notes": N,
     "swot": {"strengths": ["Secure"], "weaknesses": ["New"], "opportunities": ["Scale"], "threats": ["Adoption"]}},
    {"layout": "data_table", "action_title": "Rollout plan", "speaker_notes": N,
     "table": {"headers": ["Phase", "Teams"], "rows": [["Pilot", "Ops"], ["Wave 2", "Surveillance"]]}},
    {"layout": "closing_slide", "action_title": "Thank you", "takeaway": "Try NSE-GPT today.", "speaker_notes": N},
]


@pytest.mark.parametrize("theme", ["nse_indigo", "nse_blue", "nse_dark_blue", "nse_professional",
                                   "mckinsey_blue", "bcg_green", "bain_red", "corporate_neutral",
                                   "light_neutral", "dark_neutral", "startup_dark"])
def test_every_slide_has_logo_with_nse_wordmark(theme):
    slides = [dict(s, index=i) for i, s in enumerate(SLIDES, 1)]
    prs = Presentation(io.BytesIO(R.render_deck(DeckState(title="NSE-GPT", theme=theme, slides=slides))))
    logo = hashlib.sha1(open(R._ensure_nse_logo(), "rb").read()).hexdigest()
    for n, slide in enumerate(prs.slides, 1):
        logos = [s for s in slide.shapes if s.shape_type == 13 and hashlib.sha1(s.image.blob).hexdigest() == logo]
        marks = [s for s in slide.shapes if s.has_text_frame and s.text_frame.text.strip() == "NSE"]
        assert logos, f"{theme} slide {n}: no NSE logo"
        for lg in logos:
            assert any(abs(m.top - lg.top) < Inches(0.4) and 0 <= m.left - lg.left < Inches(1.2) for m in marks), \
                f"{theme} slide {n}: logo without the 'NSE' wordmark beside it"


def test_deck_saved_with_a_removed_theme_still_renders_in_the_default():
    slides = [dict(s, index=i) for i, s in enumerate(SLIDES, 1)]
    prs = Presentation(io.BytesIO(R.render_deck(DeckState(title="Old", theme="nse_corporate", slides=slides))))
    assert len(prs.slides) == len(SLIDES)
