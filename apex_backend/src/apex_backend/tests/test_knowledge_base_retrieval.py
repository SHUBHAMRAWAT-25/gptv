"""Knowledge Base retrieval paths and the chat turn (number lookup, listing filters, hybrid search)."""

from __future__ import annotations

from datetime import date

import pytest

from apex_backend.features.knowledge_base import service
from apex_backend.features.knowledge_base.config import get_knowledge_base_settings
from apex_backend.features.knowledge_base.retrieval import (
    Retriever,
    is_listing_question,
    match_departments,
    parse_circular_refs,
    parse_date_range,
)
from apex_backend.features.knowledge_base.store.qdrant_store import chunk_point_id

from .kb_fakes import FakeStore, fake_embed

TODAY = date(2026, 12, 18)  # Friday


# ── Parsing ──────────────────────────────────────────────────────────────────
@pytest.mark.parametrize(
    "text,expected",
    [
        ("What does NSE/CD/78050 say?", [("NSE/CD/78050", "CD", "78050")]),
        ("explain nse / cmtr / 78049", [("NSE/CMTR/78049", "CMTR", "78049")]),
        ("summarise CD78050 please", [(None, "CD", "78050")]),
        ("details of circular no. 78051", [(None, None, "78051")]),
        ("what is the margin for FY rules", []),
    ],
)
def test_parse_circular_refs(text, expected):
    got = [(r.doc_key, r.dept_code, r.number) for r in parse_circular_refs(text)]
    assert got == expected


@pytest.mark.parametrize(
    "text,expected",
    [
        ("today's circulars", (TODAY, TODAY)),
        ("circulars issued yesterday", (date(2026, 12, 17), date(2026, 12, 17))),
        ("this week in currency derivatives", (date(2026, 12, 14), TODAY)),
        ("last week", (date(2026, 12, 7), date(2026, 12, 13))),
        ("last 3 days", (date(2026, 12, 16), TODAY)),
        ("on 10-12-2026", (date(2026, 12, 10), date(2026, 12, 10))),
        ("between 1 Dec 2026 and December 5, 2026", (date(2026, 12, 1), date(2026, 12, 5))),
        ("since 15/12/2026", (date(2026, 12, 15), TODAY)),
        ("in November 2026", (date(2026, 11, 1), date(2026, 11, 30))),
        ("what is the lot size", None),
    ],
)
def test_parse_date_range(text, expected):
    assert parse_date_range(text, TODAY) == expected


def test_match_departments():
    depts = ["Currency Derivatives", "Capital Market (Equities) Trade", "Capital Market (Equities) Operations"]
    assert match_departments("circulars in Currency Derivatives this week", depts) == ["Currency Derivatives"]
    assert match_departments("capital market circulars today", depts) == depts[1:]
    assert match_departments("what is a circular", depts) == []


@pytest.mark.parametrize(
    "text,listing",
    [
        ("Which circulars were issued today?", True),
        ("list all circulars this week", True),
        ("show latest circulars", True),
        ("what do today's circulars say about mock trading?", False),
        ("explain the margin requirements", False),
    ],
)
def test_is_listing_question(text, listing):
    assert is_listing_question(text) is listing


# ── Retriever with an in-memory store ────────────────────────────────────────
def _payload(key, num, dept, day, idx, text, part="main", count=3):
    return {
        "source": "nse_circulars", "doc_key": key, "display_no": key, "circ_number": num,
        "dept_code": key.split("/")[1], "department": dept, "subject": f"Subject of {num}",
        "date": day.isoformat(), "date_int": day.year * 10000 + day.month * 100 + day.day,
        "file_url": f"https://nsearchives.nseindia.com/content/circulars/{num}.pdf",
        "part": part, "chunk_index": idx, "chunk_count": count, "text": text,
    }


@pytest.fixture
def store():
    s = FakeStore()
    rows = [
        ("NSE/CD/78050", "78050", "Currency Derivatives", TODAY, ["Mock trading on 19 Dec.", "No new version.", "Contact support."]),
        ("NSE/CMTR/78049", "78049", "Capital Market (Equities) Trade", TODAY, ["CM mock trading.", "Timings 10-12.", "Annex list."]),
        ("NSE/FAOP/77900", "77900", "Futures & Options", date(2026, 12, 2), ["Lot size revision.", "Effective Jan.", "Table."]),
    ]
    for key, num, dept, day, texts in rows:
        for i, t in enumerate(texts):
            s.points[chunk_point_id("nse_circulars", key, "main", i)] = _payload(key, num, dept, day, i, t)
    return s


