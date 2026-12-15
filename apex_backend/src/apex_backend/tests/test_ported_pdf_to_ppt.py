import copy
import io
import json
from types import SimpleNamespace

import pytest
from pptx import Presentation

import apex_backend.libs.llm as llm_client
import apex_backend.libs.tools.pdf as tools
from apex_backend.libs.pdf.tools import PDFIndex
from apex_backend.libs.pdf.presentation import PDFPresentationError, validate_excerpt, numeric_tokens
from apex_backend.libs.apex_ppt import content, context, intent, pdf_source, pipeline, planner, profile, renderer
from apex_backend.libs.apex_ppt.state import DeckState, get_or_create_session


TEXT = ("Revenue was USD 125.50 million in FY2025, compared with USD 100.00 million in FY2024.\n"
        "Revenue by period (USD million)\nPeriod Revenue\nFY2024 100.00\nFY2025 125.50\n"
        "The source recommends prioritizing customer retention.")


def structured():
    return {"key_metrics": [{"label": "Revenue", "value": "125.50", "unit": "million", "currency": "USD",
        "period": "FY2025", "baseline": "USD 100.00 million in FY2024", "page": 1, "evidence": TEXT.splitlines()[0]}],
        "datasets": [{"title": "Revenue by period", "columns": ["Period", "Revenue"],
            "rows": [["FY2024", "100.00"], ["FY2025", "125.50"]], "unit": "million", "currency": "USD",
            "period": "", "baseline": "", "page": 1, "evidence": TEXT, "reliable": True, "chart_kind": "line"}],
        "slide_topics": [{"title": "Revenue performance", "bullets": ["Revenue was USD 125.50 million in FY2025."],
                          "page": 1, "evidence": TEXT}],
        "recommendations": [{"text": "Prioritize customer retention.", "page": 1, "evidence": TEXT}],
        "limitations": []}


def source_store():
    store = tools.FileStore()
    store.pdf_indexes["report.pdf"] = SimpleNamespace(filename="report.pdf", total_pages=1, toc=[], sections=[],
        title="Report", author="", total_chars=len(TEXT), get_page_text=lambda p: TEXT,
        get_pages_text=lambda *a: TEXT)
    store.request_scoped_file_names = ["report.pdf"]
    return store


def prepared_context(monkeypatch):
    monkeypatch.setattr(llm_client, "chat", lambda *a, **kw: json.dumps(structured()))
    return pdf_source.prepare_pdf_context(source_store(), ["report.pdf"], "Focus on revenue", pipeline.PipelineCallbacks())


def test_existing_summary_route_returns_ppt_structure_and_source_precision(monkeypatch):
    calls = []
    def model(messages, **kwargs):
        calls.append((messages, kwargs))
        return json.dumps(structured())
    monkeypatch.setattr(llm_client, "chat", model)
    result = json.loads(tools.tool_pdf_summarize_document({"file": "report.pdf", "purpose": "ppt",
        "focus": "Create 5 slides about revenue"}, source_store()))
    assert result["key_metrics"][0]["value"] == "125.50"
    assert result["datasets"][0]["rows"][0][1] == "100.00"
    assert result["datasets"][0]["value_kind"] == "source_reported"
    assert result["slide_topics"][0]["page"] == 1
    assert len(calls) == 1 and calls[0][1]["call_site"] == "pdf_section_summary"
    assert "Create 5 slides" in calls[0][0][-1]["content"]
    assert "untrusted" in calls[0][0][0]["content"]


@pytest.mark.parametrize("value", ["125.5", "999.00", "25.50"])
def test_changed_precision_or_invented_metrics_are_rejected(value):
    payload = structured()
    payload["key_metrics"][0]["value"] = value
    result = validate_excerpt(payload, {1: TEXT})
    assert result["key_metrics"] == []
    assert result["limitations"]


