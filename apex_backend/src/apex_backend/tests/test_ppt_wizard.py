"""Unit and integration tests for Presentation Wizard backend."""

import datetime
import hashlib
import hmac
import json
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

# Ensure backend paths are in sys.path
backend_root = Path(__file__).parent.parent
sys.path.insert(0, str(backend_root))
sys.path.insert(0, str(backend_root / "apex_backend"))

from pydantic import ValidationError
from starlette.testclient import TestClient

try:
    from apex_backend.models import PptOptions
    from apex_backend.main import app
    from apex_backend.addons.auth.jwt_auth import base64_url_encode, get_jwt_secret
except ImportError:
    from models import PptOptions
    from main import app
    from addons.auth.jwt_auth import base64_url_encode, get_jwt_secret

from apex_backend.libs.apex_ppt.themes import all_theme_names, DEFAULT_THEME, SELECTABLE_THEMES, get_theme
from apex_backend.libs.apex_ppt.context import AssembledContext, Chunk, InsightPool
from apex_backend.libs.apex_ppt.qa import grounding_check, QAReport, run_qa
from apex_backend.libs.apex_ppt.pipeline import run_pipeline


def make_test_jwt() -> str:
    now = int(datetime.datetime.now().timestamp())
    header = {"alg": "HS256", "typ": "JWT"}
    payload = {
        "sub": "test_user",
        "aud": "apex",
        "iss": "apex",
        "iat": now,
        "nbf": now,
        "exp": now + 3600,
        "jti": "test_jti_123",
        "permissions": ["chat", "read"],
    }
    h_b64 = base64_url_encode(json.dumps(header).encode("utf-8"))
    p_b64 = base64_url_encode(json.dumps(payload).encode("utf-8"))
    sig_input = f"{h_b64}.{p_b64}".encode("utf-8")
    secret = get_jwt_secret().encode("utf-8")
    sig = hmac.new(secret, sig_input, hashlib.sha256).digest()
    sig_b64 = base64_url_encode(sig)
    return f"{h_b64}.{p_b64}.{sig_b64}"


class TestPptOptions(unittest.TestCase):
    def test_unknown_template_coerced_to_auto(self):
        opts = PptOptions(template="non_existent_theme", source_mode="documents")
        self.assertEqual(opts.template, "auto")

    def test_valid_template_accepted(self):
        valid_name = all_theme_names()[0]
        opts = PptOptions(template=valid_name, source_mode="documents")
        self.assertEqual(opts.template, valid_name)

    def test_auto_template_accepted(self):
        opts = PptOptions(template="auto", source_mode="none")
        self.assertEqual(opts.template, "auto")

    def test_invalid_source_mode_rejected(self):
        with self.assertRaises(ValidationError):
            PptOptions(template="auto", source_mode="invalid_mode")


