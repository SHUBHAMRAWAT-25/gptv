"""
Thin helpers around llm_client.chat that (a) always parse JSON output,
(b) strip stray Markdown code fences, (c) retry once on bad JSON with a
corrective prompt.

Every LLM-driven stage (intent, profile, planner, content, qa, slide-op)
funnels through `call_json(...)` so we get consistent behavior.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any, Dict, List, Optional

# Imported lazily inside functions where needed; keep top-level import
# for the cheap path so stack traces are useful.
from apex_backend.libs.llm import chat  # type: ignore
from apex_backend.core.guardrail_blocks import GuardrailBlockedError, is_blocked  # type: ignore

logger = logging.getLogger(__name__)


_FENCE_RE = re.compile(r"^```(?:json|JSON)?\s*|\s*```$", re.MULTILINE)


def _strip_fences(s: str) -> str:
    """Strip think blocks, markdown fences, and leading chatter defensively."""
    s = (s or "").strip()
    if not s:
        return s
    # 1. Strip internal think blocks emitted by reasoning models
    s = re.sub(r"<think>.*?</think>", "", s, flags=re.DOTALL | re.IGNORECASE).strip()
    # 2. Extract content inside markdown fences anywhere in the string
    m = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", s, re.IGNORECASE)
    if m:
        s = m.group(1).strip()
    elif s.startswith("```"):
        s = _FENCE_RE.sub("", s).strip()
    # 3. Strip leading labels like JSON: or Output:
    s = re.sub(r"^(?:json|output|result):\s*", "", s, flags=re.IGNORECASE).strip()
    return s


def _extract_balanced_json(s: str) -> Optional[str]:
    """Pick out the first balanced {...} or [...] block in s.

    LLMs sometimes prepend chatter before the JSON; this salvages the
    payload rather than failing the pipeline.
    """
    if not s:
        return None
    s = s.strip()
    # Find the first opening brace/bracket.
    first_obj = s.find("{")
    first_arr = s.find("[")
    candidates = [x for x in (first_obj, first_arr) if x >= 0]
    if not candidates:
        return None
    start = min(candidates)
    opener = s[start]
    closer = "}" if opener == "{" else "]"

    depth = 0
    in_str = False
    esc = False
    for i in range(start, len(s)):
        ch = s[i]
        if esc:
            esc = False
            continue
        if ch == "\\" and in_str:
            esc = True
            continue
        if ch == '"':
            in_str = not in_str
            continue
        if in_str:
            continue
        if ch == opener:
            depth += 1
        elif ch == closer:
            depth -= 1
            if depth == 0:
                return s[start:i + 1]
    return None


def call_json(
    system_prompt: str,
    user_prompt: str,
    *,
    temperature: float = 0.25,
    max_tokens: int = 4096,
    retry_on_bad_json: bool = True,
    fallback: Optional[Any] = None,
    call_site: Optional[str] = None,
) -> Any:
    """Run an LLM call and parse JSON output. Returns the parsed object
    or `fallback` on unrecoverable failure.

    The default fallback is None; callers that need a particular shape
    (e.g. a dict with specific keys) should pass an explicit fallback.
    """
    messages: List[Dict[str, str]] = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]
    raw = chat(messages, temperature=temperature, max_tokens=max_tokens, call_site=call_site)
    if is_blocked(raw):
        # A verdict, not bad JSON: do not retry, do not fall back — the whole
        # deck run stops here (routes_chat turns this into the governance message).
        raise GuardrailBlockedError(raw)
    if not isinstance(raw, str):
        return fallback
    if raw.startswith("[ERROR]"):
        # A failed model request is not "bad JSON": do not spend retries on it.
        logger.error("[apex_ppt] model request failed at %s: %s", call_site, raw[:300])
        return fallback

    parsed = _try_parse(raw)
    if parsed is not None:
        return parsed

    if retry_on_bad_json:
        corrective = {
            "role": "user",
            "content": (
                "Your previous reply was not valid JSON. Return ONLY a "
                "single JSON object (no prose, no markdown fences) that "
                "matches the schema I described."
            ),
        }
        # Second attempt with slightly tightened temperature.
        raw2 = chat(
            messages + [{"role": "assistant", "content": raw}, corrective],
            temperature=max(0.0, temperature - 0.15),
            max_tokens=max_tokens,
            call_site=call_site,
        )
        if is_blocked(raw2):
            raise GuardrailBlockedError(raw2)
        parsed2 = _try_parse(raw2)
        if parsed2 is not None:
            return parsed2

    logger.warning("[apex_ppt] call_json failed to parse output; using fallback. raw=%s", (raw or "")[:300])
    return fallback


def _try_parse(raw: str) -> Optional[Any]:
    if not raw:
        return None
    s = _strip_fences(raw)
    if not s:
        return None

    # Fast path: direct parse (strict=False permits unescaped control chars)
    try:
        return json.loads(s, strict=False)
    except json.JSONDecodeError:
        pass

    # Strip trailing commas before closing braces/brackets
    s_commas = re.sub(r",\s*([\]}])", r"\1", s)
    try:
        return json.loads(s_commas, strict=False)
    except json.JSONDecodeError:
        pass

    # Salvage: extract balanced JSON block
    candidate = _extract_balanced_json(s)
    if candidate:
        try:
            return json.loads(candidate, strict=False)
        except json.JSONDecodeError:
            c_commas = re.sub(r",\s*([\]}])", r"\1", candidate)
            try:
                return json.loads(c_commas, strict=False)
            except json.JSONDecodeError:
                pass
    return None