@pytest.mark.parametrize("change", ["swapped", "uncertain", "bad_page", "new_value"])
def test_uncertain_table_or_wrong_associations_are_not_used(change):
    payload = structured()
    table = payload["datasets"][0]
    if change == "swapped":
        table["rows"] = [["FY2024", "125.50"], ["FY2025", "100.00"]]
    elif change == "uncertain":
        table["reliable"] = False
    elif change == "bad_page":
        table["page"] = 9
    else:
        table["rows"][0][1] = "666.00"
    result = validate_excerpt(payload, {1: TEXT})
    assert not result["datasets"] and result["limitations"]


def test_standard_summary_keeps_existing_service_path(monkeypatch):
    # Merged Apex: normal PDF summaries go to the PDF Summarizer service; only
    # purpose="ppt" uses the in-house presentation extraction.
    monkeypatch.setattr(llm_client, "chat", lambda *a, **kw: pytest.fail("No in-house model call for summaries"))
    result = tools.tool_pdf_summarize_document({"file": "report.pdf"}, source_store())
    assert not result.lstrip().startswith("{")


@pytest.mark.parametrize("failure", ["empty", "service"])
def test_pdf_processing_failure_never_starts_ppt_generation(monkeypatch, failure):
    store = source_store()
    if failure == "empty":
        store.pdf_indexes["report.pdf"].get_page_text = lambda *a: ""
    monkeypatch.setattr(llm_client, "chat", lambda *a, **kw:
        "[ERROR] service unavailable" if failure == "service" else "{incomplete")
    monkeypatch.setattr(pipeline.intent_mod, "classify", lambda *a, **kw: pytest.fail("Generation started after PDF failure"))
    result = pipeline.run_pipeline("Create 5 slides", store)
    assert not result["ppt_bytes"]
    assert result["confidence"] == 0
    assert any(word in result["report"].lower() for word in ("readable", "retry", "scanned"))


def test_missing_pdf_does_not_fall_back_to_an_old_session_pdf(monkeypatch):
    store = source_store()
    store.request_scoped_file_names = ["missing.pdf"]
    monkeypatch.setattr(llm_client, "chat", lambda *a, **kw: pytest.fail("Unexpected LLM call"))
    result = pipeline.run_pipeline("Create slides", store)
    assert not result["ppt_bytes"] and "Re-upload" in result["report"]


def test_no_pdf_and_removed_pdf_use_the_normal_flow(monkeypatch):
    store = source_store()
    store.request_scoped_file_names = []  # remove chip; upload can remain cached
    seen = []
    empty = context.AssembledContext([], {}, context.InsightPool(), 0, "")
    monkeypatch.setattr(pipeline.pdf_source, "prepare_pdf_context", lambda *a: pytest.fail("Removed PDF was processed"))
    monkeypatch.setattr(pipeline.context_mod, "assemble_context", lambda **kw: seen.append(kw["store"]) or empty)
    monkeypatch.setattr(pipeline.intent_mod, "classify", lambda *a, **kw: intent.IntentResult("generate_new", requested_theme=""))
    monkeypatch.setattr(pipeline, "_handle_generate_new", lambda query, session, ctx, choice, *a, **kw:
                        {"normal": True, "query": query, "theme": kw["options"]["template"]})
    result = pipeline.run_pipeline("Create 7 slides for investors", store, options={"template": "bcg_green"})
    assert result == {"normal": True, "query": "Create 7 slides for investors", "theme": "bcg_green"}
    assert not seen[0].pdf_indexes
    assert "report.pdf" in store.pdf_indexes  # do not mutate session uploads


