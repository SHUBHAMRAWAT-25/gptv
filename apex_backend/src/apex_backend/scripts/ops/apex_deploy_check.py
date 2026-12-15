#!/usr/bin/env python3
"""
Deployment readiness checker for APEX coding_assistant.

Purpose:
  - Load configuration from llm.env (or a user-provided env file)
  - Discover third-party imports by scanning repo Python files and verify them
  - Verify critical in-repo backend modules import correctly
  - Run Redis connectivity and redis_store feature checks
  - Probe text and vision LLM endpoints (OpenAI-compatible HTTP)

Usage:
  python apex_deploy_check.py
  python apex_deploy_check.py --env-file llm.env
  python apex_deploy_check.py --skip-llm
  python apex_deploy_check.py --skip-redis
  python apex_deploy_check.py --strict
"""

from __future__ import annotations

import argparse
import ast
import importlib
import json
import os
import sys
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple
from urllib.parse import quote_plus


SCRIPT_DIR = Path(__file__).resolve().parent


@dataclass
class CheckResult:
    name: str
    ok: bool
    detail: str = ""
    hard: bool = True


@dataclass
class Report:
    rows: List[CheckResult] = field(default_factory=list)
    t0: float = field(default_factory=time.time)

    def add(self, name: str, ok: bool, detail: str = "", hard: bool = True) -> None:
        self.rows.append(CheckResult(name=name, ok=ok, detail=detail, hard=hard))
        tag = "OK" if ok else "FAIL"
        suffix = f" — {detail}" if detail else ""
        print(f"  [{tag}] {name}{suffix}", flush=True)

    def exit_code(self, strict: bool) -> int:
        if any((not r.ok) and r.hard for r in self.rows):
            return 1
        if strict and any(not r.ok for r in self.rows):
            return 1
        return 0


EXCLUDED_SCAN_DIRS = {
    ".git",
    ".venv",
    "node_modules",
    "__pycache__",
    "tests",
    "test",
    "scratch",
    "terminals",
    "agent-transcripts",
    "assets",
}

# Common top-level modules that are local or expected to be stdlib.
LOCAL_OR_INTERNAL_PREFIXES = {
    "apex_backend",
    "apex_ppt",
    "universal_agent",
    "universal_tools",
    "llm_client",
    "env_bootstrap",
    "ppt_orchestrator",
    "mom_orchestrator",
    "research_orchestrator",
    "file_parsers",
    "pdf_tools",
    "upload_chat_indexer",
}


def _repo_python_files(root: Path) -> List[Path]:
    out: List[Path] = []
    for p in root.rglob("*.py"):
        parts = {x.lower() for x in p.parts}
        if parts & EXCLUDED_SCAN_DIRS:
            continue
        out.append(p)
    return out


def _collect_local_toplevel_names(root: Path) -> Set[str]:
    names: Set[str] = set()
    for p in _repo_python_files(root):
        rel = p.relative_to(root)
        parts = rel.parts
        if parts:
            names.add(parts[0].replace(".py", ""))
        if p.stem != "__init__":
            names.add(p.stem)
    return names


def _discover_import_targets(root: Path) -> List[str]:
    """Discover third-party import module names by scanning repo Python AST."""
    discovered: Set[str] = set()
    stdlib = set(getattr(sys, "stdlib_module_names", set()))
    local_names = _collect_local_toplevel_names(root) | LOCAL_OR_INTERNAL_PREFIXES

    for py in _repo_python_files(root):
        try:
            src = py.read_text(encoding="utf-8", errors="ignore")
            tree = ast.parse(src, filename=str(py))
        except Exception:
            continue

        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = (alias.name or "").split(".", 1)[0].strip()
                    if not top:
                        continue
                    discovered.add(top)
            elif isinstance(node, ast.ImportFrom):
                if node.level and node.level > 0:
                    continue
                mod = (node.module or "").split(".", 1)[0].strip()
                if mod:
                    discovered.add(mod)

    filtered: Set[str] = set()
    for name in discovered:
        if not name:
            continue
        if name in stdlib:
            continue
        if name in local_names:
            continue
        filtered.add(name)
    return sorted(filtered)


