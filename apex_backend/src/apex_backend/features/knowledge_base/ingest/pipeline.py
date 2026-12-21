"""
One document through the pipeline: dedupe → download → extract → chunk → embed → upsert → mark done.

No document is ingested twice:
  1. The registry is checked first: a document already "done" with the same file URL is
     skipped without downloading.
  2. If the URL changed, the file is downloaded and its SHA-256 compared: same content is only
     re-recorded; different content replaces the old chunks (deleted, then re-inserted).
  3. Point ids are derived from (source, doc_key, part, chunk_index), so a rerun after a crash
     overwrites the same points instead of adding copies.
"""

from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass
from typing import Callable, List, Optional, Sequence

from ..config import KnowledgeBaseSettings
from ..models import sparse
from ..sources.base import Source, SourceDocument
from ..store.qdrant_store import ChunkPoint, KnowledgeStore, chunk_point_id, date_to_int
from ..store.registry import Registry
from .chunker import Chunk, chunk_parts

logger = logging.getLogger(__name__)

EmbedFn = Callable[[Sequence[str]], List[List[float]]]


@dataclass
class IngestOutcome:
    doc_key: str
    status: str            # "indexed" | "replaced" | "skipped" | "unchanged" | "failed"
    chunks: int = 0
    error: str = ""


def embedding_text(meta: dict, chunk: Chunk) -> str:
    """Chunk text with the circular's identity in front, so every chunk is findable by number,
    date, department and subject even when its own text does not mention them."""
    head = " | ".join(
        x for x in (meta.get("display_no"), meta.get("date"), meta.get("department"), meta.get("subject")) if x
    )
    part = "" if chunk.part == "main" else f"\nAnnexure: {chunk.part}"
    return f"{head}{part}\n\n{chunk.text}"


class Ingestor:
    def __init__(
        self,
        settings: KnowledgeBaseSettings,
        source: Source,
        store: KnowledgeStore,
        registry: Registry,
        embed: Optional[EmbedFn] = None,
    ) -> None:
        if embed is None:
            from ..models.embeddings import embed_texts as embed
        self.settings = settings
        self.source = source
        self.store = store
        self.registry = registry
        self.embed = embed
        self._collection_ready = False

    def ingest(self, doc: SourceDocument, force: bool = False) -> IngestOutcome:
        src = self.source.name
        rec = self.registry.get(src, doc.doc_key)
        already = bool(rec and rec.get("status") == "done")
        if already and not force and rec.get("file_url") == doc.url:
            return IngestOutcome(doc.doc_key, "skipped", int(rec.get("chunk_count") or 0))

        try:
            data = self.source.fetch(doc)
            file_hash = hashlib.sha256(data).hexdigest()
            if already and not force and rec.get("file_hash") == file_hash:
                self.registry.mark_done(
                    src, doc.doc_key, file_url=doc.url, file_hash=file_hash,
                    chunk_count=int(rec.get("chunk_count") or 0), meta=doc.meta,
                )
                return IngestOutcome(doc.doc_key, "unchanged", int(rec.get("chunk_count") or 0))

            parts = self.source.extract(doc, data)
            chunks = chunk_parts(parts, self.settings.chunk_chars, self.settings.chunk_overlap)
            if not chunks:
                raise ValueError("no text could be extracted (scanned file? enable KNOWLEDGE_BASE_OCR_ENABLED)")

            texts = [embedding_text(doc.meta, c) for c in chunks]
            dense = self.embed(texts)
            if not self._collection_ready:
                self.store.ensure_collection(len(dense[0]))
                self._collection_ready = True

            points = [
                ChunkPoint(
                    id=chunk_point_id(src, doc.doc_key, c.part, c.chunk_index),
                    dense=vec,
                    sparse=sparse.document_vector(text),
                    payload={
                        **doc.meta,
                        "source": src,
                        "doc_key": doc.doc_key,
                        "date_int": date_to_int(doc.day),
                        "part": c.part,
                        "chunk_index": c.chunk_index,
                        "chunk_count": len(chunks),
                        "page": c.page,
                        "kind": c.kind,
                        "text": c.text,
                    },
                )
                for c, vec, text in zip(chunks, dense, texts)
            ]
            # Replace, never append: a new version may have fewer chunks than the old one.
            self.store.delete_doc(src, doc.doc_key)
            self.store.upsert(points)
            self.registry.mark_done(
                src, doc.doc_key, file_url=doc.url, file_hash=file_hash, chunk_count=len(points), meta=doc.meta
            )
            return IngestOutcome(doc.doc_key, "replaced" if already else "indexed", len(points))
        except Exception as exc:
            err = f"{type(exc).__name__}: {exc}"
            attempts = self.registry.mark_failed(src, doc.doc_key, error=err, meta=doc.meta)
            logger.warning("[knowledge_base] %s failed (attempt %s): %s", doc.doc_key, attempts, err)
            return IngestOutcome(doc.doc_key, "failed", 0, err)
