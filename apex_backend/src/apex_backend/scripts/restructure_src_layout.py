#!/usr/bin/env python3
"""Point imports at canonical modules and drop package-root duplicate shims."""

from __future__ import annotations

import re
from pathlib import Path

from apex_backend.libs.paths import package_root

PKG = package_root()

REPLACEMENTS = [
    (r"\bfrom apex_backend\.structured_logging import", "from apex_backend.core.logging.structured_logging import"),
    (r"\bfrom apex_backend\.api_logger import", "from apex_backend.core.logging.api_logger import"),
    (r"\bfrom apex_backend\.middleware_logging import", "from apex_backend.core.middleware.request_id import"),
    (r"\bfrom apex_backend\.middleware_cache_control import", "from apex_backend.core.middleware.cache_control import"),
    (r"\bfrom apex_backend\.middleware_api_logging import", "from apex_backend.core.middleware.api_logging import"),
    (r"\bfrom apex_backend\.session_manager import", "from apex_backend.infrastructure.session_manager import"),
    (r"\bfrom apex_backend\.artifact_store import", "from apex_backend.libs.storage.artifact_store import"),
    (r"\bfrom apex_backend\.sse import", "from apex_backend.chat.sse import"),
    (r"\bfrom apex_backend\.intent_prompts import", "from apex_backend.libs.agent.intent_prompts import"),
    (r"\bfrom apex_backend\.database_audit import", "from apex_backend.core.audit.database_audit import"),
    (r"\bfrom apex_backend\.audit_log import", "from apex_backend.core.audit.audit_log import"),
    (r"\bfrom apex_backend\.file_generation_utils import", "from apex_backend.libs.storage.file_generation_utils import"),
    (r"\bfrom apex_backend\.routes_health import", "from apex_backend.api.v1.endpoints.health import"),
    (r"\bfrom apex_backend\.routes_upload import", "from apex_backend.api.v1.endpoints.upload import"),
    (r"\bfrom apex_backend\.routes_conversations import", "from apex_backend.api.v1.endpoints.conversations import"),
    (r"\bfrom apex_backend\.routes_tts import", "from apex_backend.api.v1.endpoints.tts import"),
    (r"\bfrom apex_backend\.routes_chat import", "from apex_backend.chat.endpoints import"),
    (r"\bfrom apex_backend\.routes_audit import", "from apex_backend.api.v1.endpoints.audit import"),
    (r"\bfrom apex_backend\.routes_feedback import", "from apex_backend.api.v1.endpoints.feedback import"),
    (r"\bfrom apex_backend\.routes_email import", "from apex_backend.api.v1.endpoints.email import"),
    (r"\bfrom apex_backend\.routes_feature_audit import", "from apex_backend.api.v1.endpoints.feature_audit import"),
    (r"\bfrom apex_backend\.routes_ticker import", "from apex_backend.api.v1.endpoints.ticker import"),
    (r"\bfrom apex_backend\.routes_test import", "from apex_backend.api.v1.endpoints.test import"),
    (r"\bfrom apex_backend\.routes_diff import", "from apex_backend.api.v1.endpoints.diff import"),
    (r"\bfrom apex_backend\.routes_ppt_templates import", "from apex_backend.api.v1.endpoints.ppt_templates import"),
    (r"\bfrom apex_backend\.routes_mcp import", "from apex_backend.api.v1.endpoints.mcp import"),
    (r"\bfrom apex_backend\.api_endpoints import", "from apex_backend.api.v1.endpoints.generation import"),
    (r"\bfrom apex_backend\.splitter_email import", "from apex_backend.services.email.splitter_email import"),
    (r"\bfrom apex_backend\.email_env_loader import", "from apex_backend.services.email.email_env_loader import"),
    (r"\bfrom apex_backend\.email_utils import", "from apex_backend.services.email.email_utils import"),
    (r"\bfrom apex_backend\.pdf_generation_service import", "from apex_backend.libs.pdf.generation import"),
]

KEEP_AT_ROOT = frozenset({"main.py", "__init__.py", "models.py"})

SHIM_PREFIXES = (
    "routes_",
    "middleware_",
    "structured_logging",
    "api_logger",
    "redis_store",
    "session_manager",
    "artifact_store",
    "sse",
    "intent_prompts",
    "database_audit",
    "audit_log",
    "direct_db_writer",
    "file_generation_utils",
    "email_",
    "splitter_email",
    "mom_orchestrator",
    "research_orchestrator",
    "ppt_orchestrator",
    "pdf_",
    "ppt_design",
    "file_parsers",
    "code_parsers",
    "env_bootstrap",
    "guardrail_blocks",
    "code_generation_policy",
    "marketplace_oracle",
    "apex_stack_check",
    "apex_deploy_check",
    "migrate_audit_logs",
    "rate_limit_proxy",
    "run_sql_script",
)


def is_removable_shim(path: Path) -> bool:
    if path.name in KEEP_AT_ROOT:
        return False
    text = path.read_text(encoding="utf-8", errors="ignore")
    if "Compatibility shim" not in text and "compatibility shim" not in text.lower():
        return False
    return any(path.name.startswith(p) or p in path.name for p in SHIM_PREFIXES)


def main() -> None:
    for py in PKG.rglob("*.py"):
        if "/compat/" in py.as_posix():
            continue
        text = py.read_text(encoding="utf-8")
        orig = text
        for pattern, repl in REPLACEMENTS:
            text = re.sub(pattern, repl, text)
        if text != orig:
            py.write_text(text, encoding="utf-8")

    removed = []
    for py in PKG.glob("*.py"):
        if is_removable_shim(py):
            py.unlink()
            removed.append(py.name)

    print(f"restructure_src_layout: removed {len(removed)} package-root shims")


if __name__ == "__main__":
    main()