def load_env_file(path: Path) -> List[str]:
    loaded: List[str] = []
    if not path.exists():
        return loaded
    for raw in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        key = key.strip()
        if not key:
            continue
        val = val.strip().strip('"').strip("'")
        os.environ[key] = val
        loaded.append(key)
    return loaded


def check_imports(report: Report) -> None:
    print("\n== Imports discovered by scanning repository Python files ==", flush=True)
    targets = _discover_import_targets(SCRIPT_DIR)
    report.add("import discovery", True, f"found={len(targets)} third-party module(s)", hard=True)
    for mod in targets:
        try:
            importlib.import_module(mod)
            report.add(f"import: {mod}", True, "ok", hard=True)
        except Exception as exc:  # noqa: BLE001
            report.add(f"import: {mod}", False, str(exc), hard=True)


def check_backend_modules(report: Report) -> None:
    print("\n== Backend feature module imports ==", flush=True)
    if str(SCRIPT_DIR) not in sys.path:
        sys.path.insert(0, str(SCRIPT_DIR))
    modules = [
        "apex_backend.main",
        "apex_backend.routes_chat",
        "apex_backend.routes_upload",
        "apex_backend.routes_conversations",
        "apex_backend.routes_health",
        "apex_backend.redis_store",
        "apex_backend.addons.auth.jwt_auth",
        "apex_backend.addons.auth.auth_middleware",
        "universal_agent",
        "universal_tools",
        "llm_client",
    ]
    for name in modules:
        try:
            importlib.import_module(name)
            report.add(f"module: {name}", True, "imported", hard=True)
        except Exception as exc:  # noqa: BLE001
            report.add(f"module: {name}", False, str(exc), hard=True)


def _redis_client_from_env():
    import redis

    host = os.environ.get("REDIS_HOST", "127.0.0.1")
    port = int(os.environ.get("REDIS_PORT", "6379"))
    db = int(os.environ.get("REDIS_DB", "0"))
    pwd = (os.environ.get("REDIS_PASSWORD") or "").strip()
    user = (os.environ.get("REDIS_USERNAME") or "").strip()
    tls = (os.environ.get("REDIS_TLS") or "").strip().lower() in ("1", "true", "yes")

    if tls:
        if user and pwd:
            auth = f"{quote_plus(user)}:{quote_plus(pwd)}@"
        elif pwd:
            auth = f":{quote_plus(pwd)}@"
        else:
            auth = ""
        url = f"rediss://{auth}{host}:{port}/{db}"
        client = redis.Redis.from_url(url, decode_responses=True, socket_timeout=5, socket_connect_timeout=5)
    else:
        client = redis.Redis(
            host=host,
            port=port,
            db=db,
            password=(pwd or None),
            decode_responses=True,
            socket_timeout=5,
            socket_connect_timeout=5,
        )
    return client, host, port, db, tls


def check_redis_basic(report: Report) -> None:
    print("\n== Redis connectivity + R/W ==", flush=True)
    try:
        r, host, port, db, tls = _redis_client_from_env()
        t0 = time.time()
        pong = r.ping()
        key = f"apex:deploy_check:{uuid.uuid4().hex[:10]}"
        r.set(key, "ok", ex=30)
        got = r.get(key)
        r.delete(key)
        ms = int((time.time() - t0) * 1000)
        if pong and got == "ok":
            report.add("redis ping/set/get/del", True, f"{host}:{port} db={db} tls={tls} {ms}ms", hard=True)
        else:
            report.add("redis ping/set/get/del", False, f"pong={pong!r} value={got!r}", hard=True)
    except Exception as exc:  # noqa: BLE001
        report.add("redis ping/set/get/del", False, str(exc), hard=True)


