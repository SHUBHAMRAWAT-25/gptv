import types
from unittest.mock import MagicMock, patch
try:
    import pytest
except ImportError:
    pytest = None

from app.features.ppt.apex_ppt.template_chooser import choose_template
from app.features.ppt.apex_ppt.prompts import PPT_ASK_MARKER
from app.features.ppt.apex_ppt.pipeline import run_pipeline, _store_has_sources
from app.features.ppt.apex_ppt.state import SessionState


def _make_empty_store():
    store = types.SimpleNamespace(
        pdf_indexes={},
        word_files={},
        excel_files={},
        csv_files={},
        email_files={},
        html_files={},
        code_files={},
        raw_bytes={},
    )
    store._apex_ppt_session = SessionState("test-session")
    return store


def test_choose_template():
    theme, reason = choose_template("I need a ppt on MOM")
    assert theme == "nse_corporate"
    assert reason == "meeting review"

    theme_board, reason_board = choose_template("Executive deck for the board of directors")
    assert theme_board == "nse_dark_blue"
    assert reason_board == "board and leadership"

    theme_gib, reason_gib = choose_template("xyz random string 123")
    assert theme_gib is None
    assert reason_gib == ""


def test_fresh_short_request_asks_for_data():
    store = _make_empty_store()
    result = run_pipeline("I need a ppt on MOM", store=store)

    assert result["ppt_bytes"] == b""
    assert PPT_ASK_MARKER in result["report"]
    assert "No data, use general knowledge" in result["followup_questions"]
    assert store._apex_ppt_session.pending_ppt_query == "I need a ppt on MOM"


def test_reply_turn_no_data():
    store = _make_empty_store()
    history = [
        {"role": "user", "content": "I need a ppt on MOM"},
        {"role": "assistant", "content": f"{PPT_ASK_MARKER} Paste the notes..."},
    ]
    store._apex_ppt_session.pending_ppt_query = "I need a ppt on MOM"

    called_kwargs = {}

    def fake_generate_fast(query, st, hist, cb, t0, source="documents", extra_text=""):
        called_kwargs["query"] = query
        called_kwargs["source"] = source
        return {
            "report": "Generated standard deck",
            "ppt_bytes": b"fake_bytes",
            "ppt_filename": "deck.pptx",
            "followup_questions": [],
            "confidence": 0.9,
            "unverified": [],
        }

    with patch("app.features.ppt.apex_ppt.pipeline._generate_fast", side_effect=fake_generate_fast):
        result = run_pipeline("no data, use general knowledge", store=store, conversation_history=history)

    assert called_kwargs.get("query") == "I need a ppt on MOM"
    assert called_kwargs.get("source") == "none"
    assert store._apex_ppt_session.pending_ppt_query is None
    assert result["ppt_bytes"] == b"fake_bytes"


def test_with_source_files_generates_documents():
    store = _make_empty_store()
    store.word_files = {"doc1.docx": b"dummy content"}

    called_kwargs = {}

    def fake_generate_fast(query, st, hist, cb, t0, source="documents", extra_text=""):
        called_kwargs["query"] = query
        called_kwargs["source"] = source
        return {
            "report": "Generated strict deck",
            "ppt_bytes": b"fake_bytes",
            "ppt_filename": "deck.pptx",
            "followup_questions": [],
            "confidence": 0.9,
            "unverified": [],
        }

    # Fresh message with files attached directly generates
    with patch("app.features.ppt.apex_ppt.pipeline._generate_fast", side_effect=fake_generate_fast):
        res1 = run_pipeline("I need a ppt on MOM", store=store)

    assert called_kwargs.get("source") == "documents"
    assert res1["ppt_bytes"] == b"fake_bytes"

    # Reply turn with file also generates with source="documents"
    history = [
        {"role": "user", "content": "I need a ppt on MOM"},
        {"role": "assistant", "content": f"{PPT_ASK_MARKER} Paste the notes..."},
    ]
    store._apex_ppt_session.pending_ppt_query = "I need a ppt on MOM"
    called_kwargs.clear()

    with patch("app.features.ppt.apex_ppt.pipeline._generate_fast", side_effect=fake_generate_fast):
        res2 = run_pipeline("Here is the document", store=store, conversation_history=history)

    assert called_kwargs.get("query") == "I need a ppt on MOM"
    assert called_kwargs.get("source") == "documents"
    assert store._apex_ppt_session.pending_ppt_query is None
    assert res2["ppt_bytes"] == b"fake_bytes"


if __name__ == "__main__":
    test_choose_template()
    print("test_choose_template: PASSED")
    test_fresh_short_request_asks_for_data()
    print("test_fresh_short_request_asks_for_data: PASSED")
    test_reply_turn_no_data()
    print("test_reply_turn_no_data: PASSED")
    test_with_source_files_generates_documents()
    print("test_with_source_files_generates_documents: PASSED")
    print("All 4 autoflow tests passed successfully.")
