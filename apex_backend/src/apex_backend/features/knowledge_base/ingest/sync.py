"""
Daily sync CLI.

    cd apex_backend/src
    python -m apex_backend.features.knowledge_base.ingest.sync            # normal (daily) run
    python -m apex_backend.features.knowledge_base.ingest.sync --from 01-12-2026 --to 07-12-2026

Window: first run = last ``KNOWLEDGE_BASE_INITIAL_DAYS`` (7) days. Later runs start from the
last successful run minus ``KNOWLEDGE_BASE_OVERLAP_DAYS`` (3) for late postings, so missed days
are caught up. Older circulars are never deleted. Failed documents are retried on later runs
(up to ``KNOWLEDGE_BASE_MAX_ATTEMPTS``). A lock file stops two runs overlapping.
Refuses to run while ``KNOWLEDGE_BASE_ENABLED`` is off (flag off = no external calls).
"""

from __future__ import annotations

import argparse
import fcntl
import json
import logging
import os
import sys
from collections import Counter
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from typing import Dict, Iterator, List, Optional

from ..config import KnowledgeBaseSettings, get_knowledge_base_settings
from ..sources.base import SourceDocument

logger = logging.getLogger("apex_backend.features.knowledge_base.sync")


class SyncLocked(RuntimeError):
    pass


@contextmanager
def sync_lock(data_dir: str) -> Iterator[None]:
    os.makedirs(data_dir, exist_ok=True)
    path = os.path.join(data_dir, "sync.lock")
    with open(path, "w") as fh:
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise SyncLocked("another knowledge-base sync is already running") from exc
        try:
            yield
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


def sync_window(
    settings: KnowledgeBaseSettings, last_success: Optional[str], today: date
) -> tuple[date, date]:
    if last_success:
        try:
            start = date.fromisoformat(last_success) - timedelta(days=settings.overlap_days)
            return min(start, today), today
        except ValueError:
            pass
    return today - timedelta(days=settings.initial_days - 1), today


def _parse_cli_date(raw: str) -> date:
    return datetime.strptime(raw, "%d-%m-%Y").date()


def run_sync(
    settings: KnowledgeBaseSettings,
    *,
    source=None,
    store=None,
    registry=None,
    embed=None,
    date_from: Optional[date] = None,
    date_to: Optional[date] = None,
    force: bool = False,
    limit: int = 0,
    today: Optional[date] = None,
) -> Dict[str, object]:
    from ..sources.nse_circulars import NseCircularsSource
    from ..store.qdrant_store import KnowledgeStore
    from ..store.registry import Registry
    from .pipeline import Ingestor

    today = today or date.today()
    source = source or NseCircularsSource(settings)
    store = store or KnowledgeStore(settings)
    registry = registry or Registry(settings, client=store.client)
    ingestor = Ingestor(settings, source, store, registry, embed=embed)

    explicit = date_from is not None
    if not explicit:
        state = registry.get_state(source.name)
        date_from, date_to = sync_window(settings, state.get("last_success_date"), today)
    date_to = date_to or today

    docs: List[SourceDocument] = source.list_documents(date_from, date_to)
    keys = {d.doc_key for d in docs}
    for rec in registry.failed(source.name, settings.max_attempts):
        if rec.get("doc_key") not in keys:
            retry = source.doc_from_meta(rec["doc_key"], rec.get("meta") or {})
            if retry:
                docs.append(retry)
                keys.add(retry.doc_key)
    if limit:
        docs = docs[:limit]

    counts: Counter = Counter()
    chunks = 0
    failed: List[str] = []
    for doc in docs:
        out = ingestor.ingest(doc, force=force)
        counts[out.status] += 1
        chunks += out.chunks if out.status in ("indexed", "replaced") else 0
        if out.status == "failed":
            failed.append(out.doc_key)
        logger.info("[knowledge_base] %s %s chunks=%s", out.status, out.doc_key, out.chunks)

    # The listing succeeded, so the window is covered; failed documents are retried next run.
    if not explicit and not limit:
        registry.set_last_success(source.name, date_to.isoformat())

    return {
        "source": source.name,
        "from": date_from.isoformat(),
        "to": date_to.isoformat(),
        "found": len(docs),
        "indexed": counts["indexed"],
        "replaced": counts["replaced"],
        "skipped": counts["skipped"] + counts["unchanged"],
        "failed": counts["failed"],
        "failed_docs": failed[:50],
        "chunks_added": chunks,
    }


def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(description="Sync NSE circulars into the APEX Knowledge Base")
    p.add_argument("--from", dest="date_from", help="start date DD-MM-YYYY (default: automatic window)")
    p.add_argument("--to", dest="date_to", help="end date DD-MM-YYYY (default: today)")
    p.add_argument("--force", action="store_true", help="re-index even if already ingested")
    p.add_argument("--limit", type=int, default=0, help="process at most N documents (testing)")
    args = p.parse_args(argv)

    from apex_backend.config.env_bootstrap import load_monorepo_env

    load_monorepo_env()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    for noisy in ("httpx", "httpcore", "apex_backend.episodic_memory.embeddings_client"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    settings = get_knowledge_base_settings()
    if not settings.enabled:
        print("KNOWLEDGE_BASE_ENABLED is off; nothing to do.", file=sys.stderr)
        return 2
    if not settings.configured:
        print("QDRANT_URL is not set.", file=sys.stderr)
        return 2

    try:
        with sync_lock(settings.data_dir):
            result = run_sync(
                settings,
                date_from=_parse_cli_date(args.date_from) if args.date_from else None,
                date_to=_parse_cli_date(args.date_to) if args.date_to else None,
                force=args.force,
                limit=args.limit,
            )
    except SyncLocked as exc:
        print(str(exc), file=sys.stderr)
        return 3
    print(json.dumps(result, indent=2))
    return 0 if result["failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