class TestPptPipelineGrounding(unittest.TestCase):
    def test_source_mode_none_never_calls_ingest_all(self):
        mock_store = MagicMock()
        opts = PptOptions(template="auto", source_mode="none", force_new=True)

        with patch("apex_backend.libs.apex_ppt.context.ingest_all") as mock_ingest:
            with patch("apex_backend.libs.apex_ppt.profile.profile_request") as mock_profile:
                with patch("apex_backend.libs.apex_ppt.planner.plan_deck") as mock_plan:
                    with patch("apex_backend.libs.apex_ppt.content.generate_all_slides") as mock_content:
                        with patch("apex_backend.libs.apex_ppt.qa.run_qa") as mock_qa:
                            with patch("apex_backend.libs.apex_ppt.pipeline._suggest_followups", return_value=[]):
                                with patch("apex_backend.libs.apex_ppt.pipeline.render_deck", return_value=b"dummy_pptx"):
                                    mock_profile.return_value = MagicMock(
                                        audience="C-suite", tone="consulting", depth="standard",
                                        purpose="persuade", slide_count=6, to_dict=lambda: {}
                                    )
                                    mock_plan.return_value = MagicMock(
                                        title="Test", subtitle="", narrative_arc="SCR",
                                        situation="", complication="", resolution="",
                                        theme_suggestion="nse_corporate", slides=[]
                                    )
                                    mock_content.return_value = ([], [])
                                    mock_qa.return_value = ([], QAReport())

                                    result = run_pipeline(
                                        user_query="Build a deck",
                                        store=mock_store,
                                        options=opts,
                                    )
                                    mock_ingest.assert_not_called()
                                    self.assertIn("Built from your prompt and general knowledge", result.get("report", ""))

    def test_source_mode_documents_empty_store_returns_error(self):
        mock_store = MagicMock()
        opts = PptOptions(template="auto", source_mode="documents", force_new=True)

        with patch("apex_backend.libs.apex_ppt.context.ingest_all", return_value=[]):
            result = run_pipeline(
                user_query="Build a deck",
                store=mock_store,
                options=opts,
            )
            self.assertEqual(result.get("ppt_bytes"), b"")
            self.assertEqual(result.get("confidence"), 0.0)
            self.assertIn("No source documents were attached", result.get("report", ""))

    def test_text_upload_and_pasted_text_are_ingested(self):
        """.txt uploads (and the wizard's pasted-text file) are stored as CodeFile.content."""
        from apex_backend.libs.tools.store import FileStore
        from apex_backend.libs.apex_ppt.context import ingest_all

        store = FileStore()
        store.add_file("presentation-source.txt", b"Q3 revenue grew 12% to Rs 4,200 crore.")
        chunks = ingest_all(store)
        self.assertTrue(chunks)
        self.assertIn("Q3 revenue grew 12%", chunks[0].text)

    def test_explicit_template_wins_over_intent_and_plan(self):
        mock_store = MagicMock()
        opts = PptOptions(template="startup_dark", source_mode="none", force_new=True)

        with patch("apex_backend.libs.apex_ppt.context.ingest_all", return_value=[]):
            with patch("apex_backend.libs.apex_ppt.profile.profile_request") as mock_profile:
                with patch("apex_backend.libs.apex_ppt.planner.plan_deck") as mock_plan:
                    with patch("apex_backend.libs.apex_ppt.content.generate_all_slides") as mock_content:
                        with patch("apex_backend.libs.apex_ppt.qa.run_qa") as mock_qa:
                            with patch("apex_backend.libs.apex_ppt.pipeline._suggest_followups", return_value=[]):
                                with patch("apex_backend.libs.apex_ppt.pipeline.render_deck", return_value=b"dummy_pptx"):
                                    mock_profile.return_value = MagicMock(
                                        audience="C-suite", tone="consulting", depth="standard",
                                        purpose="persuade", slide_count=6, to_dict=lambda: {}
                                    )
                                    mock_plan.return_value = MagicMock(
                                        title="Test", subtitle="", narrative_arc="SCR",
                                        situation="", complication="", resolution="",
                                        theme_suggestion="bcg_green", slides=[]
                                    )
                                    mock_content.return_value = ([], [])
                                    mock_qa.return_value = ([], QAReport())

                                    result = run_pipeline(
                                        user_query="make a mckinsey_blue presentation",
                                        store=mock_store,
                                        options=opts,
                                    )
                                    self.assertIn("Startup Dark", result.get("report", ""))


