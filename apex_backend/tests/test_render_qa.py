"""
Comprehensive unit tests for the PPT render_qa and qa_repair feedback loop.
"""

import io
import os
import sys
import unittest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import pptx
from pptx.util import Inches, Pt
from pptx.enum.shapes import MSO_SHAPE

from app.features.ppt.apex_ppt.render_qa import (
    DefectCategory,
    DefectSeverity,
    PostRenderQAReport,
    QAGateStatus,
    SlideFinding,
    compare_slide_text,
    extract_expected_numeric_tokens,
    inspect_pptx_shapes,
    normalize_text_tokens,
)
from app.features.ppt.apex_ppt.qa_repair import (
    _get_nested_field,
    _set_nested_field,
    validate_and_apply_patch,
)
from app.features.ppt.apex_ppt.state import DeckState, clone_deck


class TestRenderQA(unittest.TestCase):

    def test_text_normalization_and_number_extraction(self):
        text = "Total Q4 Revenue reached $45.2M (up +18% YoY) across 1,200 enterprise clients."
        tokens = normalize_text_tokens(text)
        self.assertIn("total", tokens)
        self.assertIn("revenue", tokens)

        numbers = extract_expected_numeric_tokens(text)
        self.assertTrue(any("45.2" in n or "$45.2m" in n for n in numbers))
        self.assertTrue(any("18%" in n for n in numbers))
        self.assertTrue(any("1200" in n or "1,200" in n for n in numbers))

    def test_compare_slide_text_pass(self):
        expected_slide = {
            "index": 1,
            "action_title": "Quarterly Performance Accelerated Across Strategic Pillars",
            "bullets": [
                "Enterprise ARR grew 28% year over year to reach $45.2M.",
                "Gross retention remained world-class at 96.5% across tier-1 accounts.",
            ],
            "cards": [
                {"headline": "Cloud ARR", "body": "$28.5M (+34% YoY growth)"},
            ],
        }

        recognized_vlm = {
            "title": "Quarterly Performance Accelerated Across Strategic Pillars",
            "body_lines": [
                "Enterprise ARR grew 28% year over year to reach $45.2M.",
                "Gross retention remained world-class at 96.5% across tier-1 accounts.",
                "Cloud ARR: $28.5M (+34% YoY growth)",
            ],
            "metrics": ["$45.2M", "28%", "96.5%", "$28.5M", "34%"],
            "panel_occupancies": {"card_1": 0.65},
        }

        findings, title_rec, body_rec = compare_slide_text(expected_slide, recognized_vlm, slide_index=1)
        self.assertGreaterEqual(title_rec, 0.98)
        self.assertGreaterEqual(body_rec, 0.95)
        # No blocker findings
        blockers = [f for f in findings if f.severity == DefectSeverity.BLOCKER.value]
        self.assertEqual(len(blockers), 0)

    def test_compare_slide_text_catches_missing_numbers(self):
        expected_slide = {
            "index": 2,
            "action_title": "Capital Expenditure Reduced Significantly",
            "bullets": ["Total capex declined from $80M to $25M in fiscal 2026."],
        }
        # Recognized text missed $80M and $25M
        recognized_vlm = {
            "title": "Capital Expenditure Reduced Significantly",
            "body_lines": ["Total capex declined in fiscal 2026."],
            "metrics": [],
        }

        findings, title_rec, body_rec = compare_slide_text(expected_slide, recognized_vlm, slide_index=2)
        mismatch_findings = [f for f in findings if f.category == DefectCategory.NUMERIC_MISMATCH.value]
        self.assertTrue(len(mismatch_findings) > 0)
        self.assertEqual(mismatch_findings[0].severity, DefectSeverity.BLOCKER.value)

    def test_shape_inspection_catches_overflow(self):
        prs = pptx.Presentation()
        prs.slide_width = Inches(13.333)
        prs.slide_height = Inches(7.5)
        slide_layout = prs.slide_layouts[6]  # Blank layout
        slide = prs.slides.add_slide(slide_layout)

        # Normal title box inside safe margins
        tb1 = slide.shapes.add_textbox(Inches(0.8), Inches(0.6), Inches(10.0), Inches(1.0))
        tb1.name = "Title_Box"
        tb1.text_frame.text = "Valid Title"

        # Overflowing shape that sticks outside the right slide boundary (14.5 inches > 13.333 inches)
        tb_overflow = slide.shapes.add_textbox(Inches(12.0), Inches(2.0), Inches(3.0), Inches(1.0))
        tb_overflow.name = "Overflow_Shape"
        tb_overflow.text_frame.text = "Clipped text"

        buf = io.BytesIO()
        prs.save(buf)
        pptx_bytes = buf.getvalue()

        findings, shapes_by_slide = inspect_pptx_shapes(pptx_bytes, expected_slide_count=1)
        overflow_findings = [f for f in findings if f.category == DefectCategory.OFF_SLIDE.value]
        self.assertTrue(len(overflow_findings) > 0)
        self.assertEqual(overflow_findings[0].severity, DefectSeverity.BLOCKER.value)

    def test_shape_inspection_containment_not_reported_as_collision(self):
        prs = pptx.Presentation()
        prs.slide_width = Inches(13.333)
        prs.slide_height = Inches(7.5)
        slide_layout = prs.slide_layouts[6]
        slide = prs.slides.add_slide(slide_layout)

        # Background card shape
        card_bg = slide.shapes.add_shape(
            MSO_SHAPE.ROUNDED_RECTANGLE,
            Inches(1.0), Inches(1.5), Inches(4.0), Inches(3.0)
        )
        card_bg.name = "Card_Background"

        # Child text box located strictly INSIDE the card background
        card_text = slide.shapes.add_textbox(
            Inches(1.2), Inches(1.7), Inches(3.6), Inches(2.5)
        )
        card_text.name = "Card_Text_Content"
        card_text.text_frame.text = "Contained text inside card"

        buf = io.BytesIO()
        prs.save(buf)
        pptx_bytes = buf.getvalue()

        findings, shapes_by_slide = inspect_pptx_shapes(pptx_bytes, expected_slide_count=1)
        collision_findings = [f for f in findings if f.category == DefectCategory.SHAPE_COLLISION.value]
        # Because card_text is contained inside card_bg, this is NOT a collision!
        self.assertEqual(len(collision_findings), 0)


