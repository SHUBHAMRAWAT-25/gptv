import unittest
from pptx.util import Inches

from apex_ppt.schemas import (
    CORE_LAYOUTS,
    LAYOUT_ALIASES,
    SlideContract,
    SlideItem,
    coerce_to_slide_contract,
    normalize_layout,
    validate_slide,
    word_count_of_slide,
)
from apex_ppt.responsive_layout import (
    CANVAS_WIDTH,
    CANVAS_HEIGHT,
    MARGIN_LEFT,
    MARGIN_RIGHT,
    BoundingBox,
    GeometricViolation,
    SlideCanvas,
)
from apex_ppt.qa import geometric_check, lightweight_repair
from apex_ppt.state import DeckState
from apex_ppt.renderer import render_deck
from apex_ppt.pipeline import _run_geometric_rewrite_loop


class TestPptQuality(unittest.TestCase):

    def test_core_layouts_and_normalization(self):
        # 12 core layouts + closing_slide
        self.assertGreaterEqual(len(CORE_LAYOUTS), 12)
        self.assertIn("title_slide", CORE_LAYOUTS)
        self.assertIn("two_column", CORE_LAYOUTS)
        self.assertIn("kpi_dashboard", CORE_LAYOUTS)
        self.assertIn("process_flow", CORE_LAYOUTS)
        self.assertIn("closing_slide", CORE_LAYOUTS)

        # Normalization
        self.assertEqual(normalize_layout("stat_cards"), "kpi_dashboard")
        self.assertEqual(normalize_layout("timeline"), "timeline")
        self.assertEqual(normalize_layout("unknown_xyz_layout"), "two_column")
        self.assertEqual(normalize_layout("thank_you"), "closing_slide")
        self.assertEqual(normalize_layout("closing"), "closing_slide")

    def test_coerce_to_slide_contract(self):
        raw = {
            "title": "Renewable Integration Flow",
            "layout": "process_flow",
            "kicker": "SYSTEM ARCHITECTURE",
            "items": [
                {"label": "Gen", "text": "Solar produces power"},
                {"label": "Store", "text": "Batteries store excess"},
            ],
            "speaker_notes": "Walk through energy storage flow.",
        }
        contract = coerce_to_slide_contract(raw, index=3)
        self.assertEqual(contract.id, "slide-03")
        self.assertEqual(contract.type, "process_flow")
        self.assertEqual(contract.title, "Renewable Integration Flow")
        self.assertEqual(contract.kicker, "SYSTEM ARCHITECTURE")
        self.assertEqual(len(contract.items), 2)
        self.assertEqual(contract.items[0].label, "Gen")
        self.assertEqual(contract.items[1].text, "Batteries store excess")

        # Test dictionary conversion
        d = contract.to_dict()
        self.assertEqual(d["layout"], "process_flow")
        self.assertEqual(d["action_title"], "Renewable Integration Flow")
        self.assertTrue(word_count_of_slide(d) > 0)

    def test_slide_canvas_regions_and_columns(self):
        canvas = SlideCanvas()
        self.assertAlmostEqual(canvas.width, Inches(13.333), places=2)
        self.assertAlmostEqual(canvas.height, Inches(7.5), places=2)

        # Available dimensions
        avail_w = canvas.available_width()
        self.assertAlmostEqual(avail_w, Inches(12.333), places=2)

        # Split columns
        cols = canvas.split_columns(3)
        self.assertEqual(len(cols), 3)
        c1, c2, c3 = cols
        self.assertLess(c1[0] + c1[2], c2[0])  # col 1 right < col 2 left
        self.assertLess(c2[0] + c2[2], c3[0])  # col 2 right < col 3 left

    def test_geometric_collision_detection(self):
        canvas = SlideCanvas()
        # Add shape 1
        canvas.register_shape("Title", left=Inches(0.5), top=Inches(0.5), width=Inches(6.0), height=Inches(1.0))
        # Add shape 2 overlapping shape 1
        canvas.register_shape("CollidingGraphic", left=Inches(4.0), top=Inches(0.8), width=Inches(4.0), height=Inches(2.0))

        violations = canvas.check_collisions()
        overlap_rules = [v.rule for v in violations]
        self.assertIn("shape_overlap", overlap_rules)

    def test_geometric_boundary_clipping(self):
        canvas = SlideCanvas()
        # Add shape extending beyond right margin
        canvas.register_shape("OverflowBox", left=Inches(10.0), top=Inches(2.0), width=Inches(4.0), height=Inches(2.0))

        violations = canvas.check_collisions()
        rules = [v.rule for v in violations]
        self.assertIn("slide_boundary_clipping", rules)

    def test_lightweight_repair_density_clamp(self):
        overcrowded_slide = {
            "layout": "two_column",
            "action_title": "Executive Summary of Operating Results",
            "bullets": [f"Bullet item number {i} with several words" for i in range(10)],
            "speaker_notes": "Review the details.",
        }
        repaired = lightweight_repair([overcrowded_slide])
        self.assertEqual(len(repaired[0]["bullets"]), 6)

    def test_render_all_12_core_layouts(self):
        slides = []
        for idx, layout in enumerate(CORE_LAYOUTS, start=1):
            slides.append({
                "index": idx,
                "layout": layout,
                "action_title": f"Slide {idx} demonstrates {layout} layout",
                "kicker": "CORE CAPABILITY",
                "message": f"Summary message for {layout}",
                "items": [
                    {"label": f"Item {i}", "text": f"Analytical detail {i}", "value": f"{i*10}%"}
                    for i in range(1, 4)
                ],
                "speaker_notes": f"Presenter notes for {layout}.",
            })
        deck = DeckState(
            title="Core Layout Gallery",
            subtitle="Testing all 12 core layouts",
            theme="nse_corporate",
            narrative_arc="SCR",
            slides=slides,
        )
        ppt_bytes = render_deck(deck)
        self.assertIsInstance(ppt_bytes, bytes)
        self.assertTrue(len(ppt_bytes) > 1000)
        self.assertTrue(ppt_bytes.startswith(b"PK\x03\x04"))

    def test_render_comparison_layout(self):
        slide = {
            "index": 1,
            "layout": "comparison",
            "action_title": "Option A delivers immediate speed while Option B offers scale",
            "kicker": "STRATEGIC TRADE-OFFS",
            "message": "Selecting between fast execution and long-term expandability",
            "columns": [
                {"header": "Option A: Rapid Rollout", "items": ["3-month deployment", "Low initial capital"]},
                {"header": "Option B: Enterprise Core", "items": ["12-month deployment", "High scalability"]},
            ],
            "speaker_notes": "Present trade-offs clearly.",
        }
        deck = DeckState(
            title="Comparison Test",
            subtitle="A/B Options",
            theme="mckinsey_blue",
            narrative_arc="SCR",
            slides=[slide],
        )
        ppt_bytes = render_deck(deck)
        self.assertTrue(ppt_bytes.startswith(b"PK\x03\x04"))

    def test_geometric_rewrite_loop_resolves_violations(self):
        from apex_ppt.qa import QAReport
        # Simulate slide with geometric collision
        slide = {
            "index": 1,
            "layout": "two_column",
            "action_title": "Dense Slide Requiring Rewrites",
            "bullets": [f"Very long bullet sentence {i} explaining operational complexities" for i in range(12)],
        }
        report = QAReport(
            findings=[],
            confidence_scores=[0.6],
            deck_word_count=200,
            layouts_used=["two_column"],
            geometric_violations=[{"slide_index": 1, "rule": "shape_overlap"}],
        )
        repaired, final_report = _run_geometric_rewrite_loop([slide], report, context=None, max_passes=2)
        # Verify bullets were clamped and trimmed
        self.assertLessEqual(len(repaired[0].get("bullets", [])), 5)

    def test_deck_brief_extraction_and_concept_filtering(self):
        from apex_ppt import planner
        from apex_ppt.context import AssembledContext, InsightPool
        from apex_ppt.profile import Profile

        query = "Create a presentation about AI covering its benefits, risks, dangers, and useful applications"
        ctx = AssembledContext(insights=InsightPool())
        prof = Profile(audience="general_public", tone="consulting", depth="standard", purpose="inform", slide_count=10)

        brief = planner.extract_deck_brief(query, ctx, prof)
        self.assertEqual(brief.normalized_topic, "Artificial intelligence")
        self.assertIn("Benefits", brief.required_concepts)
        self.assertIn("Useful applications", brief.required_concepts)
        self.assertIn("Risks", brief.required_concepts)
        self.assertIn("Potential dangers", brief.required_concepts)

        # Excluded boilerplate
        self.assertIn("AI history", brief.excluded_concepts)
        self.assertIn("Market size", brief.excluded_concepts)
        self.assertIn("Implementation roadmap", brief.excluded_concepts)

    def test_dynamic_slide_selection_without_boilerplate(self):
        from apex_ppt import planner
        from apex_ppt.context import AssembledContext, InsightPool
        from apex_ppt.profile import Profile

        query = "Create a presentation about AI covering its benefits, risks, dangers, and useful applications"
        ctx = AssembledContext(insights=InsightPool())
        prof = Profile(audience="general_public", tone="consulting", depth="standard", purpose="inform", slide_count=10)
        brief = planner.extract_deck_brief(query, ctx, prof)

        plan = planner._dynamic_fallback_plan(brief, ctx.insights)
        slide_titles = [s["action_title"].lower() for s in plan.slides]
        all_text = " ".join(slide_titles)

        # Must include required subtopics
        self.assertTrue(any("benefit" in t for t in slide_titles))
        self.assertTrue(any("application" in t for t in slide_titles))
        self.assertTrue(any("risk" in t for t in slide_titles))
        self.assertTrue(any("danger" in t for t in slide_titles))

        # Must NOT include unrequested boilerplate
        self.assertNotIn("history", all_text)
        self.assertNotIn("market size", all_text)
        self.assertNotIn("roadmap", all_text)

        # Last slide must be closing_slide
        self.assertEqual(plan.slides[-1]["layout"], "closing_slide")

    def test_measure_text_capacity_and_overflow(self):
        from apex_ppt.responsive_layout import measure_text_capacity
        # Short text should easily fit in standard card
        fit = measure_text_capacity("Short summary headline", width_in=3.5, height_in=2.0, font_size_pt=16)
        self.assertFalse(fit.is_overflowing)
        self.assertLessEqual(fit.overflow_ratio, 1.0)

        # Massive text in a tiny box must trigger overflow
        huge_text = " ".join(["operational efficiency and cross-functional synergy with multi-tenant governance"] * 30)
        overflow = measure_text_capacity(huge_text, width_in=2.0, height_in=0.8, font_size_pt=18)
        self.assertTrue(overflow.is_overflowing)
        self.assertGreater(overflow.overflow_ratio, 1.0)

    def test_closing_slide_rendering(self):
        slides = [
            {"index": 1, "layout": "title_slide", "action_title": "Artificial Intelligence Overview", "subtitle": "Strategic Outlook"},
            {"index": 2, "layout": "two_column", "action_title": "Foundational Context", "columns": [{"header": "Drivers", "items": ["Deep Learning", "Compute Scale"]}]},
            {"index": 3, "layout": "closing_slide", "action_title": "Thank You & Open Discussion", "takeaway": "Responsible governance unlocks transformative potential.", "contact_prompt": "Questions & Discussion", "footer_note": "Executive Briefing"},
        ]
        deck = DeckState(
            title="AI Strategic Briefing",
            subtitle="Executive Overview",
            theme="mckinsey_blue",
            narrative_arc="SCR",
            slides=slides,
        )
        ppt_bytes = render_deck(deck)
        self.assertIsInstance(ppt_bytes, bytes)
        self.assertTrue(ppt_bytes.startswith(b"PK\x03\x04"))

    def test_typography_spec_stability(self):
        from apex_ppt.themes import get_theme, all_theme_names
        for name in all_theme_names():
            t = get_theme(name)
            spec = t.get_typography_spec()
            self.assertEqual(spec.title_font, t.title_font)
            self.assertEqual(spec.body_font, t.body_font)
            self.assertGreaterEqual(spec.minimum_body_size_pt, 14)
            self.assertGreaterEqual(spec.action_title_pt, 24)

    def test_compress_slide_content(self):
        from apex_ppt.content import compress_slide_content
        slide = {
            "layout": "two_column",
            "action_title": "Strategic Operational Analysis",
            "bullets": [
                "It is important to note that artificial intelligence significantly accelerates data analysis across large distributed pipelines and enterprise systems."
            ],
        }
        compressed = compress_slide_content(slide)
        b_clean = compressed["bullets"][0]
        self.assertNotIn("It is important to note that", b_clean)


if __name__ == "__main__":
    unittest.main()
