"""Content policy regressions (empty-body decks).

A real run produced a deck with titles only: every slide failed
``action_title_too_short`` (a planner-owned field the content pass may not
change), was retried 3x, then replaced by an empty stub; strict grounding then
deleted a slide and the PDF enforcer paired the remaining slides with the wrong
plan entries. These tests pin the fixed behaviour:

* the model's real content is kept (short titles are not a reason to retry);
* the best attempt is kept when soft targets (depth) are missed;
* strict grounding thins a slide (and tops it up from the source) instead of
  deleting it;
* source enforcement pairs slides with their own plan entry by ``_plan_pos``.
"""
from types import SimpleNamespace

from apex_backend.libs.apex_ppt import content as content_mod
from apex_backend.libs.apex_ppt import pdf_source, qa
from apex_backend.libs.apex_ppt.context import AssembledContext, Chunk

GOOD_BULLETS = [
    "NSE-GPT answers policy and circular questions for colleagues in seconds, with citations to the source document.",
    "Teams draft emails, meeting notes and summaries faster, freeing analysts for higher-value review work every day.",
    "Every request stays on premise, so confidential exchange data never leaves the secure NSE network boundary.",
    "Usage analytics show which departments adopt the tool, guiding targeted training and the next feature releases.",
]


def _plan(layout="title_bullets", title="NSE-GPT Benefits"):
    return {"index": 2, "layout": layout, "action_title": title, "content_brief": "Benefits of NSE-GPT"}


def _patch_llm(monkeypatch, responses):
    calls = []

    def fake_call_json(system, user, **kwargs):
        calls.append(user)
        return responses[min(len(calls) - 1, len(responses) - 1)]

    monkeypatch.setattr(content_mod.llm_json, "call_json", fake_call_json)
    monkeypatch.setattr(content_mod, "_slide_cache_file", lambda *a, **k: None)
    return calls


def test_short_planner_title_keeps_content_without_retries(monkeypatch):
    calls = _patch_llm(monkeypatch, [{"bullets": GOOD_BULLETS, "speaker_notes": "Walk through the benefits."}])
    slide, report = content_mod._generate_one(_plan(), AssembledContext(), {"deck_title": "NSE-GPT"})
    assert slide["bullets"] == GOOD_BULLETS
    assert slide["action_title"] == "NSE-GPT Benefits"
    assert report.ok
    assert len(calls) == 1, "a planner-owned title must not trigger content retries"


def test_best_attempt_is_kept_when_depth_target_is_missed(monkeypatch):
    thin = {"bullets": GOOD_BULLETS[:3], "speaker_notes": "n"}
    richer = {"bullets": GOOD_BULLETS[:3] + ["A fourth, shorter point on governance."], "speaker_notes": "n"}
    calls = _patch_llm(monkeypatch, [thin, richer, thin])
    monkeypatch.setitem(content_mod.LAYOUT_SPECS["title_bullets"], "min_word_count", 10_000)
    slide, report = content_mod._generate_one(_plan(), AssembledContext(), {"deck_title": "NSE-GPT"})
    assert len(calls) == content_mod.RETRY_LIMIT + 1
    assert slide["bullets"] == richer["bullets"], "the richest attempt wins, never a stub"
    assert "content_kept_with_problems" in slide["qa_flags"]
    assert "generator_fallback" not in slide.get("qa_flags", [])
    assert report.ok


def test_stub_only_when_model_returns_nothing(monkeypatch):
    _patch_llm(monkeypatch, [None])
    slide, report = content_mod._generate_one(_plan(), AssembledContext(), {"deck_title": "NSE-GPT"})
    assert not report.ok
    assert "generator_fallback" in slide["qa_flags"]
    assert slide["bullets"], "the stub still has visible content"


def _ctx(text):
    return AssembledContext(chunks=[Chunk(source="nl.pdf, p.1", start=0, end=len(text), text=text)])


SOURCE = (
    "NSE-GPT helps colleagues search circulars and internal policies in plain language. "
    "The assistant drafts emails and meeting notes for busy teams across the exchange. "
    "All processing runs on premise inside the secure NSE network for every department. "
    "Adoption grew to 1,200 weekly users across operations and surveillance teams. "
    "Feedback from pilot teams shapes the roadmap for document parsing features."
)


def test_strict_grounding_thins_and_tops_up_instead_of_deleting():
    slides = [
        {"index": 1, "layout": "title_slide", "action_title": "NSE-GPT"},
        {"index": 2, "layout": "title_bullets", "action_title": "NSE-GPT Adoption Across Teams",
         "bullets": [
             "Adoption grew to 1,200 weekly users across operations and surveillance teams.",
             "Adoption reached 9,999 users in the first week of launch across all exchange units.",
             "Cost savings of 45% were achieved in the first quarter across every department.",
             "Policy search is faster for colleagues using plain-language questions every day.",
         ]},
        {"index": 3, "layout": "closing_slide", "action_title": "Thank You"},
    ]
    out, unverified = qa.grounding_check(slides, _ctx(SOURCE))
    assert len(out) == 3, "no slide may be deleted by grounding"
    bullets = out[1]["bullets"]
    assert not any("9,999" in b or "45%" in b for b in bullets)
    assert len(bullets) >= 4, "short lists are topped up from source sentences"
    assert any(b in SOURCE for b in bullets[2:])
    assert unverified


def test_cards_keep_supported_sentences():
    slides = [{"index": 1, "layout": "executive_summary", "action_title": "Why NSE-GPT",
               "cards": [{"headline": "Secure", "body": "All processing runs on premise inside the secure NSE network "
                          "for every department. It cut costs by 37% overnight."}]}]
    out, _ = qa.grounding_check(slides, _ctx(SOURCE))
    body = out[0]["cards"][0]["body"]
    assert "37%" not in body and "on premise" in body


