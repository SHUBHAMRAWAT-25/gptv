"""Sparse slides fill the body, text is never cut with "...", repeated
fragments are dropped, and every cover shows the exchange identity (no "v1")."""
import io

import pytest
from pptx import Presentation

from apex_backend.libs.apex_ppt.layout_engine import plan_slide
from apex_backend.libs.apex_ppt.qa import lightweight_repair
from apex_backend.libs.apex_ppt.renderer import render_deck
from apex_backend.libs.apex_ppt.schemas import trim_words
from apex_backend.libs.apex_ppt.state import DeckState
from apex_backend.libs.apex_ppt.themes import get_theme


def test_trim_words_keeps_whole_sentences_without_ellipsis():
    text = "You type a question in plain English, attach a file if you need to, and it replies in seconds."
    assert trim_words(text, 18) == text
    assert "..." not in trim_words("one two three four five six seven eight nine ten " * 5, 12)


def test_repeated_tail_fragment_is_dropped():
    slide = {"layout": "title_bullets", "bullets": [
        "Think of NSE-GPT as a helpful colleague who reads very fast.",
        "You type a question in plain English, attach a file if you need to, and it replies in seconds.",
        "English, attach a file if you need to, and it replies in seconds.",
        "If you can write an email, you can use NSE-GPT."]}
    out = lightweight_repair([slide])[0]["bullets"]
    assert len(out) == 3 and not any(b.endswith("...") for b in out)


@pytest.mark.parametrize("layout,key,variant", [
    ("executive_summary", "cards", "vertical_insights"),
    ("title_bullets", "bullets", None),
])
def test_sparse_slide_fills_most_of_the_body(layout, key, variant):
    items = ([{"headline": "Ease of Use", "body": "Simplifies daily tasks."},
              {"headline": "Speed", "body": "Replies in seconds."},
              {"headline": "Access", "body": "Open to all colleagues."}]
             if key == "cards" else ["Short point one.", "Short point two.", "Short point three."])
    data = {"layout": layout, "action_title": "Key takeaways", key: items}
    if variant:
        data["layout_variant"] = variant
    plan = plan_slide(data, get_theme("bain_red"))
    bottom = max(e.box.bottom for e in plan.elements)
    assert bottom - plan.body.y >= 0.75 * plan.body.h


@pytest.mark.parametrize("theme", ["bain_red", "bcg_green", "dark_neutral", "nse_blue", "nse_indigo"])
def test_cover_shows_exchange_identity_not_version(theme):
    deck = DeckState(title="NSE-GPT", theme=theme, audience="technical",
                     slides=[{"layout": "title_slide", "action_title": "NSE-GPT Overview", "subtitle": "x"}])
    texts = [s.text_frame.text for s in Presentation(io.BytesIO(render_deck(deck))).slides[0].shapes
             if s.has_text_frame]
    joined = " | ".join(texts)
    assert "| v" not in joined
    assert "National Stock Exchange of India".lower() in joined.lower()
    assert any(t.startswith("National Stock Exchange of India  ·") for t in texts)
    assert "Prepared for technical" in texts