def check_redis_store_features(report: Report) -> None:
    print("\n== redis_store feature checks ==", flush=True)
    try:
        rs = importlib.import_module("apex_backend.redis_store")
    except Exception as exc:  # noqa: BLE001
        report.add("redis_store import", False, str(exc), hard=True)
        return

    login = "deploy_check_user"
    session = f"sess_{uuid.uuid4().hex[:8]}"
    msg = f"msg_{uuid.uuid4().hex[:8]}"
    req = f"req_{uuid.uuid4().hex[:8]}"

    try:
        rid1, start1 = rs.register_or_get_inflight_turn(login, session, msg, req)
        rid2, start2 = rs.register_or_get_inflight_turn(login, session, msg, req + "_new")
        ok = bool(start1) and (not start2) and (rid1 == rid2)
        report.add("redis_store inflight dedupe", ok, f"rid1={rid1} rid2={rid2}", hard=True)
    except Exception as exc:  # noqa: BLE001
        report.add("redis_store inflight dedupe", False, str(exc), hard=True)

    try:
        rs.init_chat_stream_acl(req, login, session)
        acl = rs.get_chat_stream_acl_entry(req) or {}
        ok = acl.get("login_id") == login
        report.add("redis_store stream ACL", ok, f"session_id_present={bool(acl.get('session_id'))}", hard=True)
    except Exception as exc:  # noqa: BLE001
        report.add("redis_store stream ACL", False, str(exc), hard=True)

    try:
        rs.append_chat_stream(req, {"type": "token", "data": {"content": "hello"}})
        rs.set_chat_stream_done(req, has_error=False)
        events, status, done, next_idx = rs.get_chat_stream(req, 0)
        ok = bool(events) and status in ("done", "processing", "error") and isinstance(done, bool)
        report.add("redis_store stream append/read", ok, f"events={len(events)} status={status} next={next_idx}", hard=True)
    except Exception as exc:  # noqa: BLE001
        report.add("redis_store stream append/read", False, str(exc), hard=True)

    try:
        hist = [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "hello"}]
        rs.save_session_history(login, session, hist)
        loaded = rs.load_session_history(login, session)
        rs.clear_session_history(login, session)
        ok = isinstance(loaded, list) and len(loaded) >= 1
        report.add("redis_store session history save/load/clear", ok, f"loaded={len(loaded)}", hard=True)
    except Exception as exc:  # noqa: BLE001
        report.add("redis_store session history save/load/clear", False, str(exc), hard=True)

    try:
        result = {
            "answer": "ok",
            "confidence": 0.9,
            "tool_calls": [],
            "unverified": [],
            "followup_questions": ["a", "b"],
            "thinking_steps": [],
            "reflections": [],
            "excel_bytes": None,
            "excel_filename": "",
            "pdf_bytes": None,
            "ppt_bytes": None,
            "ppt_filename": "",
        }
        rs.save_chat_result(session, msg, result)
        loaded = rs.load_chat_result(session, msg)
        ok = isinstance(loaded, dict) and loaded.get("answer") == "ok"
        report.add("redis_store chat_result save/load", ok, "round-trip", hard=True)
    except Exception as exc:  # noqa: BLE001
        report.add("redis_store chat_result save/load", False, str(exc), hard=True)


def _llm_probe(
    url: str,
    key: str,
    model: str,
    prompt: str,
    max_tokens: int = 64,
    *,
    allow_missing_authorization: bool = False,
) -> Tuple[bool, str]:
    import requests

    key = (key or "").strip()
    headers: Dict[str, str] = {"Content-Type": "application/json"}
    if key:
        if key.lower() in ("local", "none", "test"):
            return True, "skipped (no real key)"
        headers["Authorization"] = f"Bearer {key}"
    elif not allow_missing_authorization:
        return True, "skipped (no key)"
    payload = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "temperature": 0.0,
        "max_tokens": max_tokens,
        "stream": False,
    }
    t0 = time.time()
    r = requests.post(url, headers=headers, json=payload, timeout=(10, 90))
    ms = int((time.time() - t0) * 1000)
    if r.status_code != 200:
        return False, f"HTTP {r.status_code} ({ms}ms): {(r.text or '')[:240]}"
    data = r.json()
    text = (((data.get("choices") or [{}])[0].get("message") or {}).get("content") or "").strip()
    if not text:
        return False, f"empty response ({ms}ms)"
    return True, f"reply_len={len(text)} ({ms}ms)"


