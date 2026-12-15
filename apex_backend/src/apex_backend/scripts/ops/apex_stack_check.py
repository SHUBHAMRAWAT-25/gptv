#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
APEX ``coding_assistant`` — full stack health check (standalone, single file).

**Checks (aligned with this repo’s code paths):**
  1) Third-party imports from ``requirements.txt`` (FastAPI, agents, PPT, PDF, SQL, etc.)
  2) APEX in-repo modules: ``apex_ppt`` (schemas, themes, state) + ``apex_backend.models`` (no ``llm_client`` / no ``.env`` load)
  3) Minimal in-memory smokes: ``python-pptx`` deck, ``pypdf`` page round-trip
  4) Redis: PING + SET/GET/DEL
  5) Two LLM probes over OpenAI-compatible ``POST /chat/completions`` (text model + vision model) via ``requests`` only

**This script never loads** ``.env`` **or** ``llm.env``. Use optional ``--use-process-env`` to copy
**already-exported** shell environment variables into CLI defaults (it still does not read a file).

Examples::

  cd APEX_Backend/coding_assistant
  python apex_stack_check.py
  python apex_stack_check.py --llm-key gsk_your_groq_key
  python apex_stack_check.py --use-process-env
  python apex_stack_check.py --no-llm --no-redis
  python apex_stack_check.py --strict --optional-imports
