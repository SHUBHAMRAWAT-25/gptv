import unittest
from unittest import mock
from pptx.util import Inches

from app.features.ppt.apex_ppt.schemas import (
    CORE_LAYOUTS,
    LAYOUT_ALIASES,
    SlideContract,
    SlideItem,
    coerce_to_slide_contract,
    normalize_layout,
    validate_slide,
    word_count_of_slide,
)
from app.features.ppt.apex_ppt.responsive_layout import (
    CANVAS_WIDTH,
    CANVAS_HEIGHT,
    MARGIN_LEFT,
    MARGIN_RIGHT,
    BoundingBox,
    GeometricViolation,
    SlideCanvas,
)
from app.features.ppt.apex_ppt.qa import geometric_check, lightweight_repair
from app.features.ppt.apex_ppt.state import DeckState
from app.features.ppt.apex_ppt.renderer import render_deck
from app.features.ppt.apex_ppt.pipeline import _run_geometric_rewrite_loop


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
        from app.features.ppt.apex_ppt.qa import QAReport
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
        from app.features.ppt.apex_ppt import planner
        from app.features.ppt.apex_ppt.context import AssembledContext, InsightPool
        from app.features.ppt.apex_ppt.profile import Profile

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
        from app.features.ppt.apex_ppt import planner
        from app.features.ppt.apex_ppt.context import AssembledContext, InsightPool
        from app.features.ppt.apex_ppt.profile import Profile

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
        from app.features.ppt.apex_ppt.responsive_layout import measure_text_capacity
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
        from app.features.ppt.apex_ppt.themes import get_theme, all_theme_names
        for name in all_theme_names():
            t = get_theme(name)
            spec = t.get_typography_spec()
            self.assertEqual(spec.title_font, t.title_font)
            self.assertEqual(spec.body_font, t.body_font)
            self.assertGreaterEqual(spec.minimum_body_size_pt, 14)
            self.assertGreaterEqual(spec.action_title_pt, 24)

    def test_compress_slide_content(self):
        from app.features.ppt.apex_ppt.content import compress_slide_content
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

    def test_all_graph_types_rendering(self):
        graph_slides = [
            {
                "index": 1,
                "layout": "histogram",
                "action_title": "Latency Distribution Histogram",
                "chart": {
                    "categories": ["<100us", "100-250us", "250-500us", "500us-1ms", ">1ms"],
                    "series": [{"name": "Frequency (Orders)", "values": [45000, 120000, 85000, 15000, 2000]}],
                },
            },
            {
                "index": 2,
                "layout": "scatter_plot",
                "action_title": "Packet Rate vs Processing Latency Scatter Plot",
                "chart": {
                    "series": [
                        {
                            "name": "Kernel-Bypass",
                            "points": [(10, 45), (25, 52), (50, 68), (100, 85)],
                        }
                    ],
                },
            },
            {
                "index": 3,
                "layout": "line_graph",
                "action_title": "P99 Execution Latency Trend Over Time",
                "chart": {
                    "categories": ["Jan", "Feb", "Mar", "Apr", "May"],
                    "series": [{"name": "P99 Latency (us)", "values": [850, 720, 610, 530, 485]}],
                },
            },
            {
                "index": 4,
                "layout": "area_chart",
                "action_title": "Market Volume Growth Over Time",
                "chart": {
                    "categories": ["FY24", "FY25", "FY26", "FY27"],
                    "series": [{"name": "Volume (M orders)", "values": [120, 180, 260, 390]}],
                },
            },
            {
                "index": 5,
                "layout": "bar_chart",
                "action_title": "Throughput Across Matching Engines",
                "chart": {
                    "categories": ["Engine A", "Engine B", "Engine C"],
                    "series": [{"name": "Msg/sec", "values": [12000, 25000, 48000]}],
                },
            },
        ]
        deck = DeckState(
            title="Graph Capability Test Deck",
            theme="nse",
            slides=graph_slides,
        )
        ppt_bytes = render_deck(deck)
        self.assertIsInstance(ppt_bytes, bytes)
        self.assertTrue(ppt_bytes.startswith(b"PK\x03\x04"))

    def test_stat_cards_string_items_resilience(self):
        """Verify stat cards and layouts gracefully handle string items without throwing AttributeError."""
        from app.features.ppt.apex_ppt.content import _normalize_merged_slide

        slide = {
            "index": 4,
            "layout": "stat_cards",
            "action_title": "Customer Satisfaction Score Overview",
            "cards": [
                "-12% Customer Satisfaction Decline",
                "99.9% Target Grid Availability",
                "250ms Response Latency SLA",
            ],
        }
        _normalize_merged_slide(slide)
        for c in slide["cards"]:
            self.assertIsInstance(c, dict)
            self.assertIn("number", c)
            self.assertIn("label", c)
            self.assertIn("trend", c)

        deck = DeckState(
            title="Resilience Test Deck",
            theme="mckinsey_blue",
            slides=[slide],
        )
        ppt_bytes = render_deck(deck)
        self.assertIsInstance(ppt_bytes, bytes)
        self.assertTrue(ppt_bytes.startswith(b"PK\x03\x04"))

    def test_render_qa_catches_leaked_renderer_error(self):
        """Verify inspect_pptx_shapes and compare_slide_text flag leaked renderer error strings as hard BLOCKER."""
        import pptx
        import io
        from pptx.util import Inches, Pt
        from app.features.ppt.apex_ppt.render_qa import (
            inspect_pptx_shapes,
            compare_slide_text,
            extract_native_slide_content,
            DefectSeverity,
        )

        prs = pptx.Presentation()
        prs.slide_width = Inches(13.333)
        prs.slide_height = Inches(7.5)
        blank_layout = prs.slide_layouts[6]
        s = prs.slides.add_slide(blank_layout)

        tx_box = s.shapes.add_textbox(Inches(1.0), Inches(1.0), Inches(8.0), Inches(2.0))
        tf = tx_box.text_frame
        p = tf.paragraphs[0]
        p.text = "• Renderer error: 'str' object has no attribute 'get'"
        p.font.size = Pt(14)

        buf = io.BytesIO()
        prs.save(buf)
        raw_pptx = buf.getvalue()

        # 1. Structural PPTX inspection must catch it
        findings, _ = inspect_pptx_shapes(raw_pptx, expected_slide_count=1)
        err_findings = [f for f in findings if f.rule == "renderer_error_visible_on_slide"]
        self.assertTrue(len(err_findings) >= 1)
        self.assertEqual(err_findings[0].severity, DefectSeverity.BLOCKER.value)

        # 2. Native content extractor and text compare must catch it
        rec_data = extract_native_slide_content(raw_pptx, 1)
        self.assertTrue(len(rec_data.get("renderer_errors", [])) >= 1)
        comp_findings, _, _ = compare_slide_text(
            {"action_title": "Test Title", "bullets": ["Real bullet"]},
            rec_data,
            slide_index=1,
        )
        comp_errs = [f for f in comp_findings if f.rule == "renderer_error_visible_on_slide"]
        self.assertTrue(len(comp_errs) >= 1)
        self.assertEqual(comp_errs[0].severity, DefectSeverity.BLOCKER.value)

    def test_render_deck_fallback_never_leaks_exception(self):
        """Verify that even when a renderer fails, render_deck never prints Python exception text on slide."""
        slide = {
            "index": 1,
            "layout": "two_column",
            "action_title": "Robust Fallback Test",
            "message": "Strategic operational pillars driving performance.",
            "columns": None,  # Will use fallback
        }
        deck = DeckState(
            title="Fallback Deck",
            theme="nse",
            slides=[slide],
        )
        ppt_bytes = render_deck(deck)
        import pptx
        import io
        prs = pptx.Presentation(io.BytesIO(ppt_bytes))
        all_text = []
        for s in prs.slides:
            for shp in s.shapes:
                if shp.has_text_frame:
                    all_text.append(shp.text_frame.text)
        full_text = " ".join(all_text).lower()
        self.assertNotIn("renderer error:", full_text)
        self.assertNotIn("has no attribute", full_text)
        self.assertNotIn("traceback", full_text)

    def test_dynamic_user_state_and_thread_isolation(self):
        """Verify dynamic state: active deck does NOT hijack general questions or coding tasks,
        but DOES route slide modifications and deck commands.
        """
        from app.features.chat.endpoints import _wants_ppt_generation
        from app.features.ppt.apex_ppt.state import SessionState as PptSession, DeckState
        from app.features.chat.tools import FileStore
        from app.shared.session_manager import SessionState as ChatSessionState

        # 1. Thread without active deck
        store_thread_empty = FileStore()
        store_thread_empty._apex_ppt_session = None

        self.assertFalse(_wants_ppt_generation("What is EBITDA?", store=store_thread_empty))
        self.assertFalse(_wants_ppt_generation("Hello, how are you?", store=store_thread_empty))
        self.assertFalse(_wants_ppt_generation("Debug this python function: def foo(): pass", store=store_thread_empty))
        self.assertTrue(_wants_ppt_generation("Create a 5 slide presentation on solar energy", store=store_thread_empty))

        # 2. Thread WITH active deck
        ppt_sess = PptSession()
        ppt_sess.active_deck = DeckState(
            title="Solar Energy Deck",
            slides=[{"index": 1, "layout": "two_column", "action_title": "Solar Energy Overview", "columns": []}]
        )
        store_with_deck = FileStore()
        store_with_deck._apex_ppt_session = ppt_sess

        # General questions, greetings, or coding tasks must NOT be hijacked to PPT!
        self.assertFalse(_wants_ppt_generation("What is EBITDA?", store=store_with_deck))
        self.assertFalse(_wants_ppt_generation("Hi", store=store_with_deck))
        self.assertFalse(_wants_ppt_generation("Thanks! That's very helpful.", store=store_with_deck))
        self.assertFalse(_wants_ppt_generation("Can you debug this python code:\ndef parse_data():\n    return 42", store=store_with_deck))

        # Explicit slide operations MUST route to PPT
        self.assertTrue(_wants_ppt_generation("on slide 1, add 15% latency reduction and 99.9% uptime", store=store_with_deck))
        self.assertTrue(_wants_ppt_generation("add a new slide about market growth", store=store_with_deck))
        self.assertTrue(_wants_ppt_generation("convert slide 1 to a donut chart", store=store_with_deck))
        self.assertTrue(_wants_ppt_generation("make the deck shorter", store=store_with_deck))
        self.assertTrue(_wants_ppt_generation("change theme to warm_editorial", store=store_with_deck))

        # 3. Thread isolation check: ChatSessionState has ppt_session attribute
        chat_sess_a = ChatSessionState()
        chat_sess_b = ChatSessionState()
        self.assertIsNone(chat_sess_a.ppt_session)
        self.assertIsNone(chat_sess_b.ppt_session)

        chat_sess_a.ppt_session = ppt_sess
        self.assertIsNotNone(chat_sess_a.ppt_session)
        self.assertIsNone(chat_sess_b.ppt_session)  # Thread B remains clean!

    def test_conversational_slide_operation_parsing(self):
        """Verify regex parsing of conversational edits: extra data, additions, layout switches."""
        from app.features.ppt.apex_ppt.operations import _try_regex_slide_op

        # Extra data / enrich
        op1 = _try_regex_slide_op("on slide 3, add 15% latency reduction and 99.9% uptime", n_slides=5)
        self.assertIsNotNone(op1)
        self.assertEqual(op1["op"], "enrich")
        self.assertEqual(op1["target_indexes"], [3])
        self.assertIn("15% latency reduction", op1["user_instruction"])

        # Add slide after N
        op2 = _try_regex_slide_op("add a slide after slide 2 on cloud migration architecture", n_slides=5)
        self.assertIsNotNone(op2)
        self.assertEqual(op2["op"], "add")
        self.assertEqual(op2["target_indexes"], [2])
        self.assertIn("cloud migration", op2["topic"])

        # Add slide general (appends)
        op3 = _try_regex_slide_op("add a new slide about competitive advantages", n_slides=4)
        self.assertIsNotNone(op3)
        self.assertEqual(op3["op"], "add")
        self.assertEqual(op3["target_indexes"], [4])
        self.assertIn("competitive advantages", op3["topic"])

        # Convert layout
        op4 = _try_regex_slide_op("convert slide 4 to a donut chart", n_slides=5)
        self.assertIsNotNone(op4)
        self.assertEqual(op4["op"], "change_layout")
        self.assertEqual(op4["target_indexes"], [4])
        self.assertEqual(op4["new_layout"], "pie_donut_slide")

        op5 = _try_regex_slide_op("make slide 3 a table", n_slides=5)
        self.assertIsNotNone(op5)
        self.assertEqual(op5["op"], "change_layout")
        self.assertEqual(op5["target_indexes"], [3])
        self.assertEqual(op5["new_layout"], "data_table")

    def test_user_requested_bar_chart_figures_and_kind(self):
        """Verify that user prompt requesting a bar chart with explicit figures produces
        a COLUMN_CLUSTERED bar chart with exact categories and values, never overridden to line chart.
        """
        import io
        import pptx
        from app.features.ppt.apex_ppt.planner import plan_deck, _extract_chart_data_from_prompt
        from app.features.ppt.apex_ppt.profile import Profile
        from app.features.ppt.apex_ppt.content import generate_all_slides
        from app.features.ppt.apex_ppt.renderer import render_deck
        from app.features.ppt.apex_ppt.context import AssembledContext, InsightPool
        from app.features.ppt.apex_ppt.state import DeckState

        prompt = (
            "Create a 4-slide executive presentation on Global Cloud Infrastructure Growth (2023-2026). "
            "Include key operational metrics, strategic priorities, and an annual cloud revenue comparison bar chart "
            "using these figures: 2023: $270B, 2024: $330B, 2025: $410B, 2026: $510B. Keep it sharp and consulting-grade."
        )

        # 1. Extraction test
        extracted = _extract_chart_data_from_prompt(prompt)
        self.assertIsNotNone(extracted)
        self.assertEqual(extracted["categories"], ["2023", "2024", "2025", "2026"])
        self.assertEqual(extracted["values"], [270.0, 330.0, 410.0, 510.0])

        # 2. Planner test
        context = AssembledContext(
            insights=InsightPool(quantitative_facts=["Cloud revenue grew to $510B by 2026"], key_claims=[]),
        )
        plan = plan_deck(prompt, context, Profile())
        chart_slides = [s for s in plan.slides if s.get("visual_intent") == "bar" or "bar" in s.get("layout", "")]
        self.assertTrue(len(chart_slides) >= 1)
        target_s = chart_slides[0]
        self.assertEqual(target_s.get("visual_intent"), "bar")
        self.assertEqual(target_s.get("explicit_chart_data", {}).get("categories"), ["2023", "2024", "2025", "2026"])

        # 3. Content generation test
        slides, _ = generate_all_slides(plan, context)
        rendered_chart_slides = [s for s in slides if s.get("chart")]
        self.assertTrue(len(rendered_chart_slides) >= 1)
        ch = rendered_chart_slides[0]["chart"]
        self.assertEqual(ch.get("kind"), "bar")
        self.assertEqual(ch.get("categories"), ["2023", "2024", "2025", "2026"])
        self.assertEqual(ch.get("series")[0]["values"], [270.0, 330.0, 410.0, 510.0])

        # 4. Rendering test: verify PPTX chart type is COLUMN_CLUSTERED (not LINE!)
        deck = DeckState(
            title=plan.title,
            theme=plan.theme_suggestion,
            slides=slides,
        )
        ppt_bytes = render_deck(deck)
        prs = pptx.Presentation(io.BytesIO(ppt_bytes))
        found_bar_chart = False
        for s in prs.slides:
            for shp in s.shapes:
                if shp.has_chart:
                    # In python-pptx, XL_CHART_TYPE.COLUMN_CLUSTERED is 3, LINE is 4
                    chart_type = shp.chart.chart_type
                    self.assertNotEqual(chart_type, pptx.enum.chart.XL_CHART_TYPE.LINE)
                    self.assertEqual(chart_type, pptx.enum.chart.XL_CHART_TYPE.COLUMN_CLUSTERED)
                    cats = [cat.label for cat in shp.chart.plots[0].categories]
                    self.assertEqual(cats, ["2023", "2024", "2025", "2026"])
                    found_bar_chart = True
        self.assertTrue(found_bar_chart)

    def test_conversational_follow_up_donut_chart_addition(self):
        """Verify that a conversational follow-up adding a donut chart extracts data and
        renders a DOUGHNUT chart on the newly added slide.
        """
        import io
        import pptx
        from app.features.ppt.apex_ppt.operations import _try_regex_slide_op, apply_operation
        from app.features.ppt.apex_ppt.renderer import render_deck
        from app.features.ppt.apex_ppt.context import AssembledContext, InsightPool
        from app.features.ppt.apex_ppt.state import DeckState

        initial_deck = DeckState(
            title="Cloud Infrastructure",
            theme="modern_teal",
            slides=[
                {"index": 1, "layout": "title_slide", "action_title": "Cloud Infrastructure", "subtitle": "Executive Review"},
                {"index": 2, "layout": "executive_summary", "action_title": "Executive Summary", "cards": [
                    {"headline": "Growth", "body": "Rapid expansion across core segments."},
                    {"headline": "Scale", "body": "Enterprise cloud scale continues compounding."},
                    {"headline": "Efficiency", "body": "Optimized unit costs across data centers."},
                ], "speaker_notes": "Summary notes."},
            ]
        )
        context = AssembledContext(
            insights=InsightPool(quantitative_facts=[], key_claims=[]),
        )

        follow_up = (
            "On this deck, add a new slide after slide 2 with a donut chart showing the "
            "2026 Cloud Market Share Breakdown: AWS: 31%, Microsoft Azure: 25%, Google Cloud: 12%, Others: 32%"
        )

        # Parse follow up
        op = _try_regex_slide_op(follow_up, n_slides=len(initial_deck.slides))
        self.assertIsNotNone(op)
        self.assertEqual(op["op"], "add")
        self.assertEqual(op["target_indexes"], [2])
        self.assertEqual(op["new_layout"], "pie_donut_slide")

        # Apply operation
        new_deck, desc = apply_operation(initial_deck, op, context)
        self.assertEqual(len(new_deck.slides), 3)
        added_slide = new_deck.slides[2]
        self.assertIn("chart", added_slide)
        self.assertEqual(added_slide["chart"]["kind"], "donut")
        self.assertEqual(added_slide["chart"]["categories"], ["AWS", "Microsoft Azure", "Google Cloud", "Others"])
        self.assertEqual(added_slide["chart"]["series"][0]["values"], [31.0, 25.0, 12.0, 32.0])

        # Render and verify DOUGHNUT chart
        ppt_bytes = render_deck(new_deck)
        prs = pptx.Presentation(io.BytesIO(ppt_bytes))
        s3 = prs.slides[2]
        charts = [shp.chart for shp in s3.shapes if shp.has_chart]
        self.assertEqual(len(charts), 1)
        self.assertEqual(charts[0].chart_type, pptx.enum.chart.XL_CHART_TYPE.DOUGHNUT)

    def test_slide_enrichment_incorporates_user_data(self):
        """Verify that enriching a slide incorporates the user's specific data points."""
        from app.features.ppt.apex_ppt.operations import enrich_slide
        from app.features.ppt.apex_ppt.state import DeckState
        from app.features.ppt.apex_ppt.context import AssembledContext, InsightPool

        deck = DeckState(
            title="Performance Review",
            slides=[{
                "index": 1,
                "layout": "two_column",
                "action_title": "Core System Latency and Reliability Performance",
                "message": "Operational benchmarks highlight key delivery improvements.",
                "columns": [
                    {"header": "Baseline", "items": ["Legacy throughput: 50 rps"]},
                    {"header": "Target", "items": ["Modernized throughput: 200 rps"]},
                ],
                "speaker_notes": "Walk through performance improvements across systems."
            }]
        )
        context = AssembledContext(
            insights=InsightPool(quantitative_facts=[], key_claims=[]),
        )

        user_instruction = "Add 15% latency reduction and 99.9% uptime"
        new_deck = enrich_slide(deck, 1, context, user_instruction=user_instruction)
        self.assertEqual(len(new_deck.slides), 1)
        # Check that user data was placed into anchors / content brief
        first_slide = new_deck.slides[0]
        self.assertIn("*", first_slide.get("action_title", ""))
        self.assertTrue(first_slide.get("structural_edit"))

    def test_post_render_qa_gate_on_operations(self):
        """Verify that _handle_operation and _handle_refinement run post-render QA gate."""
        from app.features.ppt.apex_ppt.pipeline import _handle_operation, PipelineCallbacks
        from app.features.ppt.apex_ppt.state import SessionState as PptSession, DeckState
        from app.features.ppt.apex_ppt.context import AssembledContext, InsightPool
        from app.features.ppt.apex_ppt.intent import IntentResult

        session = PptSession()
        session.active_deck = DeckState(
            title="Test Operations Deck",
            slides=[
                {
                    "index": 1,
                    "layout": "two_column",
                    "action_title": "Initial System Architecture Overview",
                    "message": "Baseline architecture supports high throughput.",
                    "columns": [
                        {"header": "Col 1", "items": ["Point A", "Point B"]},
                        {"header": "Col 2", "items": ["Point C", "Point D"]},
                    ],
                    "speaker_notes": "Intro notes explaining the core system flow.",
                }
            ]
        )
        context = AssembledContext(
            insights=InsightPool(quantitative_facts=["99.9% availability"], key_claims=[]),
        )
        intent = IntentResult(intent="slide_operation")
        cb = PipelineCallbacks()

        result = _handle_operation(
            user_query="add a slide after slide 1 about security",
            session=session,
            context=context,
            intent=intent,
            cb=cb,
            pre_parsed={"op": "add", "target_indexes": [1], "topic": "Security Governance", "new_layout": "two_column", "n_slides": 1}
        )

        # Presentation returned with updated version and QA gate status
        self.assertTrue(len(result["ppt_bytes"]) > 0)
        self.assertIn("_v2.pptx", result["ppt_filename"])
        self.assertEqual(len(session.active_deck.slides), 2)
        self.assertIn("Visual Quality Gate", result["report"])

    def test_closing_slide_always_last_after_adding_slides(self):
        """Even if someone says add after the last slide (e.g. after slide 14),
        the Thank You / closing slide MUST stay pinned as the final slide."""
        from app.features.ppt.apex_ppt.operations import add_slides, apply_operation
        from app.features.ppt.apex_ppt.state import DeckState
        from app.features.ppt.apex_ppt.context import AssembledContext, InsightPool
        from pptx import Presentation
        from unittest import mock
        import io

        # Deck with 14 slides, slide 14 is closing_slide
        slides = [
            {"index": i, "layout": "two_column", "action_title": f"Slide {i} Content", "columns": [{"header": "H", "items": ["Item"]}]}
            for i in range(1, 14)
        ]
        slides.append({
            "index": 14,
            "layout": "closing_slide",
            "action_title": "Thank You",
            "takeaway": "Key Takeaways & Open Discussion",
        })

        deck = DeckState(
            title="Space Economy",
            subtitle="Commercial Outlook",
            theme="nse_corporate",
            slides=slides,
        )
        context = AssembledContext(insights=InsightPool(quantitative_facts=[], key_claims=[]))

        def _fake_gen(plan, ctx):
            return [
                {
                    "index": s["index"],
                    "layout": s.get("layout", "two_column"),
                    "action_title": s.get("action_title", "Title"),
                    "visual_intent": s.get("visual_intent", ""),
                    "explicit_chart_data": s.get("explicit_chart_data"),
                }
                for s in plan.slides
            ], []

        with mock.patch("app.features.ppt.apex_ppt.operations.content_mod.generate_all_slides", side_effect=_fake_gen):
            # User says add 3 slides after slide 14
            new_deck = add_slides(
                deck,
                after_idx=14,
                topic="Heavy Lift Vehicles: Falcon Heavy: 64t, Starship: 150t",
                context=context,
                n_slides=3,
            )

        self.assertEqual(len(new_deck.slides), 17)
        # Slides 14, 15, 16 must be the newly added slides
        self.assertNotEqual(new_deck.slides[13].get("layout"), "closing_slide")
        self.assertNotEqual(new_deck.slides[14].get("layout"), "closing_slide")
        self.assertNotEqual(new_deck.slides[15].get("layout"), "closing_slide")
        # Slide 17 MUST be the closing slide!
        self.assertEqual(new_deck.slides[16].get("layout"), "closing_slide")
        self.assertEqual(new_deck.slides[16].get("index"), 17)

        # Test rendering ensures white background and closing slide at the end
        ppt_bytes = render_deck(new_deck)
        prs = Presentation(io.BytesIO(ppt_bytes))
        self.assertEqual(len(prs.slides), 17)
        # Check last slide is Thank You
        last_slide = prs.slides[-1]
        text_shapes = [sh.text.strip() for sh in last_slide.shapes if sh.has_text_frame and sh.text.strip()]
        self.assertTrue(any("Thank You" in t for t in text_shapes))

    def test_batch_scattered_slide_operations(self):
        """Test batch scattered insertions in a single user message."""
        from app.features.ppt.apex_ppt.operations import parse_operation, apply_operation
        from app.features.ppt.apex_ppt.state import DeckState
        from app.features.ppt.apex_ppt.context import AssembledContext, InsightPool

        slides = [{'index': i, 'layout': 'two_column', 'action_title': f'Slide {i}'} for i in range(1, 14)]
        slides.append({'index': 14, 'layout': 'closing_slide', 'action_title': 'Thank You'})
        deck = DeckState(title='Test Deck', slides=slides)

        msg = (
            "1. Add a slide after slide 4 with a donut chart showing Market Share: Brand A: 40%, Brand B: 30%, Brand C: 20%, Brand D: 10%.\n"
            "2. Add a slide after slide 8 with a bar chart showing Revenue Growth: 2023: 100, 2024: 150, 2025: 210, 2026: 300.\n"
            "3. Add a slide after slide 12 with a table comparing Option X vs Option Y."
        )

        parsed = parse_operation(msg, deck)
        self.assertEqual(parsed.get("op"), "batch")
        self.assertEqual(len(parsed.get("operations", [])), 3)

        ctx = AssembledContext(insights=InsightPool(quantitative_facts=[], key_claims=[]))

        def _fake_gen(plan, c):
            return [
                {
                    "index": s["index"],
                    "layout": s.get("layout", "two_column"),
                    "action_title": s.get("action_title", "Title"),
                    "visual_intent": s.get("visual_intent", ""),
                    "explicit_chart_data": s.get("explicit_chart_data"),
                }
                for s in plan.slides
            ], []

        with mock.patch("app.features.ppt.apex_ppt.operations.content_mod.generate_all_slides", side_effect=_fake_gen):
            new_deck, desc = apply_operation(deck, parsed, ctx)
        self.assertEqual(len(new_deck.slides), 17)
        self.assertEqual(new_deck.slides[4].get("layout"), "pie_donut_slide")
        self.assertEqual(new_deck.slides[9].get("layout"), "bar_chart_slide")
        self.assertEqual(new_deck.slides[14].get("layout"), "data_table")
        self.assertEqual(new_deck.slides[-1].get("layout"), "closing_slide")
        self.assertEqual(new_deck.slides[-1].get("index"), 17)


if __name__ == "__main__":
    unittest.main()
