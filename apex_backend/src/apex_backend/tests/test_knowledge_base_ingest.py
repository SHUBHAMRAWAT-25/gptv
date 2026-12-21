"""Knowledge Base ingestion: NSE field mapping, safe downloads/ZIPs, chunking, no-repeat pipeline, sync window."""

from __future__ import annotations

import io
import zipfile
from datetime import date

import pytest

from apex_backend.features.knowledge_base.config import get_knowledge_base_settings
from apex_backend.features.knowledge_base.ingest.chunker import chunk_parts
from apex_backend.features.knowledge_base.ingest.pipeline import Ingestor
from apex_backend.features.knowledge_base.ingest.sync import run_sync, sync_window
from apex_backend.features.knowledge_base.models import sparse
from apex_backend.features.knowledge_base.sources.base import Block, Part, SourceDocument
from apex_backend.features.knowledge_base.sources.nse_circulars.api import row_to_document
from apex_backend.features.knowledge_base.sources.nse_circulars.downloader import (
    DownloadError,
    is_allowed_url,
    read_zip_members,
)
from apex_backend.features.knowledge_base.store.qdrant_store import chunk_point_id

from .kb_fakes import FakeRegistry, FakeStore, fake_embed

ROW = {
    "cirDate": "20261218", "cirDisplayDate": "December 18, 2026", "circCategory": "Trading",
    "circCompany": "NSE", "circDepartment": "Currency Derivatives", "circDisplayNo": "NSE/CD/78050",
    "circFileSize": "197 KB", "circFilelink": "https://nsearchives.nseindia.in/content/circulars/CD78050.pdf",
    "circFilename": "CD78050.pdf", "circNumber": "78050", "fileDept": "CD", "fileExt": "pdf",
    "sub": "Mock trading on Saturday,  December 19, 2026",
}


@pytest.fixture
def settings(monkeypatch):
    monkeypatch.setenv("KNOWLEDGE_BASE_ENABLED", "1")
    monkeypatch.setenv("QDRANT_URL", "http://127.0.0.1:6333")
    return get_knowledge_base_settings()


# ── NSE API mapping ──────────────────────────────────────────────────────────
def test_row_mapping_uses_real_field_names():
    doc = row_to_document(ROW, "https://www.nseindia.com")
    assert doc.doc_key == "NSE/CD/78050"
    assert doc.day == date(2026, 12, 18)
    assert doc.meta["circ_number"] == "78050" and doc.meta["dept_code"] == "CD"
    assert doc.meta["department"] == "Currency Derivatives"
    assert doc.meta["subject"] == "Mock trading on Saturday, December 19, 2026"
    assert doc.meta["date"] == "2026-12-18"


def test_row_without_display_no_falls_back_to_dept_and_number():
    row = {**ROW, "circDisplayNo": ""}
    assert row_to_document(row, "https://www.nseindia.com").doc_key == "NSE/CD/78050"


def test_row_missing_link_is_dropped():
    assert row_to_document({**ROW, "circFilelink": ""}, "https://www.nseindia.com") is None


# ── Download safety ──────────────────────────────────────────────────────────
@pytest.mark.parametrize(
    "url,ok",
    [
        ("https://nsearchives.nseindia.com/content/circulars/CD1.pdf", True),
        ("https://www.nseindia.in/x.pdf", True),
        ("https://nseindia.com.evil.example/x.pdf", False),
        ("https://evilnseindia.com/x.pdf", False),
        ("ftp://nseindia.com/x.pdf", False),
        ("file:///etc/passwd", False),
    ],
)
def test_allowlist(url, ok):
    assert is_allowed_url(url, ("nseindia.com", "nseindia.in")) is ok


def _zip(files):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return buf.getvalue()


def test_zip_keeps_annexures_and_skips_junk():
    data = _zip({
        "CD78050.pdf": b"%PDF-1.4 main",
        "annexure/List.xlsx": b"xlsx-bytes",
        "notes.docx": b"docx",
        "__MACOSX/._CD78050.pdf": b"junk",
        "._hidden.pdf": b"junk",
        "inner.zip": b"PK",
        "logo.png": b"img",
    })
    names = [n for n, _ in read_zip_members(data)]
    assert names == ["CD78050.pdf", "List.xlsx", "notes.docx"]


def test_zip_member_limit():
    data = _zip({f"f{i}.txt": b"x" for i in range(201)})
    with pytest.raises(DownloadError):
        read_zip_members(data)


def test_zip_bomb_ratio_rejected():
    data = _zip({"big.txt": b"0" * (5 * 1024 * 1024)})
    with pytest.raises(DownloadError):
        read_zip_members(data)


# ── Chunking ─────────────────────────────────────────────────────────────────
def test_table_kept_whole_and_indices_sequential():
    table = "| A | B |\n|---|---|\n| 1 | 2 |\n| 3 | 4 |"
    parts = [
        Part("main", [Block("1. Intro paragraph about mock trading sessions.\n\n2. Second point " + "x " * 30),
                      Block(table, kind="table", page=1)]),
        Part("List.xlsx", [Block("Annexure rows with enough text to be a chunk.")]),
    ]
    chunks = chunk_parts(parts, size=400, overlap=50)
    assert [c.chunk_index for c in chunks] == list(range(len(chunks)))
    tables = [c for c in chunks if c.kind == "table"]
    assert len(tables) == 1 and tables[0].text == table
    assert chunks[-1].part == "List.xlsx"