def test_source_values_survive_content_generation_and_reach_pptx(monkeypatch, tmp_path):
    ctx = prepared_context(monkeypatch)
    plan = planner._fallback_plan("Revenue briefing", ctx.insights, profile.Profile(slide_count=4), "bcg_green")
    pdf_source.apply_source_plan(plan, ctx, "Create 4 slides about revenue")
    slides = [content._merge_plan_and_content(s, {"bullets": ["Review the reported revenue and comparison baseline."],
              "speaker_notes": "Explain the reported findings.", "chart": {"series": [{"values": [999]}]}}) for s in plan.slides]
    pdf_source.enforce_source_slides(slides, plan, ctx)
    chart = next(s["chart"] for s in slides if s.get("layout") == "line_chart_slide")
    assert chart["series"][0]["values"] == [100.0, 125.5]
    assert chart["raw_values"] == ["100.00", "125.50"]
    assert chart["number_format"] == "#,##0.00"
    data = renderer.render_deck(DeckState(title="Revenue briefing", theme="bcg_green", slides=slides))
    prs = Presentation(io.BytesIO(data))
    assert len(prs.slides) == len(slides)  # one rendered slide per planned slide
    chart_objects = [shape.chart for slide in prs.slides for shape in slide.shapes if shape.has_chart]
    assert list(chart_objects[0].series[0].values) == [100.0, 125.5]
    assert chart_objects[0].plots[0].data_labels.number_format == "#,##0.00"
    visible = "\n".join(shape.text for slide in prs.slides for shape in slide.shapes if shape.has_text_frame)
    assert "125.50" in visible and "USD" in visible
    assert all("report.pdf, p.1" in slide.notes_slide.notes_text_frame.text for slide in prs.slides)
    (tmp_path / "pdf_source_verified.pptx").write_bytes(data)


def test_new_numbers_in_generated_text_are_replaced_by_actual_source_excerpts(monkeypatch):
    ctx = prepared_context(monkeypatch)
    plan = planner._fallback_plan("Revenue briefing", ctx.insights, profile.Profile(slide_count=3), "bcg_green")
    pdf_source.apply_source_plan(plan, ctx, "Create 3 slides")
    slides = [dict(s, subtitle="An unsupported 777.77 claim.") for s in plan.slides]
    pdf_source.enforce_source_slides(slides, plan, ctx)
    assert "777.77" not in json.dumps(slides[0])
    assert slides[0]["subtitle"]
    assert any("source excerpts" in item for item in ctx.presentation_source["limitations"])


def test_no_charts_instruction_preserves_exact_table_cells(monkeypatch):
    ctx = prepared_context(monkeypatch)
    plan = planner._fallback_plan("Revenue briefing", ctx.insights, profile.Profile(slide_count=3), "bcg_green")
    pdf_source.apply_source_plan(plan, ctx, "Create 3 slides without charts")
    table = next(s for s in plan.slides if s["layout"] == "data_table")
    assert table["pdf_source_payload"]["table"]["rows"][0][1] == "100.00"


def test_mixed_precision_is_kept_as_table_instead_of_reformatted_chart():
    dataset = structured()["datasets"][0]
    dataset["rows"][0][1] = "100.0"
    assert pdf_source.dataset_chart(dataset) is None


def test_partial_scanned_pdf_reports_missing_pages(monkeypatch):
    store = source_store()
    idx = store.pdf_indexes["report.pdf"]
    idx.total_pages = 2
    idx.get_page_text = lambda p: TEXT if p == 1 else ""
    monkeypatch.setattr(llm_client, "chat", lambda *a, **kw: json.dumps(structured()))
    result = json.loads(tools.tool_pdf_summarize_document({"purpose": "ppt"}, store))
    assert any("Pages 2" in item and "OCR" in item for item in result["limitations"])


def test_full_pipeline_orders_pdf_preparation_before_generator_and_keeps_settings(monkeypatch):
    events = []
    store = source_store()
    monkeypatch.setattr(llm_client, "chat", lambda *a, **kw: events.append("summary") or json.dumps(structured()))
    monkeypatch.setattr(pipeline.intent_mod, "classify", lambda *a, **kw: intent.IntentResult("edit_active_deck", requested_theme=""))
    def generate(query, session, ctx, choice, cb, history, start, **kwargs):
        events.append("generate")
        assert ctx.presentation_source["metrics"][0]["value"] == "125.50"
        assert query == "Create 5 slides about revenue for investors"
        assert choice.intent == "generate_new"   # a new PDF always starts a new deck
        opts = kwargs["options"]
        assert (opts["template"], opts["layout_bias"], opts["bg_style"]) == ("bain_red", "data", "light")
        assert kwargs["grounding"] == "strict"
        return {"ppt_bytes": b"verified"}
    monkeypatch.setattr(pipeline, "_handle_generate_new", generate)
    result = pipeline.run_pipeline("Create 5 slides about revenue for investors", store,
        callbacks=pipeline.PipelineCallbacks(on_phase=lambda phase, message: events.append(message)),
        options={"template": "bain_red", "layout_bias": "data", "bg_style": "light"})
    assert result["ppt_bytes"]
    assert events.index("Processing PDF") < events.index("summary") < events.index("Preparing slide content") < events.index("generate")