"""

from __future__ import annotations

import argparse
import importlib
import importlib.util
import io
import json
import os
import sys
import time
import traceback
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, List, Optional, Tuple
from urllib.parse import quote_plus

# Parent directory = ``coding_assistant/`` (APEX server package root for imports)
_SCRIPT_DIR = Path(__file__).resolve().parent

# Defaults mirror ``llm_client`` / ``redis_store`` *before* env overlay; override via CLI.
_DEFAULT_LLM_URL = "https://api.groq.com/openai/v1/chat/completions"
_DEFAULT_LLM_MODEL = "llama-3.3-70b-versatile"
_DEFAULT_VISION_URL = "https://api.groq.com/openai/v1/chat/completions"
_DEFAULT_VISION_MODEL = "llama-3.2-11b-vision-preview"
_DEFAULT_REDIS_HOST = "127.0.0.1"
_DEFAULT_REDIS_PORT = 6379
_DEFAULT_REDIS_DB = 0

# (pip / requirements name, one or more import module names to try, left-to-right)
# Sources: requirements.txt + grep across ``apex_backend``, ``universal_*.py``, ``pdf_tools``,
# ``pex_ppt``, ``llm_client``, ``redis_store``, ``mom_orchestrator``, ``research_orchestrator``.
IMPORT_CHECKS: List[Tuple[str, Tuple[str, ...]]] = [
    ("fastapi", ("fastapi",)),
    ("uvicorn", ("uvicorn",)),
    ("pydantic", ("pydantic",)),
    ("starlette", ("starlette",)),
    ("redis", ("redis",)),
    ("requests", ("requests",)),
    ("sqlalchemy", ("sqlalchemy",)),
    ("pandas", ("pandas",)),
    ("openpyxl", ("openpyxl",)),
    ("xlrd", ("xlrd",)),
    ("pdfplumber", ("pdfplumber",)),
    ("pymupdf (fitz)", ("fitz",)),
    ("pypdf", ("pypdf",)),
    ("python-docx (docx)", ("docx",)),
    ("python-pptx (pptx)", ("pptx",)),
    ("beautifulsoup4 (bs4)", ("bs4",)),
    ("lxml", ("lxml", "lxml.etree")),
    ("Pillow (PIL)", ("PIL",)),
    ("fpdf2 (fpdf)", ("fpdf",)),
    ("tabulate", ("tabulate",)),
    ("tiktoken", ("tiktoken",)),
    ("python-multipart", ("multipart", "starlette.formparsers",)),
    ("aiofiles", ("aiofiles",)),
    ("python-jose (jose)", ("jose",)),
    ("ldap3", ("ldap3",)),
    ("scikit-learn (sklearn)", ("sklearn",)),
    ("extract-msg (extract_msg)", ("extract_msg",)),
    ("python-json-logger", ("pythonjsonlogger",)),
    ("slowapi", ("slowapi",)),
    ("tenacity", ("tenacity",)),
    ("websockets", ("websockets",)),
]

# Optional: CI tools + heavy table engines (Java/Ghostscript on some hosts)
OPTIONAL_IMPORT_CHECKS: List[Tuple[str, Tuple[str, ...]]] = [
    ("httpx", ("httpx",)),
    ("pytest", ("pytest",)),
    ("camelot-py (camelot)", ("camelot",)),
    ("tabula-py (tabula)", ("tabula",)),
]


@dataclass
class CheckResult:
    name: str
    ok: bool
    detail: str = ""
    hard: bool = True


@dataclass
class Report:
    results: List[CheckResult] = field(default_factory=list)
    t0: float = field(default_factory=time.time)

    def add(self, name: str, ok: bool, detail: str = "", hard: bool = True) -> None:
        self.results.append(CheckResult(name=name, ok=ok, detail=detail, hard=hard))
        st = "OK" if ok else "FAIL"
        line = f"  [{st}] {name}"
        if detail:
            line += f"  —  {detail}"
        print(line, flush=True)

    def exit_code(self, strict: bool) -> int:
        bad_hard = [r for r in self.results if not r.ok and r.hard]
        if bad_hard:
            return 1
        if strict and any(not r.ok for r in self.results if not r.hard):
            return 1
        return 0


def _import_first_of(pip_label: str, module_names: Tuple[str, ...]) -> str:
    last: Optional[Exception] = None
    for m in module_names:
        try:
            importlib.import_module(m)
            return m
        except ImportError as e:  # noqa: PERF203
            last = e
    assert last is not None
    raise last


def check_imports(
    report: Report,
    *,
    include_optional: bool,
    strict: bool,
) -> None:
    print("\n== 1) Required third-party packages (import smoke) ==", flush=True)
    for pip_name, mod_names in IMPORT_CHECKS:
        try:
            used = _import_first_of(pip_name, mod_names)
            report.add(f"pkg: {pip_name}", True, f"import {used!r}", hard=True)
        except Exception as e:  # noqa: BLE001
            report.add(f"pkg: {pip_name}", False, str(e), hard=True)
    if not include_optional:
        return
    print("\n== 1b) Optional packages (httpx, pytest, camelot, tabula) ==", flush=True)
    for pip_name, mod_names in OPTIONAL_IMPORT_CHECKS:
        try:
            used = _import_first_of(pip_name, mod_names)
            report.add(f"pkg (opt): {pip_name}", True, f"import {used!r}", hard=strict)
        except Exception as e:  # noqa: BLE001
            report.add(f"pkg (opt): {pip_name}", False, str(e), hard=strict)


def _redis_from_args(
    host: str,
    port: int,
    db: int,
    password: str,
    tls: bool,
) -> Any:
    if tls:
        pw = (password or "").strip()
        auth = f":{quote_plus(pw)}@" if pw else ""
        if not pw and not (os.environ.get("REDIS_USERNAME") or ""):
            pass
        url = f"rediss://{auth}{host}:{port}/{db}"
        rmod = _import_first_of("redis", ("redis",))
        return rmod.Redis.from_url(url, socket_connect_timeout=3, socket_timeout=3, decode_responses=True)
    rmod = _import_first_of("redis", ("redis",))
    return rmod.Redis(
        host=host,
        port=port,
        db=db,
        password=(password or None) or None,
        socket_connect_timeout=3,
        socket_timeout=3,
        decode_responses=True,
    )


def check_redis(
    report: Report,
    host: str,
    port: int,
    db: int,
    password: str,
    tls: bool,
) -> None:
    print("\n== 2) Redis (same family as ``apex_backend.redis_store``) ==", flush=True)
    try:
        r = _redis_from_args(host, port, db, password, tls)
        t0 = time.time()
        if not r.ping():
            report.add("redis PING", False, "PING is falsy", hard=True)
            return
        key = f"__apex_stack_check__:{os.getpid()}:{t0}"[:80]
        r.set(key, "1", ex=5)
        v = r.get(key)
        r.delete(key)
        ms = (time.time() - t0) * 1000.0
        if v != "1":
            report.add("redis R/W", False, f"get={v!r}", hard=True)
            return
        report.add("redis PING + set/get", True, f"{host}:{port} db={db} ({ms:.0f} ms round-trip)", hard=True)
    except Exception as e:  # noqa: BLE001
        report.add("redis", False, str(e), hard=True)


def _llm_probe(url: str, key: str, model: str, user_content: str) -> Tuple[bool, str]:
    import requests  # part of required imports

    if not key or str(key).strip().lower() in ("local", "none", "test"):
        return True, "skipped (no key)"
    headers = {"Content-Type": "application/json", "Authorization": f"Bearer {key}"}
    if "openrouter.ai" in url.lower():
        ref = (os.environ.get("OPENROUTER_HTTP_REFERER") or "").strip()
        if ref:
            headers["HTTP-Referer"] = ref
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": user_content}],
        "temperature": 0.0,
        "max_tokens": 32,
    }
    t0 = time.time()
    resp = requests.post(
        url,
        headers=headers,
        data=json.dumps(payload).encode("utf-8"),
        timeout=(10, 60),
    )
    ms = (time.time() - t0) * 1000.0
    if resp.status_code != 200:
        return False, f"HTTP {resp.status_code} in {ms:.0f} ms: {resp.text[:400]}"
    data = resp.json()
    ch = (data.get("choices") or [None])[0] or {}
    text = (ch.get("message") or {}).get("content") or ""
    if not str(text).strip():
        return False, f"empty reply in {ms:.0f} ms"
    return True, f"reply_len={len(str(text))} in {ms:.0f} ms"


def check_llm_pair(
    report: Report,
    *,
    text_url: str,
    text_key: str,
    text_model: str,
    vis_url: str,
    vis_key: str,
    vis_model: str,
) -> None:
    print(
        "\n== 3) OpenAI-compatible LLM APIs (separate from ``import llm_client`` — raw HTTP) ==\n"
        f"  Text:    {text_model!r} @ {text_url[:48]}…\n"
        f"  Vision:  {vis_model!r} @ {vis_url[:48]}…",
        flush=True,
    )
    if not text_key:
        report.add("LLM text", True, "skipped (pass --llm-key or use --use-process-env)", hard=False)
        report.add("LLM vision", True, "skipped (no key)", hard=False)
        return
    for label, url, key, model, content in (
        (
            "LLM (text / chat)",
            text_url,
            text_key,
            text_model,
            "You are a health check. Answer with exactly: OK",
        ),
        (
            "LLM (vision model id — text-only probe)",
            vis_url,
            vis_key or text_key,
            vis_model,
            "Reply with exactly: VISION_OK (no image required for this check).",
        ),
    ):
        try:
            ok, detail = _llm_probe(url, key, model, content)
            is_skip = "skipped" in (detail or "").lower()
            # Soft pass when we intentionally skip (no key); hard failure on real errors.
            report.add(label, ok, detail, hard=not (ok and is_skip))
        except Exception as e:  # noqa: BLE001
            report.add(label, False, f"{e!s} | {traceback.format_exc()[:500]}", hard=True)


def _load_py_path(unique_name: str, path: Path) -> object:
    """Load a .py file as a top-level module without running ``apex_ppt/__init__.py`` (which
    would import ``pipeline`` and ``llm_client`` and load ``env_bootstrap``).
    """
    spec = importlib.util.spec_from_file_location(unique_name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot build spec for {path}")
    mod = importlib.util.module_from_spec(spec)
    # Required so dataclasses (and other introspection) can resolve ``__module__``.
    sys.modules[unique_name] = mod
    spec.loader.exec_module(mod)
    return mod


def check_apex_in_repo(report: Report) -> None:
    print("\n== 4) APEX in-repo Python packages (bypasses ``apex_ppt`` package __init__ — no ``llm_client``) ==",
        flush=True,
    )
    if str(_SCRIPT_DIR) not in sys.path:
        sys.path.insert(0, str(_SCRIPT_DIR))
    pp = _SCRIPT_DIR / "apex_ppt"
    m_schemas = _load_py_path("apex_ppt_schemas_solo", pp / "schemas.py")
    m_themes = _load_py_path("apex_ppt_themes_solo", pp / "themes.py")
    m_state = _load_py_path("apex_ppt_state_solo", pp / "state.py")
    m_models = importlib.import_module("apex_backend.models")

    checks: List[Tuple[str, Callable[[], str]]] = [
        (
            "apex_ppt.schemas (LAYOUTS count)",
            lambda: str(len(m_schemas.LAYOUTS)),
        ),
        (
            "apex_ppt.themes (mckinsey_blue)",
            lambda: m_themes.get_theme("mckinsey_blue").name,
        ),
        (
            "apex_ppt.state (DeckState.version)",
            lambda: str(m_state.DeckState().version),
        ),
        (
            "apex_backend.models (ChatInstruction)",
            lambda: "ok" if hasattr(m_models, "ChatInstruction") else "missing",
        ),
    ]
    for name, fn in checks:
        try:
            detail = fn()
            report.add(name, True, detail, hard=True)
        except Exception as e:  # noqa: BLE001
            report.add(name, False, str(e), hard=True)

    try:
        from pptx import Presentation
        p = Presentation()
        idx = 6 if len(p.slide_layouts) > 6 else 0
        p.slides.add_slide(p.slide_layouts[idx])
        b = io.BytesIO()
        p.save(b)
        n = len(b.getvalue())
        report.add("python-pptx save(bytes)", n > 500, f"{n} B", hard=True)
    except Exception as e:  # noqa: BLE001
        report.add("python-pptx save", False, str(e), hard=True)

    try:
        from pypdf import PdfReader, PdfWriter
        from io import BytesIO

        w = PdfWriter()
        w.add_blank_page(width=200, height=200)
        buf = BytesIO()
        w.write(buf)
        r = PdfReader(BytesIO(buf.getvalue()))
        report.add("pypdf blank page count", len(r.pages) == 1, f"{len(r.pages)}", hard=True)
    except Exception as e:  # noqa: BLE001
        report.add("pypdf round-trip", False, str(e), hard=True)


def merge_process_env_defaults(args: argparse.Namespace) -> None:
    if not args.use_process_env:
        if args.vision_key is None and args.llm_key:
            args.vision_key = args.llm_key
        if args.vision_key is None:
            args.vision_key = ""
        return
    args.redis_host = os.environ.get("REDIS_HOST", args.redis_host)
    p = os.environ.get("REDIS_PORT")
    if p:
        args.redis_port = int(p)
    p = os.environ.get("REDIS_DB")
    if p:
        args.redis_db = int(p)
    rpw = (os.environ.get("REDIS_PASSWORD") or "").strip()
    if rpw:
        args.redis_password = rpw
    t = (os.environ.get("REDIS_TLS") or "").lower()
    if t in ("1", "true", "yes"):
        args.redis_tls = True
    if not (args.llm_key or "").strip():
        for k in ("LLM_API_KEY", "GROQ_API_KEY"):
            v2 = (os.environ.get(k) or "").strip()
            if v2:
                args.llm_key = v2
                break
    v3 = (os.environ.get("LLM_API_URL") or "").strip()
    if v3 and args.llm_url == _DEFAULT_LLM_URL:
        args.llm_url = v3
    m = (os.environ.get("LLM_MODEL") or "").strip()
    if m and args.llm_model == _DEFAULT_LLM_MODEL:
        args.llm_model = m
    v4 = (os.environ.get("VLM_API_URL") or os.environ.get("IMAGE_LLM_API_URL") or "").strip()
    if v4 and args.vision_url == _DEFAULT_VISION_URL:
        args.vision_url = v4
    m2 = (os.environ.get("VLM_MODEL") or os.environ.get("IMAGE_LLM_MODEL") or "").strip()
    if m2 and args.vision_model == _DEFAULT_VISION_MODEL:
        args.vision_model = m2
    v5 = (os.environ.get("VLM_API_KEY") or os.environ.get("IMAGE_LLM_API_KEY") or "").strip()
    _vk = (args.vision_key if args.vision_key is not None else "").strip()
    if v5 and not _vk:
        args.vision_key = v5
    inherit_v = (os.environ.get("VLM_INHERIT_LLM_API_KEY") or "1").strip().lower() not in (
        "0",
        "false",
        "no",
        "off",
    )
    if args.vision_key is None and inherit_v and (args.llm_key or ""):
        args.vision_key = args.llm_key
    if args.vision_key is None:
        args.vision_key = ""


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="APEX stack check (packages, Redis, LLM, in-repo smokes).")
    p.add_argument("--redis-host", default=_DEFAULT_REDIS_HOST)
    p.add_argument("--redis-port", type=int, default=_DEFAULT_REDIS_PORT)
    p.add_argument("--redis-db", type=int, default=_DEFAULT_REDIS_DB)
    p.add_argument("--redis-password", default="")
    p.add_argument("--redis-tls", action="store_true")
    p.add_argument("--llm-key", default="")
    p.add_argument("--llm-url", default=_DEFAULT_LLM_URL)
    p.add_argument("--llm-model", default=_DEFAULT_LLM_MODEL)
    p.add_argument("--vision-url", default=_DEFAULT_VISION_URL)
    p.add_argument("--vision-model", default=_DEFAULT_VISION_MODEL)
    p.add_argument("--vision-key", default=None, help="defaults to --llm-key")
    p.add_argument("--use-process-env", action="store_true")
    p.add_argument("--no-llm", action="store_true")
    p.add_argument("--no-redis", action="store_true")
    p.add_argument("--no-apex-imports", action="store_true", help="skip apex_ppt / apex_backend in-repo smokes")
    p.add_argument("--strict", action="store_true", help="optional import failures are errors")
    p.add_argument("--optional-imports", action="store_true", help="also try httpx, pytest, camelot, tabula")
    return p.parse_args()


def main() -> int:
    args = parse_args()
    merge_process_env_defaults(args)
    print(
        f"\nApex stack check\n"
        f"  script_dir: {_SCRIPT_DIR}\n"
        f"  redis:   {args.redis_host}:{args.redis_port}  db={args.redis_db}  tls={args.redis_tls}\n"
        f"  .env:    not loaded  |  use_process_env: {args.use_process_env}\n",
        flush=True,
    )

    rep = Report()
    check_imports(
        rep,
        include_optional=args.optional_imports,
        strict=args.strict,
    )
    if args.no_redis:
        print("\n== 2) Redis (skipped) ==", flush=True)
        rep.add("redis", True, "skipped --no-redis", hard=False)
    else:
        check_redis(
            rep,
            args.redis_host,
            args.redis_port,
            args.redis_db,
            args.redis_password,
            args.redis_tls,
        )
    if not args.no_llm:
        check_llm_pair(
            rep,
            text_url=args.llm_url,
            text_key=args.llm_key,
            text_model=args.llm_model,
            vis_url=args.vision_url,
            vis_key=(args.vision_key if args.vision_key is not None else args.llm_key) or "",
            vis_model=args.vision_model,
        )
    else:
        print("\n== 3) LLM (skipped) ==", flush=True)
        rep.add("LLM (all)", True, "skipped --no-llm", hard=False)
    if args.no_apex_imports:
        print("\n== 4) APEX in-repo (skipped) ==", flush=True)
        rep.add("apex in-repo", True, "--no-apex-imports", hard=False)
    else:
        check_apex_in_repo(rep)

    tot = time.time() - rep.t0
    n_ok = sum(1 for r in rep.results if r.ok)
    n_all = len(rep.results)
    print(
        f"\n== Summary: {n_ok}/{n_all} checks passed  |  elapsed {tot:.1f}s  |  exit {rep.exit_code(args.strict)}",
        flush=True,
    )
    return rep.exit_code(args.strict)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print("\nInterrupted.", file=sys.stderr, flush=True)
        raise SystemExit(130) from None