class TestQARepair(unittest.TestCase):

    def test_nested_field_access(self):
        slide = {
            "action_title": "Original Title",
            "cards": [
                {"headline": "Headline 1", "body": "Short body text"},
                {"headline": "Headline 2", "body": "Second body"},
            ],
            "bullets": ["Point A", "Point B"],
        }

        # Read
        ok, val = _get_nested_field(slide, "action_title")
        self.assertTrue(ok)
        self.assertEqual(val, "Original Title")

        ok, val = _get_nested_field(slide, "cards[1].headline")
        self.assertTrue(ok)
        self.assertEqual(val, "Headline 2")

        # Write
        ok = _set_nested_field(slide, "cards[0].body", "Expanded body text here")
        self.assertTrue(ok)
        self.assertEqual(slide["cards"][0]["body"], "Expanded body text here")

    def test_validate_and_apply_patch_success(self):
        slide = {
            "index": 1,
            "cards": [
                {"headline": "Driver 1", "body": "Initial brief description of operational metrics."},
            ],
        }

        patch = {
            "op": "replace_text",
            "path": "cards[0].body",
            "expected_old_text": "Initial brief description of operational metrics.",
            "replacement_text_or_item": "Expanded operational description providing necessary context for review.",
            "reason": "Fix content underfilled",
        }

        ok, msg = validate_and_apply_patch(slide, patch)
        self.assertTrue(ok)
        self.assertIn("Expanded operational", slide["cards"][0]["body"])

    def test_validate_and_apply_patch_rejects_mismatched_old_text(self):
        slide = {
            "index": 1,
            "action_title": "Actual current title",
        }

        patch = {
            "op": "replace_text",
            "path": "action_title",
            "expected_old_text": "Completely wrong hallucinated text",
            "replacement_text_or_item": "New title",
        }

        ok, msg = validate_and_apply_patch(slide, patch)
        self.assertFalse(ok)
        self.assertIn("did not match", msg)
        self.assertEqual(slide["action_title"], "Actual current title")

    def test_full_deck_shape_inspection_with_renderer(self):
        from app.features.ppt.apex_ppt.renderer import render_deck
        deck = DeckState(
            title="Q4 Operating Review",
            subtitle="Financial & Strategic Performance",
            theme="nse_corporate",
            narrative_arc="SCR",
            slides=[
                {
                    "index": 1,
                    "layout": "title_slide",
                    "action_title": "Q4 Operating Review",
                    "subtitle": "Financial & Strategic Performance",
                    "speaker_notes": "Welcome everyone to our Q4 operating review.",
                },
                {
                    "index": 2,
                    "layout": "two_column_cards",
                    "action_title": "Core Operating Pillars Outperformed Guidance Across All Business Lines",
                    "cards": [
                        {"headline": "Trading Volumes", "body": "Equity cash segment ADV grew 24.2% YoY driven by broad retail and institutional participation."},
                        {"headline": "Derivatives & Currency", "body": "Index options turnover expanded 31.5% with record open interest registered in December."},
                    ],
                    "speaker_notes": "Both equity and derivative lines showed sustained volume momentum through the quarter.",
                },
            ],
        )

        ppt_bytes = render_deck(deck)
        self.assertGreater(len(ppt_bytes), 1000)

        findings, shapes_by_slide = inspect_pptx_shapes(ppt_bytes, expected_slide_count=2)
        # Verify both slides were parsed
        self.assertIn(1, shapes_by_slide)
        self.assertIn(2, shapes_by_slide)
        # Verify no fatal shape collisions or bounds overflow in our standard theme
        blockers = [f for f in findings if f.severity == DefectSeverity.BLOCKER.value]
        self.assertEqual(len(blockers), 0)


if __name__ == "__main__":
    unittest.main()