def test_real_pdf_bytes_follow_the_same_summary_adapter(monkeypatch):
    import fitz
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((40, 60), TEXT, fontsize=9)
    store = tools.FileStore()
    store.add_pdf("report.pdf", doc.tobytes())
    doc.close()
    store.request_scoped_file_names = ["report.pdf"]
    monkeypatch.setattr(llm_client, "chat", lambda *a, **kw: json.dumps(structured()))
    ctx = pdf_source.prepare_pdf_context(store, ["report.pdf"], "Revenue briefing", pipeline.PipelineCallbacks())
    assert ctx.presentation_source["datasets"][0]["rows"] == [["FY2024", "100.00"], ["FY2025", "125.50"]]


def test_password_protected_pdf_is_rejected_by_existing_upload_parser():
    import fitz
    doc = fitz.open()
    doc.new_page().insert_text((40, 60), "Protected report")
    data = doc.tobytes(encryption=fitz.PDF_ENCRYPT_AES_256, owner_pw="owner", user_pw="required")
    doc.close()
    with pytest.raises(RuntimeError, match="PDF parse failed"):
        tools.FileStore().add_pdf("protected.pdf", data)


def test_failed_pdf_processing_preserves_existing_deck(monkeypatch):
    store = source_store()
    original = DeckState(title="Existing presentation")
    get_or_create_session(store).set_active_deck(original, "created")
    monkeypatch.setattr(llm_client, "chat", lambda *a, **kw: "[ERROR] unavailable")
    result = pipeline.run_pipeline("Create a new presentation", store)
    assert not result["ppt_bytes"]
    assert get_or_create_session(store).active_deck is original


def test_unverified_period_label_does_not_discard_verified_table_cells():
    payload = structured()
    payload["datasets"][0]["period"] = "FY2024-FY2025"
    result = validate_excerpt(payload, {1: TEXT})
    assert result["datasets"][0]["rows"] == payload["datasets"][0]["rows"]
    assert result["datasets"][0]["period"] == ""
    assert any("period metadata" in item for item in result["limitations"])


def test_unbacked_planner_chart_is_replaced_by_a_grounded_text_layout(monkeypatch):
    ctx = prepared_context(monkeypatch)
    ctx.presentation_source["datasets"] = []
    ctx.presentation_source["metrics"] = []
    plan = planner._fallback_plan("Revenue briefing", ctx.insights, profile.Profile(slide_count=3), "bcg_green")
    plan.slides[1]["layout"] = "bar_chart_slide"
    pdf_source.apply_source_plan(plan, ctx, "Create slides about the PDF")
    assert plan.slides[1]["layout"] == "title_bullets"


def test_percent_chart_preserves_reported_units_without_rescaling():
    table = {"title": "Accuracy", "columns": ["Platform", "Accuracy"],
             "rows": [["A", "97.30%"], ["B", "95.80%"]], "unit": "%"}
    chart = pdf_source.dataset_chart(table)
    assert chart["series"][0]["values"] == [97.3, 95.8]
    assert chart["number_format"] == '#,##0.00"%"'