class TestStrictQAGrounding(unittest.TestCase):
    def test_strict_qa_drops_ungrounded_bullets_and_retains_grounded(self):
        source_text = "The company recorded 1000 crore in annual profit. Total growth was 15% across all sectors."
        chunk = Chunk(source="doc.txt", start=0, end=len(source_text), text=source_text)
        context = AssembledContext(
            chunks=[chunk],
            idf={},
            insights=InsightPool(),
            total_chars=len(source_text),
            full_text_preview=source_text,
        )

        slides = [
            {
                "index": 1,
                "layout": "title_slide",
                "role_in_arc": "cover",
                "action_title": "Corporate Overview 2026",
                "subtitle": "Annual Financial Summary",
            },
            {
                "index": 2,
                "layout": "title_bullets",
                "role_in_arc": "situation",
                "action_title": "Performance metrics showed solid growth",
                "bullets": [
                    "Profit reached 1000 crore as projected by management.",
                    "Sector growth was 15% overall during the fiscal year.",
                    "Operations continued stably across existing business branches.",
                    "Core recurring cash flow met baseline operational targets.",
                    "Market share abruptly leaped to 47% in the region.",
                    "Total capex reached ₹ 12,500 crore unexpectedly.",
                ],
            },
        ]

        repaired, report = run_qa(
            slides,
            context.insights,
            run_llm_pass=False,
            grounding="strict",
            context=context,
        )

        self.assertIn("47%", report.unverified)
        self.assertTrue(any("12,500" in u for u in report.unverified))

        slide2_bullets = repaired[1]["bullets"]
        self.assertEqual(len(slide2_bullets), 4)
        self.assertTrue(any("1000 crore" in b for b in slide2_bullets))
        self.assertTrue(any("15%" in b for b in slide2_bullets))
        self.assertFalse(any("47%" in b for b in slide2_bullets))
        self.assertFalse(any("12,500" in b for b in slide2_bullets))


class TestThemeChangeOnOpenDeck(unittest.TestCase):
    def test_every_picker_label_restyles_the_deck_without_llm(self):
        from apex_backend.libs.apex_ppt import llm_json, pipeline, state

        slides = [{"layout": "title_bullets", "index": 1, "action_title": "Revenue grew 12% in FY25",
                   "bullets": ["Revenue rose 12%", "Costs fell 3%"], "speaker_notes": "Notes."}]
        for theme_id in SELECTABLE_THEMES:
            with self.subTest(theme=theme_id):
                start = next(t for t in SELECTABLE_THEMES if t != theme_id)
                store = MagicMock(spec=["raw_bytes"], raw_bytes={})
                session = state.get_or_create_session(store)
                session.set_active_deck(
                    state.DeckState.from_dict({"title": "T", "theme": start, "slides": slides}), action="init")
                context = AssembledContext(chunks=[], idf={}, insights=InsightPool(),
                                           total_chars=0, full_text_preview="")
                label = get_theme(theme_id).label
                with patch.object(pipeline.context_mod, "assemble_context", return_value=context), \
                        patch.object(llm_json, "call_json", side_effect=AssertionError("LLM called")):
                    result = run_pipeline(f"Change theme to {label}", store)
                self.assertTrue(result["ppt_bytes"])
                self.assertEqual(session.active_deck.theme, theme_id)
                self.assertEqual(session.active_deck.slides[0]["bullets"], slides[0]["bullets"])
                # The frontend reads the current theme from this line.
                self.assertIn(f"Theme: `{label}`", result["report"])


class TestPptTemplatesEndpoint(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def test_templates_requires_jwt_auth(self):
        # With auth enabled, without JWT header returns 401
        with patch("apex_backend.addons.auth.auth_middleware.is_auth_enabled", return_value=True):
            res = self.client.get("/ppt/templates")
            self.assertEqual(res.status_code, 401)

    def test_templates_returns_selectable_themes_default_first(self):
        jwt_token = make_test_jwt()
        res = self.client.get(
            "/ppt/templates",
            headers={"Authorization": f"Bearer {jwt_token}"},
        )
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data.get("version"), 1)
        self.assertEqual(data.get("default"), DEFAULT_THEME)
        templates = data.get("templates", [])
        self.assertEqual({t["id"] for t in templates}, set(SELECTABLE_THEMES))
        for t in templates:
            self.assertTrue(t["label"].startswith("NSE "))
            self.assertTrue(t["description"])
        self.assertEqual(templates[0]["id"], DEFAULT_THEME)
        self.assertTrue(templates[0]["is_default"])


if __name__ == "__main__":
    unittest.main()