def check_llm(report: Report) -> None:
    print("\n== LLM endpoint probes (from llm.env values) ==", flush=True)
    api_url = (os.environ.get("LLM_API_URL") or "").strip()
    model = (os.environ.get("LLM_MODEL") or "").strip()
    key = (os.environ.get("LLM_API_KEY") or os.environ.get("GROQ_API_KEY") or "").strip()
    v_url = (
        (os.environ.get("VLM_API_URL") or os.environ.get("IMAGE_LLM_API_URL") or "").strip() or api_url
    )
    v_model = (os.environ.get("VLM_MODEL") or os.environ.get("IMAGE_LLM_MODEL") or "").strip()
    v_explicit = (os.environ.get("VLM_API_KEY") or os.environ.get("IMAGE_LLM_API_KEY") or "").strip()
    inherit_v = (os.environ.get("VLM_INHERIT_LLM_API_KEY") or "1").strip().lower() not in (
        "0",
        "false",
        "no",
        "off",
    )
    if v_explicit:
        v_key = v_explicit
    elif inherit_v:
        v_key = key
    else:
        v_key = ""

    if not api_url or not model:
        report.add("LLM text config", False, "LLM_API_URL / LLM_MODEL missing", hard=True)
    else:
        report.add("LLM text config", True, f"url_set={bool(api_url)} model_set={bool(model)}", hard=True)
    if not v_url or not v_model:
        report.add(
            "LLM vision config",
            False,
            "VLM_API_URL or IMAGE_LLM_API_URL / VLM_MODEL or IMAGE_LLM_MODEL missing",
            hard=True,
        )
    else:
        report.add("LLM vision config", True, f"url_set={bool(v_url)} model_set={bool(v_model)}", hard=True)

    if api_url and model:
        ok, detail = _llm_probe(api_url, key, model, "Health check: reply with OK.")
        report.add("LLM text completion", ok, detail, hard=not detail.startswith("skipped"))
    if v_url and v_model:
        ok, detail = _llm_probe(
            v_url,
            v_key,
            v_model,
            "Vision model health check: reply with VISION_OK.",
            allow_missing_authorization=(not v_explicit and not inherit_v),
        )
        report.add("LLM vision completion", ok, detail, hard=not detail.startswith("skipped"))


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="APEX deployment checker using llm.env configuration.")
    p.add_argument("--env-file", default="llm.env", help="env file path (default: llm.env in coding_assistant)")
    p.add_argument("--skip-llm", action="store_true", help="skip external LLM endpoint probes")
    p.add_argument("--skip-redis", action="store_true", help="skip Redis and redis_store checks")
    p.add_argument("--strict", action="store_true", help="non-hard failures also return non-zero")
    return p.parse_args()


def main() -> int:
    args = parse_args()
    env_path = Path(args.env_file)
    if not env_path.is_absolute():
        env_path = SCRIPT_DIR / env_path

    print(f"APEX deployment check\n  script_dir={SCRIPT_DIR}\n  env_file={env_path}", flush=True)
    report = Report()

    loaded_keys = load_env_file(env_path)
    if loaded_keys:
        report.add("env file load", True, f"loaded_keys={len(loaded_keys)}", hard=True)
    else:
        report.add("env file load", False, "env file not found or empty", hard=True)

    check_imports(report)
    check_backend_modules(report)

    if args.skip_redis:
        report.add("redis checks", True, "skipped (--skip-redis)", hard=False)
    else:
        check_redis_basic(report)
        check_redis_store_features(report)

    if args.skip_llm:
        report.add("llm checks", True, "skipped (--skip-llm)", hard=False)
    else:
        check_llm(report)

    elapsed = time.time() - report.t0
    ok_count = sum(1 for r in report.rows if r.ok)
    total = len(report.rows)
    code = report.exit_code(args.strict)
    print(f"\n== Summary: {ok_count}/{total} passed | elapsed={elapsed:.1f}s | exit={code}", flush=True)
    return code


if __name__ == "__main__":
    raise SystemExit(main())