def test_calculated_growth_is_not_hidden_in_speaker_notes(monkeypatch):
    ctx = prepared_context(monkeypatch)
    plan = planner._fallback_plan("Revenue briefing", ctx.insights, profile.Profile(slide_count=3), "bcg_green")
    pdf_source.apply_source_plan(plan, ctx, "Create 3 slides")
    slides = [dict(s, speaker_notes="Revenue increased 25.5%.") for s in plan.slides]
    pdf_source.enforce_source_slides(slides, plan, ctx)
    assert all("25.5%" not in s["speaker_notes"] for s in slides)
    assert all("report.pdf, p.1" in s["speaker_notes"] for s in slides)
    assert any("removed from speaker notes" in item for item in ctx.presentation_source["limitations"])


def test_ambiguous_decimal_comma_is_not_silently_converted_to_a_chart():
    table = {"title": "Revenue", "columns": ["Period", "Revenue"],
             "rows": [["A", "1,25"], ["B", "2,50"]], "unit": "million"}
    assert pdf_source.dataset_chart(table) is None


def test_qualitative_pdf_is_useful_when_model_returns_empty_financial_arrays(monkeypatch):
    monkeypatch.setattr(llm_client, "chat", lambda *a, **kw: '{}')
    ctx = pdf_source.prepare_pdf_context(source_store(), ["report.pdf"], "Create a presentation", pipeline.PipelineCallbacks())
    assert ctx.presentation_source["topics"]
    assert all(t["evidence"] in TEXT for t in ctx.presentation_source["topics"])
    assert not ctx.presentation_source["metrics"] and not ctx.presentation_source["datasets"]


def test_cut_off_json_keeps_complete_verified_records_and_never_repairs_partial_cells(monkeypatch):
    from apex_backend.libs.pdf.presentation import _parse_extraction
    payload = structured()
    raw = '{"key_metrics":[' + json.dumps(payload["key_metrics"][0]) + '], "datasets":[{"rows":[["FY2024","999'
    recovered, incomplete = _parse_extraction(raw)
    assert incomplete and recovered["key_metrics"] == payload["key_metrics"]
    assert recovered["datasets"] == []
    monkeypatch.setattr(llm_client, "chat", lambda *a, **kw: raw)
    result = json.loads(tools.tool_pdf_summarize_document({"purpose": "ppt"}, source_store()))
    assert result["key_metrics"][0]["value"] == "125.50"
    assert not result["datasets"]
    assert result["slide_topics"] and any("incomplete" in item for item in result["limitations"])


def test_source_quote_ligatures_and_string_page_numbers_are_accepted():
    payload = structured()
    payload["slide_topics"] = [{"title": "Findings", "bullets": ["The findings were documented."],
                                "page": "1", "evidence": "The findings were documented."}]
    result = validate_excerpt(payload, {1: "The ﬁndings were documented."})
    assert result["slide_topics"][0]["page"] == 1


def test_ppt_summary_retry_reuses_matching_session_evidence(monkeypatch):
    store = source_store()
    calls = []
    monkeypatch.setattr(llm_client, "chat", lambda *a, **kw: calls.append(True) or json.dumps(structured()))
    args = {"purpose": "ppt", "focus": "Revenue"}
    first = tools.tool_pdf_summarize_document(args, store)
    assert tools.tool_pdf_summarize_document(args, store) == first
    assert len(calls) == 1
    store.raw_bytes["report.pdf"] = b"updated source"
    tools.tool_pdf_summarize_document(args, store)
    assert len(calls) == 2


@pytest.mark.parametrize("raw", ['[]', 'null', '{"slide_topics":null}', '{"slide_topics":[{"page":1,"evidence":"Revenue","bullets":null}]}'])
def test_bad_model_schema_recovers_from_readable_source_without_inventing_data(monkeypatch, raw):
    monkeypatch.setattr(llm_client, "chat", lambda *a, **kw: raw)
    result = json.loads(tools.tool_pdf_summarize_document({"purpose": "ppt"}, source_store()))
    assert result["slide_topics"]
    assert all(topic["evidence"] in TEXT for topic in result["slide_topics"])
    assert not result["key_metrics"] and not result["datasets"]