def test_big_table_split_repeats_header():
    rows = "\n".join(f"| SYMBOL{i} | {i} |" for i in range(200))
    table = "| Symbol | Qty |\n|---|---|\n" + rows
    chunks = chunk_parts([Part("main", [Block(table, kind="table")])], size=500, overlap=0)
    assert len(chunks) > 1
    assert all(c.text.startswith("| Symbol | Qty |\n|---|---|") for c in chunks)


def test_long_text_overlaps():
    text = " ".join(f"Sentence number {i} about margin rules." for i in range(80))
    chunks = chunk_parts([Part("main", [Block(text)])], size=400, overlap=80)
    assert len(chunks) > 2
    assert all(len(c.text) <= 520 for c in chunks)


# ── Keyword vectors ──────────────────────────────────────────────────────────
def test_circular_reference_variants_share_tokens():
    q = set(sparse.query_vector("NSE/CD/78050")[0])
    for variant in ("CD78050", "cd 78050", "circular 78050"):
        assert q & set(sparse.query_vector(variant)[0])


# ── Pipeline: never ingest twice ─────────────────────────────────────────────
class FakeSource:
    name = "nse_circulars"

    def __init__(self, content=b"%PDF v1"):
        self.content = content
        self.fetches = 0
        self.fail = False

    def list_documents(self, a, b):
        return [row_to_document(ROW, "https://www.nseindia.com")]

    def fetch(self, doc):
        self.fetches += 1
        if self.fail:
            raise RuntimeError("network down")
        return self.content

    def extract(self, doc, data):
        body = "Mock trading will be held on Saturday. " * (8 if data == b"%PDF v1" else 3)
        return [Part("main", [Block(body)]), Part("Annex.xlsx", [Block("Annexure details for members.")])]

    def doc_from_meta(self, key, meta):
        return SourceDocument(self.name, key, meta["file_url"], date.fromisoformat(meta["date"]), meta)


def _ingestor(settings, source):
    store, reg = FakeStore(), FakeRegistry()
    return Ingestor(settings, source, store, reg, embed=fake_embed), store, reg


def test_first_ingest_then_skip_without_download(settings):
    src = FakeSource()
    ing, store, reg = _ingestor(settings, src)
    doc = src.list_documents(None, None)[0]
    first = ing.ingest(doc)
    assert first.status == "indexed" and first.chunks == len(store.points) > 0
    assert store.dim == 3
    second = ing.ingest(doc)
    assert second.status == "skipped" and src.fetches == 1
    assert len(store.points) == first.chunks


def test_point_ids_are_deterministic(settings):
    src = FakeSource()
    ing, store, _ = _ingestor(settings, src)
    ing.ingest(src.list_documents(None, None)[0])
    assert chunk_point_id("nse_circulars", "NSE/CD/78050", "main", 0) in store.points


def test_same_content_new_url_is_not_reindexed(settings):
    src = FakeSource()
    ing, store, reg = _ingestor(settings, src)
    doc = src.list_documents(None, None)[0]
    ing.ingest(doc)
    store.deleted.clear()  # first ingest clears any partial leftovers before upserting
    doc.url = doc.url.replace(".in/", ".com/")
    out = ing.ingest(doc)
    assert out.status == "unchanged" and store.deleted == []
    assert reg.docs[doc.doc_key]["file_url"] == doc.url


def test_replaced_file_replaces_chunks(settings):
    src = FakeSource()
    ing, store, _ = _ingestor(settings, src)
    doc = src.list_documents(None, None)[0]
    ing.ingest(doc)
    before = len(store.points)
    store.deleted.clear()
    src.content = b"%PDF v2"
    doc.url = doc.url + "?v=2"
    out = ing.ingest(doc)
    assert out.status == "replaced" and store.deleted == ["NSE/CD/78050"]
    assert len(store.points) == out.chunks <= before


def test_failure_recorded_and_retried(settings):
    src = FakeSource()
    src.fail = True
    ing, store, reg = _ingestor(settings, src)
    doc = src.list_documents(None, None)[0]
    assert ing.ingest(doc).status == "failed"
    assert reg.docs[doc.doc_key]["status"] == "failed" and reg.docs[doc.doc_key]["attempts"] == 1
    src.fail = False
    assert ing.ingest(doc).status == "indexed"


# ── Sync window and run ──────────────────────────────────────────────────────
def test_sync_window_first_run_and_catch_up(settings):
    today = date(2026, 12, 18)
    assert sync_window(settings, None, today) == (date(2026, 12, 12), today)
    assert sync_window(settings, "2026-12-10", today) == (date(2026, 12, 7), today)


def test_run_sync_records_progress_and_is_idempotent(settings):
    src, store, reg = FakeSource(), FakeStore(), FakeRegistry()
    r1 = run_sync(settings, source=src, store=store, registry=reg, embed=fake_embed, today=date(2026, 12, 18))
    assert r1["indexed"] == 1 and r1["from"] == "2026-12-12"
    assert reg.state["nse_circulars"]["last_success_date"] == "2026-12-18"
    r2 = run_sync(settings, source=src, store=store, registry=reg, embed=fake_embed, today=date(2026, 12, 19))
    assert r2["indexed"] == 0 and r2["skipped"] == 1 and r2["from"] == "2026-12-15"