def test_source_enforcement_pairs_by_plan_position_after_a_slide_is_removed():
    plan = SimpleNamespace(slides=[
        {"layout": "title_slide", "action_title": "Deck", "pdf_source_refs": ["nl.pdf, p.1"]},
        {"layout": "executive_summary", "action_title": "Summary", "pdf_source_refs": ["nl.pdf, p.1"]},
        {"layout": "two_column", "action_title": "Benefits", "pdf_source_refs": ["nl.pdf, p.1"]},
        {"layout": "recommendation_card", "action_title": "Recommendations", "pdf_source_refs": ["nl.pdf, p.1"]},
    ])
    slides = [
        {"_plan_pos": 0, "layout": "title_slide", "action_title": "Deck", "speaker_notes": ""},
        {"_plan_pos": 1, "layout": "executive_summary", "action_title": "Summary", "speaker_notes": ""},
        # plan slide 2 was removed; the recommendation slide must keep its own layout
        {"_plan_pos": 3, "layout": "recommendation_card", "action_title": "Recommendations", "speaker_notes": ""},
    ]
    context = SimpleNamespace(presentation_source={"allowed_numbers": [], "limitations": []})
    pdf_source.enforce_source_slides(slides, plan, context)
    assert [s["layout"] for s in slides] == ["title_slide", "executive_summary", "recommendation_card"]


def _pdf_context(allowed=("1,200",), topics=None):
    return SimpleNamespace(presentation_source={
        "allowed_numbers": list(allowed), "limitations": [],
        "topics": topics if topics is not None else [
            {"id": "nl:t1", "filename": "nl.pdf", "page": 1, "title": "Plain-language search",
             "evidence": "Colleagues search circulars in plain language and get cited answers quickly."},
            {"id": "nl:t2", "filename": "nl.pdf", "page": 2, "title": "On-premise security",
             "evidence": "All processing runs on premise inside the secure NSE network boundary."},
        ],
        "metrics": [], "datasets": [],
    })


def test_pdf_enforcement_strips_sentences_not_whole_slides():
    plan = SimpleNamespace(slides=[{"layout": "title_bullets", "action_title": "Adoption Across Teams",
                                    "pdf_source_refs": ["nl.pdf, p.1"]}])
    slides = [{"_plan_pos": 0, "layout": "title_bullets", "action_title": "Adoption Across Teams",
               "speaker_notes": "",
               "bullets": [
                   "Adoption grew to 1,200 weekly users across operations teams. It saved 45% of drafting time.",
                   "Colleagues ask questions in plain English and receive cited answers within seconds.",
                   "Surveillance teams use document summaries to review long circulars faster each week.",
                   "Invented claim with 9,999 users that must be removed from the slide.",
               ]}]
    ctx = _pdf_context()
    pdf_source.enforce_source_slides(slides, plan, ctx)
    s = slides[0]
    assert s["layout"] == "title_bullets" and s["action_title"] == "Adoption Across Teams"
    assert len(s["bullets"]) == 3
    assert s["bullets"][0] == "Adoption grew to 1,200 weekly users across operations teams."
    assert not any("45" in b or "9,999" in b for b in s["bullets"])


def test_pdf_excerpt_fallback_keeps_planned_title_and_never_repeats():
    plan = SimpleNamespace(slides=[
        {"layout": "executive_summary", "action_title": "Why NSE-GPT Matters", "pdf_source_refs": []},
        {"layout": "process_flow", "action_title": "How Colleagues Use It", "pdf_source_refs": []},
    ])
    slides = [
        {"_plan_pos": 0, "layout": "executive_summary", "action_title": "Why NSE-GPT Matters", "speaker_notes": "",
         "cards": [{"headline": "Up 300%", "body": "Usage rose 300% in 2 weeks."}]},
        {"_plan_pos": 1, "layout": "process_flow", "action_title": "How Colleagues Use It", "speaker_notes": "",
         "steps": [{"label": "Step 7", "text": "77 users"}]},
    ]
    pdf_source.enforce_source_slides(slides, plan, _pdf_context(allowed=()))
    assert [s["action_title"] for s in slides] == ["Why NSE-GPT Matters", "How Colleagues Use It"]
    assert slides[0]["bullets"] != slides[1]["bullets"], "fallback slides must not be identical"


def test_duplicate_columns_trigger_one_retry_for_distinct_points(monkeypatch):
    same = ["Reads very fast and responds in seconds to plain English questions.",
            "No technical knowledge is required to start using the assistant.",
            "Handles summaries, drafts and comparisons for everyday work."]
    dup = {"columns": [{"header": "Reading Speed", "items": same}, {"header": "Response Time", "items": same}],
           "speaker_notes": "n"}
    distinct = {"columns": [{"header": "Reading Speed", "items": same},
                            {"header": "Response Time", "items": [
                                "Answers arrive in seconds, even for long circulars and policy documents.",
                                "Follow-up questions reuse context, so colleagues refine answers quickly.",
                                "Attachments are processed inside the network without manual uploads elsewhere."]}],
                "speaker_notes": "n"}
    calls = _patch_llm(monkeypatch, [dup, distinct])
    monkeypatch.setitem(content_mod.LAYOUT_SPECS["two_column"], "min_word_count", 1)
    slide, _ = content_mod._generate_one(_plan("two_column", "Speed vs Accuracy"), AssembledContext(), {})
    assert len(calls) == 2
    assert "repeated_items" in calls[1]
    assert slide["columns"][1]["items"] != slide["columns"][0]["items"]
