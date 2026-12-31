"""Two-column, comparison and matrix cards are level, never too short, and centred."""
import io

import pytest
from pptx import Presentation
from pptx.util import Inches

from app.features.ppt.apex_ppt.renderer import render_deck
from app.features.ppt.apex_ppt.state import DeckState
from app.features.ppt.apex_ppt.themes import get_theme

SHORT = ["Low fees"]
MEDIUM = ["Clear ownership: Assign one owner to each workstream.",
          "Risk control: Check quality before every release.",
          "Review: Meet monthly to agree the next actions."]
LONG = [m + " Teams review progress every month and report the agreed actions to the steering group." for m in MEDIUM * 2]


def _slide(theme, data):
    return Presentation(io.BytesIO(render_deck(DeckState(title="T", theme=theme, slides=[data])))).slides[0]


def _cards(slide, theme):
    fill = get_theme(theme).card_color.lstrip("#")
    cards = [s for s in slide.shapes if s.shape_type == 1 and s.width > Inches(5) and s.width < Inches(6.5)
             and str(s.fill.fore_color.rgb) == fill]
    return sorted(cards, key=lambda s: (s.top, s.left))


def _two_column(left, right, layout="two_column"):
    return {"layout": layout, "action_title": "Models compared",
            "columns": [{"header": "A", "items": left}, {"header": "B", "items": right}]}


@pytest.mark.parametrize("theme", ["nse_indigo", "nse_blue", "dark_neutral"])
@pytest.mark.parametrize("layout", ["two_column", "comparison"])
def test_short_card_is_as_tall_as_its_neighbour(theme, layout):
    a, b = _cards(_slide(theme, _two_column(SHORT, MEDIUM, layout)), theme)
    assert a.height == b.height and a.top == b.top


@pytest.mark.parametrize("theme", ["nse_indigo", "nse_blue"])
def test_very_short_content_has_a_minimum_height_and_is_centred(theme):
    slide = _slide(theme, _two_column(SHORT, SHORT))
    card, _ = _cards(slide, theme)
    assert card.height >= Inches(3)
    region_middle = Inches(4.22)          # between the title and the footer
    assert abs(card.top + card.height / 2 - region_middle) < Inches(0.1)
    text = next(s for s in slide.shapes if s.has_text_frame and s.text_frame.text == "Low fees")
    body_middle = card.top + (Inches(0.6) + card.height) / 2
    assert abs(text.top + text.height / 2 - body_middle) < Inches(0.05)


@pytest.mark.parametrize("theme", ["nse_indigo", "nse_blue"])
@pytest.mark.parametrize("data", [
    _two_column(LONG, LONG),
    {"layout": "swot_matrix", "action_title": "Risks",
     "swot": {k: LONG for k in ("strengths", "weaknesses", "opportunities", "threats")}},
])
def test_long_content_stays_inside_its_card_and_above_the_footer(theme, data):
    slide = _slide(theme, data)
    cards = _cards(slide, theme)
    assert cards and max(c.top + c.height for c in cards) <= Inches(6.81)
    for text in (s for s in slide.shapes if s.has_text_frame and "report" in s.text_frame.text or
                 s.has_text_frame and "ownership" in s.text_frame.text):
        assert any(c.left <= text.left and c.top <= text.top and
                   text.top + text.height <= c.top + c.height for c in cards)


@pytest.mark.parametrize("theme", ["nse_indigo", "nse_blue", "bcg_green"])
def test_gap_between_title_and_cards_is_the_same_for_short_and_long_content(theme):
    def gap_and_logo(items):
        slide = _slide(theme, _two_column(items, items))
        title = next(s for s in slide.shapes if s.has_text_frame and s.text_frame.text == "Models compared")
        logo = next(s for s in slide.shapes if s.shape_type == 13)
        return _cards(slide, theme)[0].top - title.top, logo.top, title.top

    short_gap, short_logo, short_title = gap_and_logo(SHORT)
    long_gap, long_logo, long_title = gap_and_logo(LONG)
    assert abs(short_gap - long_gap) < Inches(0.02)
    assert short_logo == long_logo
    assert short_title > long_title