@pytest.fixture
def settings(monkeypatch):
    monkeypatch.setenv("KNOWLEDGE_BASE_ENABLED", "1")
    monkeypatch.setenv("QDRANT_URL", "http://127.0.0.1:6333")
    monkeypatch.delenv("RERANK_SERVICE_URL", raising=False)
    monkeypatch.setenv("KNOWLEDGE_BASE_TOP_K", "2")
    return get_knowledge_base_settings()


def _retriever(settings, store):
    return Retriever(settings, store, embed=fake_embed, today=lambda: TODAY)


def test_number_lookup_returns_whole_circular_in_order(settings, store):
    res = _retriever(settings, store).retrieve("What does CD78050 say?")
    assert res.mode == "document" and res.docs[0].full
    assert [c.payload["chunk_index"] for c in res.docs[0].chunks] == [0, 1, 2]


def test_listing_filters_by_date_and_department(settings, store):
    res = _retriever(settings, store).retrieve("Which circulars were issued today in Currency Derivatives?")
    assert res.mode == "listing"
    assert [r.payload["doc_key"] for r in res.listing] == ["NSE/CD/78050"]
    res2 = _retriever(settings, store).retrieve("list circulars issued this week")
    assert {r.payload["doc_key"] for r in res2.listing} == {"NSE/CD/78050", "NSE/CMTR/78049"}


def test_search_uses_neighbours_and_groups_by_doc(settings, store):
    store.search_order = [chunk_point_id("nse_circulars", "NSE/FAOP/77900", "main", 1)]
    res = _retriever(settings, store).retrieve("When is the lot size revision effective?")
    assert res.mode == "search"
    first = res.docs[0]
    assert first.doc_key == "NSE/FAOP/77900"
    assert [c.payload["chunk_index"] for c in first.chunks] == [0, 1, 2]  # hit ± neighbour window


def test_unknown_number_falls_back_to_search(settings, store):
    res = _retriever(settings, store).retrieve("what is in CD99999")
    assert res.mode == "search"


# ── Chat turn ────────────────────────────────────────────────────────────────
@pytest.fixture
def fake_llm(monkeypatch):
    calls = {"chat": [], "stream": []}

    def chat(messages, **kw):
        calls["chat"].append(kw.get("call_site"))
        return "standalone question about NSE/CD/78050"

    def stream_chat(messages, on_token=None, **kw):
        calls["stream"].append(messages)
        text = "Mock trading is on 19 Dec [NSE/CD/78050]."
        if on_token:
            on_token(text)
        return text

    monkeypatch.setattr(service.llm, "chat", chat)
    monkeypatch.setattr(service.llm, "stream_chat", stream_chat)
    return calls


def test_turn_answers_with_sources(settings, store, fake_llm):
    tokens = []
    out = service.run_chat_turn("What does NSE/CD/78050 say?", on_token=tokens.append, settings=settings,
                                retriever=_retriever(settings, store))
    assert out["answer"].startswith("Mock trading is on 19 Dec")
    assert "**Sources**" in out["answer"] and "NSE/CD/78050" in out["answer"]
    assert "".join(tokens) == out["answer"]
    assert out["knowledge_base"]["mode"] == "document"
    ctx = fake_llm["stream"][0][-1]["content"]
    assert "No new version." in ctx and "Contact support." in ctx  # full circular in context


def test_sources_only_list_cited_circulars(settings, store, fake_llm):
    store.search_order = [chunk_point_id("nse_circulars", "NSE/CD/78050", "main", 0),
                          chunk_point_id("nse_circulars", "NSE/CMTR/78049", "main", 0)]
    out = service.run_chat_turn("When is mock trading?", settings=settings, retriever=_retriever(settings, store))
    tail = out["answer"].split("**Sources**")[1]
    assert "NSE/CD/78050" in tail and "NSE/CMTR/78049" not in tail
    assert [s["circular"] for s in out["knowledge_base"]["sources"]] == ["NSE/CD/78050"]


def test_listing_turn_needs_no_llm(settings, store, fake_llm):
    out = service.run_chat_turn("Which circulars were issued today?", settings=settings,
                                retriever=_retriever(settings, store))
    assert "| Circular | Date | Department | Subject |" in out["answer"]
    assert fake_llm["stream"] == [] and fake_llm["chat"] == []


def test_followup_is_rewritten(settings, store, fake_llm):
    history = [{"role": "user", "content": "Tell me about NSE/CD/78050"}, {"role": "assistant", "content": "..."}]
    service.run_chat_turn("what is its date?", history=history, settings=settings,
                          retriever=_retriever(settings, store))
    assert fake_llm["chat"] == ["knowledge_base_rewrite"]


def test_store_failure_gives_friendly_message(settings, fake_llm):
    class Broken:
        def retrieve(self, q):
            raise ConnectionError("qdrant down")

    out = service.run_chat_turn("anything", settings=settings, retriever=Broken())
    assert out["answer"] == service.UNAVAILABLE and out["confidence"] == 0.0
