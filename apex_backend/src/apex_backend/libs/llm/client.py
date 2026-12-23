"""
LLM Client -- OpenAI-compatible API (Groq, Ollama, LM Studio, etc.).
Supports streaming and non-streaming calls with retry + timeout.

Configure via environment variables (or coding_assistant/llm.env):

Text LLM (chat / tools):
  LLM_API_URL, LLM_MODEL, LLM_API_KEY — primary text endpoint + model + token.
  GROQ_API_KEY — optional alias for LLM_API_KEY (Groq).

Vision / VLM (image attachments, summarize_images):
  VLM_API_URL, VLM_MODEL — separate URL and model from the text LLM.
  VLM_API_KEY — optional; omit or leave empty if the VLM needs no token.
  IMAGE_LLM_* — legacy names for the same settings (VLM_* wins if both set).
  VLM_INHERIT_LLM_API_KEY — default 1: if no VLM/IMAGE key is set, reuse text
    LLM_API_KEY for vision calls. Set to 0 to never send the text key to the
    VLM URL (requests go without Authorization, e.g. local Ollama).

  LLM_MAX_TOKENS — context budget (text path).
"""

import os
import requests
import json
import time
import sys
import base64
import threading
import contextvars
from contextlib import contextmanager
from urllib.parse import urlparse
from typing import List, Dict, Optional, Callable, cast, Any, Tuple

from apex_backend.core.guardrail_blocks import blocked_answer, is_blocked, GuardrailBlockedError  # noqa: F401


def _load_llm_env() -> None:
    """Load env values using bootstrap rules (``llm.env`` by default)."""
    _dir = os.path.dirname(os.path.abspath(__file__))
    try:
        from apex_backend.config.env_bootstrap import load_monorepo_env

        load_monorepo_env(_dir)
    except Exception:
        pass


_load_llm_env()


# ── Provider presets ──────────────────────────────────────────────────────────
# Set LLM_PROVIDER in llm.env to select a preset; individual vars override.
#
#   LLM_PROVIDER=ollama    → localhost Ollama (OLLAMA_HOST / OLLAMA_MODEL)
#   LLM_PROVIDER=groq      → Groq cloud (LLM_API_KEY / GROQ_API_KEY required)
#   LLM_PROVIDER=openrouter→ OpenRouter (LLM_API_KEY required)
#   LLM_PROVIDER=custom    → use LLM_API_URL / LLM_MODEL / LLM_API_KEY as-is
#   (unset)                → legacy behaviour, reads raw env vars

_PROVIDER_PRESETS: Dict[str, Dict[str, str]] = {
    "ollama": {
        "url": "http://localhost:11434/v1/chat/completions",
        "model": "gemma4:e4b",
        "key": "local",
    },
    "groq": {
        "url": "https://api.groq.com/openai/v1/chat/completions",
        "model": "llama-3.3-70b-versatile",
        "key": "",
    },
    "openrouter": {
        "url": "https://openrouter.ai/api/v1/chat/completions",
        "model": "meta-llama/llama-3.3-70b-instruct",
        "key": "",
    },
}


def _resolve_provider_defaults() -> tuple:
    """Return (url, model, key) after applying LLM_PROVIDER preset + env overrides."""
    provider = (os.environ.get("LLM_PROVIDER") or "").strip().lower()
    preset = _PROVIDER_PRESETS.get(provider, {})

    # Ollama host override: OLLAMA_HOST lets you point at a remote Ollama instance
    if provider == "ollama":
        host = (os.environ.get("OLLAMA_HOST") or "http://localhost:11434").rstrip("/")
        preset = {**preset, "url": f"{host}/v1/chat/completions"}
        if os.environ.get("OLLAMA_MODEL"):
            preset = {**preset, "model": os.environ["OLLAMA_MODEL"]}

    default_url = preset.get("url", "https://api.groq.com/openai/v1/chat/completions")
    default_model = preset.get("model", "llama-3.3-70b-versatile")
    default_key = preset.get("key", "")

    url = (os.environ.get("LLM_API_URL") or "").strip() or default_url
    # Normalise: if URL ends at /v1 (no path), append /chat/completions
    if url.rstrip("/").endswith("/v1"):
        url = url.rstrip("/") + "/chat/completions"

    model = (os.environ.get("LLM_MODEL") or "").strip() or default_model
    key_override = (os.environ.get("LLM_API_KEY") or os.environ.get("GROQ_API_KEY") or "").strip()
    key = key_override or default_key

    return url, model, key


def _no_thinking_options(api_url: str) -> Dict[str, Any]:
    """Disable thinking using the endpoint's supported request fields.

    Ollama /v1 uses reasoning_effort, unlike vLLM's template option.
    Scope the Ollama field to its endpoint so a separate VLM is unaffected.
    """
    # Groq rejects unknown fields: chat_template_kwargs makes every call fail with HTTP 400.
    if "groq.com" in (api_url or "").lower():
        return {}
    options: Dict[str, Any] = {"chat_template_kwargs": {"enable_thinking": False}}
    provider = os.environ.get("LLM_PROVIDER", "").strip().lower()
    is_ollama = provider == "ollama" and api_url == API_URL
    try:
        is_ollama = is_ollama or urlparse(api_url).port == 11434
    except ValueError:
        pass
    if is_ollama:
        options["reasoning_effort"] = "none"
    return options


def _collect_api_keys() -> List[str]:
    """Primary + optional GROQ_API_KEY_FALLBACK; comma-separated values allowed."""
    keys: List[str] = []
    for env_name in ("LLM_API_KEY", "GROQ_API_KEY", "GROQ_API_KEY_FALLBACK"):
        val = os.environ.get(env_name) or ""
        for part in val.split(","):
            k = part.strip()
            if k and k not in keys:
                keys.append(k)
    return keys


# ── LLM configuration ─────────────────────────────────────────────────────────
_resolved_url, _resolved_model, _resolved_key = _resolve_provider_defaults()

API_KEYS = _collect_api_keys()
if not API_KEYS:
    API_KEYS = [_resolved_key] if _resolved_key else ["local"]
LLM_API_KEY = API_KEYS[0]

API_URL = _resolved_url
MODEL = _resolved_model


# ── APEX call context ─────────────────────────────────────────────────────────
# Every LLM call leaves this module with three headers that say WHAT it is, so
# the guardrail (src/rails_apex_v2/) can tell a person's typed text from APEX's
# own scaffolding by label instead of by guessing from the prompt:
#
#   X-Apex-Call-Site  which of the ~30 call sites this is (direct_chat, react_step,
#                     research_plan, ppt_planner, title, ...). Ids are the ones in
#                     src/rails_apex_v2/config/callsites.py.
#   X-Apex-Turn-Id    the POST /chat request id — every call of one turn shares it
#   X-Apex-Trace-Id   same value; the correlation key the gateway trace joins on
#
# Nothing about WHO the user is is sent: identity and session tracking are
# APEX's concern, not the guardrail's. The context is a ContextVar, so it does
# not follow work into a plain thread pool — see _mapreduce_compress in
# universal_agent.py, which copies it explicitly.
_APEX_CALL_CTX: "contextvars.ContextVar[Dict[str, str]]" = contextvars.ContextVar(
    "apex_call_ctx", default={}
)
_APEX_CONTEXT_HEADERS = {
    "call_site": "X-Apex-Call-Site",
    "turn_id": "X-Apex-Turn-Id",
    "trace_id": "X-Apex-Trace-Id",
}


@contextmanager
def apex_call_context(**fields: Any):
    """Merge non-empty ``fields`` into the call context for the block.
    Nested blocks override (a turn-level ``turn_id`` plus a call-level
    ``call_site``); an empty value leaves the outer one in place."""
    merged = {**_APEX_CALL_CTX.get(), **{k: str(v) for k, v in fields.items() if v}}
    token = _APEX_CALL_CTX.set(merged)
    try:
        yield
    finally:
        _APEX_CALL_CTX.reset(token)


def set_apex_turn(turn_id: Optional[str]) -> "contextvars.Token":
    """Turn-level context for a thread that cannot wrap its body in ``with``
    (routes_chat._run_agent_thread). Pair with ``reset_apex_turn``."""
    return _APEX_CALL_CTX.set({**_APEX_CALL_CTX.get(), **({"turn_id": str(turn_id), "trace_id": str(turn_id)} if turn_id else {})})


def reset_apex_turn(token: "contextvars.Token") -> None:
    try:
        _APEX_CALL_CTX.reset(token)
    except ValueError:
        pass


def get_apex_call_context() -> Dict[str, str]:
    return dict(_APEX_CALL_CTX.get())


def _context_headers() -> Dict[str, str]:
    ctx = _APEX_CALL_CTX.get()
    return {hdr: str(ctx[k])[:200] for k, hdr in _APEX_CONTEXT_HEADERS.items() if ctx.get(k)}


# Set by stream_chat when the gateway cut the stream mid-flight (a 200 with
# guardrail frames — the block cannot be a 403 once bytes were sent). Read with
# stream_was_blocked() right after the call, on the same thread.
_STREAM_BLOCKED: "contextvars.ContextVar[bool]" = contextvars.ContextVar("apex_stream_blocked", default=False)


def stream_was_blocked() -> bool:
    return _STREAM_BLOCKED.get()


def _request_headers(key: Optional[str] = None, *, api_url: Optional[str] = None) -> Dict[str, str]:
    endpoint = (api_url if api_url is not None else API_URL) or ""
    h: Dict[str, str] = {
        "Content-Type": "application/json",
        "User-Agent": "Mozilla/5.0 (Windows NT 6.1; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/58.0.3029.110 Safari/537.36"
    }
    h.update(_context_headers())
    ks = (key or "").strip()
    if ks:
        h["Authorization"] = f"Bearer {ks}"
    # OpenRouter recommends optional attribution headers (not required for auth)
    if "openrouter.ai" in endpoint.lower():
        ref = (os.environ.get("OPENROUTER_HTTP_REFERER") or "").strip()
        if ref:
            h["HTTP-Referer"] = ref
        title = (os.environ.get("OPENROUTER_APP_TITLE") or "").strip()
        if title:
            h["X-Title"] = title
    return h


print(f"[LLM] Using endpoint: {API_URL}  model: {MODEL}  keys: {len(API_KEYS)}", flush=True)
if "groq.com" in API_URL and (not API_KEYS or API_KEYS == ["local"] or LLM_API_KEY in ("", "local", "none")):
    print(
        "[LLM] WARNING: Groq requires a real API key. Set LLM_API_KEY or GROQ_API_KEY in llm.env "
        "(see https://console.groq.com/keys ).",
        flush=True,
    )


def _vlm_inherit_text_llm_key() -> bool:
    v = (os.environ.get("VLM_INHERIT_LLM_API_KEY") or "1").strip().lower()
    return v not in ("0", "false", "no", "off")


def _collect_vision_api_keys() -> List[Optional[str]]:
    """VLM / image keys. None means one attempt with no Authorization header."""
    keys: List[str] = []
    for env_name in (
        "VLM_API_KEY",
        "IMAGE_LLM_API_KEY",
        "IMAGE_GROQ_API_KEY",
        "IMAGE_GROQ_API_KEY_FALLBACK",
    ):
        val = os.environ.get(env_name) or ""
        for part in val.split(","):
            k = part.strip()
            if k and k not in keys:
                keys.append(k)
    if keys:
        return cast(List[Optional[str]], keys)
    if _vlm_inherit_text_llm_key():
        return cast(List[Optional[str]], list(API_KEYS))
    return [None]


_vlm_url = (os.environ.get("VLM_API_URL") or os.environ.get("IMAGE_LLM_API_URL") or "").strip()
IMAGE_API_URL = _vlm_url if _vlm_url else API_URL
_vlm_model = (os.environ.get("VLM_MODEL") or os.environ.get("IMAGE_LLM_MODEL") or "").strip()
IMAGE_MODEL = _vlm_model if _vlm_model else "llama-3.2-90b-vision-preview"
IMAGE_API_KEYS = _collect_vision_api_keys()
IMAGE_MODEL_FALLBACKS = [
    m.strip()
    for m in (os.environ.get("IMAGE_LLM_MODEL_FALLBACKS", "llama-3.2-11b-vision-preview,meta-llama/llama-4-scout-17b-16e-instruct") or "").split(",")
    if m.strip()
]
IMAGE_CONNECT_TIMEOUT = int(os.environ.get("IMAGE_LLM_CONNECT_TIMEOUT", "15"))
IMAGE_READ_TIMEOUT = int(os.environ.get("IMAGE_LLM_READ_TIMEOUT", "120"))
IMAGE_MAX_IMAGES = int(os.environ.get("IMAGE_LLM_MAX_IMAGES", "4"))
IMAGE_MAX_IMAGE_BYTES = int(os.environ.get("IMAGE_LLM_MAX_IMAGE_BYTES", str(8 * 1024 * 1024)))

_auth_mode = (
    "dedicated"
    if any((os.environ.get(n) or "").strip() for n in ("VLM_API_KEY", "IMAGE_LLM_API_KEY"))
    else ("inherit-text" if _vlm_inherit_text_llm_key() else "none")
)
print(
    f"[LLM] VLM / image endpoint: {IMAGE_API_URL}  model: {IMAGE_MODEL}  "
    f"fallbacks: {len(IMAGE_MODEL_FALLBACKS)}  auth: {_auth_mode}  key_slots: {len(IMAGE_API_KEYS)}",
    flush=True,
)

# ---------- context budget ----------
# Local models typically have smaller context windows; default 32K.
# Override with LLM_MAX_TOKENS env var if your model supports more.
MAX_CONTEXT_TOKENS = int(os.environ.get("LLM_MAX_TOKENS", "32000"))
CHARS_PER_TOKEN = 4
MAX_CONTEXT_CHARS = MAX_CONTEXT_TOKENS * CHARS_PER_TOKEN

# Groq may return 413 Payload Too Large if the JSON body exceeds their gateway limit
# (large system prompt + full email/PDF text in one message). Stay under this total.
def _groq_max_total_chars() -> int:
    if "groq.com" not in API_URL.lower():
        return 10**9
    return int(os.environ.get("GROQ_MAX_REQUEST_CHARS", "72000"))


def _groq_max_system_chars() -> int:
    if "groq.com" not in API_URL.lower():
        return 200000
    return int(os.environ.get("GROQ_MAX_SYSTEM_CHARS", "28000"))


def _groq_max_message_chars() -> int:
    if "groq.com" not in API_URL.lower():
        return 500000
    return int(os.environ.get("GROQ_MAX_MESSAGE_CHARS", "28000"))


# ---------- retry config ----------
MAX_RETRIES = int(os.environ.get("MAX_RETRIES", "5"))
RETRY_DELAY = float(os.environ.get("RETRY_DELAY", "5.0"))       # seconds
RETRY_DELAY_429 = float(os.environ.get("LLM_RETRY_DELAY_429", "20.0"))   # seconds for rate limit (429)
CONNECT_TIMEOUT = 15   # seconds
READ_TIMEOUT = 300     # seconds (5 min for large code generations)
# After all API keys return 429/401/403, wait and retry whole round (Groq rate limits)
MAX_KEY_ROTATION_ROUNDS = int(os.environ.get("MAX_KEY_ROTATION_ROUNDS", "5"))
# Non-streaming guardrail for chat() used by ReAct loop; prevents indefinite "Generating..." UI state.
NON_STREAM_MAX_ELAPSED_SECONDS = int(os.environ.get("LLM_NON_STREAM_MAX_SECONDS", "180"))

# ---------- rate limiting improvements ----------
# Maximum delay between retries (seconds) - prevents extremely long waits
MAX_RETRY_DELAY = float(os.environ.get("LLM_MAX_RETRY_DELAY", "120.0"))
# Minimum delay between retries (seconds) - prevents aggressive retrying
MIN_RETRY_DELAY = float(os.environ.get("LLM_MIN_RETRY_DELAY", "2.0"))
# Enable circuit breaker pattern to prevent repeated requests during sustained rate limits
CIRCUIT_BREAKER_ENABLED = os.environ.get("LLM_CIRCUIT_BREAKER_ENABLED", "true").lower() in ("1", "true", "yes")
# Circuit breaker opens after this many consecutive failures
CIRCUIT_BREAKER_THRESHOLD = int(os.environ.get("LLM_CIRCUIT_BREAKER_THRESHOLD", "3"))
# Circuit breaker resets after this many seconds
CIRCUIT_BREAKER_RESET_TIMEOUT = int(os.environ.get("LLM_CIRCUIT_BREAKER_RESET_TIMEOUT", "60"))

# ---------- rate limiter state management ----------
# Thread-safe rate limiter state
_rate_limiter_lock = threading.Lock()
_consecutive_failures = 0
_last_failure_time: Optional[float] = None
_circuit_breaker_open_until: Optional[float] = None
_last_request_time: Optional[float] = None
_request_queue: List[Dict] = []  # For request queuing


def _reset_rate_limiter_state() -> None:
    """Reset rate limiter state after a successful request."""
    global _consecutive_failures, _last_failure_time, _circuit_breaker_open_until
    with _rate_limiter_lock:
        _consecutive_failures = 0
        _last_failure_time = None
        _circuit_breaker_open_until = None


def _record_failure() -> None:
    """Record a failed request for rate limiting purposes."""
    global _consecutive_failures, _last_failure_time
    with _rate_limiter_lock:
        _consecutive_failures += 1
        _last_failure_time = time.time()


def _should_skip_request_due_to_circuit_breaker() -> bool:
    """Check if circuit breaker is open and should prevent requests."""
    if not CIRCUIT_BREAKER_ENABLED:
        return False
    
    global _circuit_breaker_open_until
    with _rate_limiter_lock:
        if _circuit_breaker_open_until is None:
            return False
        
        if time.time() < _circuit_breaker_open_until:
            return True
        
        # Reset circuit breaker if timeout has passed
        _circuit_breaker_open_until = None
        return False


def _open_circuit_breaker() -> None:
    """Open the circuit breaker to prevent requests during sustained failures."""
    global _circuit_breaker_open_until
    with _rate_limiter_lock:
        _circuit_breaker_open_until = time.time() + CIRCUIT_BREAKER_RESET_TIMEOUT


def _calculate_retry_delay(retry_after: Optional[float] = None, attempt: int = 1) -> float:
    """
    Calculate the retry delay with proper backoff and rate limit handling.
    
    Args:
        retry_after: The Retry-After header value from the API response
        attempt: The current attempt number (1-indexed)
    
    Returns:
        The calculated delay in seconds
    """
    # If API provides Retry-After header, use it (with safety bounds)
    if retry_after is not None:
        delay = float(retry_after)
        return max(MIN_RETRY_DELAY, min(MAX_RETRY_DELAY, delay))
    
    # Exponential backoff with jitter
    base_delay = RETRY_DELAY_429 * (2 ** min(attempt - 1, 4))
    delay = max(MIN_RETRY_DELAY, min(MAX_RETRY_DELAY, base_delay))
    
    # Add jitter to prevent thundering herd
    import random
    jitter = random.uniform(0.8, 1.2)
    return delay * jitter


def _wait_for_rate_limit(retry_after: Optional[float] = None, attempt: int = 1) -> float:
    """
    Wait for the rate limit to reset and update state.
    
    Args:
        retry_after: The Retry-After header value from the API response
        attempt: The current attempt number (1-indexed)
    
    Returns:
        The actual delay in seconds
    """
    delay = _calculate_retry_delay(retry_after, attempt)
    
    # Update state
    _record_failure()
    
    # Check if we should open circuit breaker
    if CIRCUIT_BREAKER_ENABLED and _consecutive_failures >= CIRCUIT_BREAKER_THRESHOLD:
        _open_circuit_breaker()
        print(
            f"[APEX llm] Circuit breaker opened due to {CIRCUIT_BREAKER_THRESHOLD} consecutive failures. "
            f"Waiting {CIRCUIT_BREAKER_RESET_TIMEOUT}s before retrying.",
            flush=True,
        )
    
    # Print rate limit warning
    if retry_after is not None:
        print(
            f"[APEX llm] Rate limited by API. Retry-After: {retry_after:.1f}s. "
            f"Waiting {delay:.1f}s (with backoff) before retry.",
            flush=True,
        )
    else:
        print(
            f"[APEX llm] Rate limited. Waiting {delay:.1f}s before retry (attempt {attempt}).",
            flush=True,
        )
    
    time.sleep(delay)
    return delay


def _can_make_request() -> Tuple[bool, Optional[str]]:
    """
    Check if a request can be made based on rate limiting and circuit breaker state.
    
    Returns:
        Tuple of (can_make_request, reason_if_not)
    """
    # Check circuit breaker
    if _should_skip_request_due_to_circuit_breaker():
        return False, "Circuit breaker is open due to sustained failures"
    
    return True, None


def get_rate_limit_status() -> Dict[str, Any]:
    """
    Get the current rate limiter status for monitoring purposes.
    
    Returns:
        Dictionary with rate limiter state information
    """
    import random  # Import here to avoid circular dependency
    with _rate_limiter_lock:
        circuit_breaker_open = _circuit_breaker_open_until is not None and (
            time.time() < _circuit_breaker_open_until
        )
        circuit_breaker_reset_at = (
            _circuit_breaker_open_until - time.time() if _circuit_breaker_open_until else None
        )
        
        return {
            "consecutive_failures": _consecutive_failures,
            "circuit_breaker_enabled": CIRCUIT_BREAKER_ENABLED,
            "circuit_breaker_open": circuit_breaker_open,
            "circuit_breaker_reset_in_seconds": (
                round(circuit_breaker_reset_at, 1) if circuit_breaker_reset_at else None
            ),
            "last_failure_time": (
                time.time() - _last_failure_time if _last_failure_time else None
            ),
            "max_retry_delay": MAX_RETRY_DELAY,
            "min_retry_delay": MIN_RETRY_DELAY,
            "retry_delay_429": RETRY_DELAY_429,
            "consecutive_failure_threshold": CIRCUIT_BREAKER_THRESHOLD,
            "circuit_breaker_reset_timeout": CIRCUIT_BREAKER_RESET_TIMEOUT,
        }


def reset_rate_limiter() -> None:
    """Reset the rate limiter state (useful for testing or recovery)."""
    _reset_rate_limiter_state()
    global _request_queue
    with _rate_limiter_lock:
        _request_queue = []


def queue_request(request_data: Dict) -> None:
    """
    Add a request to the queue for later processing.
    
    Args:
        request_data: Dictionary containing request parameters
    """
    with _rate_limiter_lock:
        _request_queue.append(request_data)


def process_queued_requests() -> List[Dict]:
    """
    Process all queued requests and return results.
    
    Returns:
        List of results from processing queued requests
    """
    results = []
    with _rate_limiter_lock:
        if not _request_queue:
            return results
        # Get all queued requests
        requests_to_process = list(_request_queue)
        _request_queue.clear()
    
    # Process each request
    for request_data in requests_to_process:
        try:
            result = _process_single_queued_request(request_data)
            results.append({"status": "success", "data": result})
        except Exception as exc:
            results.append({"status": "error", "error": str(exc)})
    
    return results


def _process_single_queued_request(request_data: Dict) -> Dict:
    """
    Process a single queued request.
    
    Args:
        request_data: Dictionary containing request parameters
    
    Returns:
        Result from the request
    """
    # This is a placeholder for actual request processing logic
    # In a real implementation, this would make the actual API call
    return {"processed": True, "timestamp": time.time()}


# ---------- throughput / output guardrails ----------
# Hard caps to keep provider load and billable output predictable under spikes.
MAX_PARALLEL_TEXT_CALLS = max(1, int(os.environ.get("APEX_LLM_MAX_PARALLEL_TEXT_CALLS", "64")))
MAX_PARALLEL_VISION_CALLS = max(1, int(os.environ.get("APEX_LLM_MAX_PARALLEL_VISION_CALLS", "24")))
MAX_OUTPUT_TOKENS = max(64, int(os.environ.get("APEX_LLM_MAX_OUTPUT_TOKENS", "4096")))
MAX_IMAGE_OUTPUT_TOKENS = max(64, int(os.environ.get("APEX_IMAGE_LLM_MAX_OUTPUT_TOKENS", "2500")))
LLM_ACQUIRE_TIMEOUT_S = max(1, int(os.environ.get("APEX_LLM_ACQUIRE_TIMEOUT_S", "12")))
_TEXT_LLM_SEMAPHORE = threading.BoundedSemaphore(MAX_PARALLEL_TEXT_CALLS)
_VISION_LLM_SEMAPHORE = threading.BoundedSemaphore(MAX_PARALLEL_VISION_CALLS)


def _clamp_requested_tokens(requested: int, cap: int) -> int:
    try:
        val = int(requested)
    except Exception:
        val = cap
    if val < 1:
        return 1
    return min(val, cap)


@contextmanager
def _llm_capacity_guard(kind: str):
    sem = _VISION_LLM_SEMAPHORE if kind == "vision" else _TEXT_LLM_SEMAPHORE
    acquired = sem.acquire(timeout=LLM_ACQUIRE_TIMEOUT_S)
    if not acquired:
        raise TimeoutError(
            f"{kind} LLM capacity is temporarily full "
            f"(>{MAX_PARALLEL_VISION_CALLS if kind == 'vision' else MAX_PARALLEL_TEXT_CALLS} inflight)"
        )
    try:
        yield
    finally:
        sem.release()


def _parse_retry_after_seconds(resp: requests.Response) -> Optional[float]:
    """Honor Groq Retry-After when present (seconds or HTTP-date)."""
    h = (resp.headers.get("Retry-After") or "").strip()
    if not h:
        return None
    try:
        return float(h)
    except ValueError:
        return None


def _close_response(r: requests.Response) -> None:
    try:
        r.close()
    except Exception:
        pass


def estimate_tokens(text: str) -> int:
    """Rough token count (1 token ~ 4 chars)."""
    return len(text) // CHARS_PER_TOKEN


def trim_messages_to_budget(
    messages: List[Dict],
    max_tokens: int = MAX_CONTEXT_TOKENS,
    pin_last_user: bool = True,
) -> List[Dict]:
    """Keep system message + as many recent messages as fit in the budget.

    Args:
        messages:      Full message list (system + history + current user turn).
        max_tokens:    Context window size in tokens.
        pin_last_user: If True (default), the last user message is ALWAYS kept
                       regardless of budget pressure.  Older history messages
                       are evicted first (oldest → newest) so the model always
                       sees the actual question being asked.  Set False only
                       when you have pre-compressed the user message yourself.
    """
    system_msgs = [m for m in messages if m["role"] == "system"]
    other_msgs  = [m for m in messages if m["role"] != "system"]

    budget        = min(max_tokens * CHARS_PER_TOKEN, _groq_max_total_chars())
    system_budget = min(budget // 2, _groq_max_system_chars())
    msg_cap       = _groq_max_message_chars()

    # ── 1. Trim system prompt ──────────────────────────────────────────────────
    trimmed_system: List[Dict] = []
    for m in system_msgs:
        content = m["content"]
        if len(content) > system_budget:
            content = content[:system_budget] + "\n\n... [system truncated to fit context]"
        trimmed_system.append({"role": "system", "content": content})

    used = sum(len(m["content"]) for m in trimmed_system)

    # ── 2. Isolate the pinned user message (last user turn) ───────────────────
    pinned: Optional[Dict] = None
    history_msgs = list(other_msgs)
    if pin_last_user:
        # Walk backwards to find the last user-role message
        for i in range(len(history_msgs) - 1, -1, -1):
            if history_msgs[i]["role"] == "user":
                raw = history_msgs.pop(i)
                content = raw["content"]
                if len(content) > msg_cap:
                    # User message is too long even for msg_cap — this means
                    # _mapreduce_compress() was NOT invoked upstream.
                    # Hard-cap it and log so the caller knows to add compression.
                    import logging as _log
                    _log.getLogger("apex.llm").warning(
                        "[trim_messages] pinned user message too large "
                        "(%d chars > %d msg_cap) — truncating. "
                        "Consider routing through _mapreduce_compress().",
                        len(content), msg_cap,
                    )
                    content = content[:msg_cap] + (
                        "\n\n[⚠️ Your message was very long and has been partially truncated. "
                        "For best results with long text, please ask a specific question "
                        "or upload the content as a file instead of pasting it.]"
                    )
                pinned = {**raw, "content": content}
                used += len(pinned["content"])
                break

    # ── 3. Fill remaining budget with history (newest first, evict oldest) ────
    kept: List[Dict] = []
    for msg in reversed(history_msgs):
        content = msg["content"]
        if len(content) > msg_cap:
            content = content[:msg_cap] + "\n\n... [truncated to fit API limit]"
        msg_len = len(content)
        if used + msg_len > budget:
            break  # No more room — older history silently dropped (expected)
        kept.insert(0, {**msg, "content": content})
        used += msg_len

    # ── 4. Re-attach pinned user message at the end ───────────────────────────
    result = trimmed_system + kept
    if pinned is not None:
        result.append(pinned)
    return result


# ---------- streaming call ----------
def stream_chat(
    messages: List[Dict],
    temperature: float = 0.2,
    max_tokens: int = 4096,
    on_token: Optional[Callable[[str], None]] = None,
    max_context_tokens: Optional[int] = None,
    call_site: Optional[str] = None,
) -> str:
    """
    Send messages to the LLM with streaming.
    Calls on_token(delta) for each chunk.
    Retries on connection failure.
    Returns full response text.

    ``call_site`` labels the call for the guardrail (X-Apex-Call-Site); see the
    "APEX call context" block above. A blocked call returns a string starting
    with ``[GUARDRAIL_BLOCKED]`` (also for a stream the gateway cut mid-flight).
    """
    with apex_call_context(call_site=call_site):
        return _stream_chat_impl(messages, temperature, max_tokens, on_token, max_context_tokens)


def _stream_chat_impl(
    messages: List[Dict],
    temperature: float,
    max_tokens: int,
    on_token: Optional[Callable[[str], None]],
    max_context_tokens: Optional[int],
) -> str:
    _STREAM_BLOCKED.set(False)
    default_printer = lambda d: (print(d, end="", flush=True))
    token_callback = on_token or default_printer
    ctx = max_context_tokens or MAX_CONTEXT_TOKENS
    out_tokens = _clamp_requested_tokens(max_tokens, MAX_OUTPUT_TOKENS)

    try:
        with _llm_capacity_guard("text"):
            for attempt in range(1, MAX_KEY_ROTATION_ROUNDS + 1):
                full_text = ""
                try:
                    print(
                        f"[APEX llm] stream_chat round={attempt}/{MAX_KEY_ROTATION_ROUNDS} msgs={len(messages)} "
                        f"has_callback={on_token is not None}",
                        flush=True,
                    )
                    trimmed = trim_messages_to_budget(messages, max_tokens=ctx)
                    payload = {
                        "model": MODEL,
                        "messages": trimmed,
                        "temperature": temperature,
                        "top_p": 0.95,
                        "max_tokens": out_tokens,
                        "stream": True,
                        **_no_thinking_options(API_URL),
                    }
                    resp = None
                    last_retry_after: Optional[float] = None
                    shrunk_413 = False
                    for key in API_KEYS:
                        r = requests.post(
                            API_URL, headers=_request_headers(key), json=payload,
                            stream=True, timeout=(CONNECT_TIMEOUT, READ_TIMEOUT)
                        )
                        if r.status_code == 200:
                            resp = r
                            break
                        # Handle 403 guardrail responses
                        if r.status_code == 403:
                            try:
                                guardrail_data = r.json()
                                if guardrail_data.get("guardrail"):
                                    # Extract the guardrail message from the response
                                    guardrail_message = guardrail_data.get("choices", [{}])[0].get("message", {}).get("content", "")
                                    return blocked_answer(guardrail_message, guardrail_data)
                            except (json.JSONDecodeError, KeyError, IndexError):
                                pass
                            # Continue to next key if no guardrail data
                            continue
                        ra = _parse_retry_after_seconds(r)
                        if ra is not None:
                            last_retry_after = ra
                        print(
                            f"[APEX llm] stream_chat key rejected HTTP {r.status_code} (try next key or backoff)",
                            flush=True,
                        )
                        if r.status_code == 413:
                            _close_response(r)
                            ctx = max(2000, ctx // 2)
                            shrunk_413 = True
                            break
                        if r.status_code in (401, 429):
                            _close_response(r)
                            continue
                        _close_response(r)
                        return f"[ERROR] LLM HTTP {r.status_code}: {(r.text or '')[:400]}"

                    if shrunk_413:
                        if attempt < 8:
                            continue
                        return (
                            "[ERROR] LLM call failed: 413 Payload Too Large even after shrinking context. "
                            "Try a smaller file or fewer attachments."
                        )

                    if resp is None:
                        # Use the new rate limiting utilities
                        wait = _wait_for_rate_limit(last_retry_after, attempt)
                        if attempt < MAX_KEY_ROTATION_ROUNDS:
                            print(
                                f"[APEX llm] all {len(API_KEYS)} key(s) rate-limited or auth failed; sleep {wait:.1f}s then retry",
                                flush=True,
                            )
                            continue
                        return (
                            "[ERROR] LLM call failed: 429 Too Many Requests (all keys exhausted). "
                            "Wait a few minutes or add another Groq API key in llm.env."
                        )

                    with resp:
                        resp.raise_for_status()
                        n_tokens = 0
                        cut_payload: Optional[dict] = None
                        for line in resp.iter_lines():
                            if not line:
                                continue
                            decoded = line.decode("utf-8")
                            if not decoded.startswith("data: "):
                                continue
                            data_str = decoded[6:]
                            if data_str.strip() == "[DONE]":
                                break
                            try:
                                data_json = json.loads(data_str)
                                # A stream the gateway cut mid-flight is a 200 (the status line
                                # was already sent), so it cannot be a 403: it is marked by a
                                # top-level `guardrail` key on the cut frames instead.
                                _g = data_json.get("guardrail") if isinstance(data_json, dict) else None
                                if isinstance(_g, dict) and _g.get("action") == "output_blocked":
                                    cut_payload = data_json
                                delta = data_json["choices"][0]["delta"].get("content", "")
                                if delta:
                                    n_tokens += 1
                                    if n_tokens == 1:
                                        print("[APEX llm] stream_chat first token received", flush=True)
                                    token_callback(delta)
                                    full_text += delta
                            except (json.JSONDecodeError, KeyError, IndexError):
                                continue
                        print(
                            f"[APEX llm] stream_chat finished chars={len(full_text)} token_events={n_tokens}",
                            flush=True,
                        )
                    if cut_payload is not None:
                        _STREAM_BLOCKED.set(True)
                        return blocked_answer(str((cut_payload.get("guardrail") or {}).get("reason") or ""), cut_payload)
                    return full_text

                except requests.exceptions.ConnectionError:
                    if attempt < MAX_RETRIES:
                        msg = f"\n[LLM] Connection failed, retrying in {RETRY_DELAY}s (attempt {attempt}/{MAX_RETRIES})...\n"
                        print(msg, file=sys.stderr, flush=True)
                        time.sleep(RETRY_DELAY)
                    else:
                        full_text = (
                            "[ERROR] Cannot connect to LLM API at " + API_URL + ". "
                            "Check that the LLM server is running and accessible."
                        )
                        print(full_text, file=sys.stderr)
                        return full_text

                except requests.exceptions.Timeout:
                    full_text = "[ERROR] LLM request timed out. The model may be overloaded."
                    print(full_text, file=sys.stderr)
                    return full_text

                except Exception as exc:
                    full_text = f"[ERROR] LLM call failed: {exc}"
                    print(full_text, file=sys.stderr)
                    return full_text
            return full_text
    except TimeoutError:
        return "[ERROR] LLM is busy at the moment. Please retry shortly."


# ---------- non-streaming call (still available) ----------
def chat(
    messages: List[Dict],
    temperature: float = 0.2,
    max_tokens: int = 4096,
    max_context_tokens: Optional[int] = None,
    call_site: Optional[str] = None,
) -> str:
    """
    Non-streaming call. Returns full response text.
    max_context_tokens: override for large docs (e.g. BRS). Default uses MAX_CONTEXT_TOKENS.

    ``call_site`` labels the call for the guardrail (X-Apex-Call-Site); see the
    "APEX call context" block above. A blocked call returns a string starting
    with ``[GUARDRAIL_BLOCKED]``.
    """
    with apex_call_context(call_site=call_site):
        return _chat_impl(messages, temperature, max_tokens, max_context_tokens)


def _chat_impl(
    messages: List[Dict],
    temperature: float,
    max_tokens: int,
    max_context_tokens: Optional[int],
) -> str:
    last_error = None
    ctx = max_context_tokens or MAX_CONTEXT_TOKENS
    out_tokens = _clamp_requested_tokens(max_tokens, MAX_OUTPUT_TOKENS)
    started_at = time.time()
    try:
        with _llm_capacity_guard("text"):
            for attempt in range(1, MAX_KEY_ROTATION_ROUNDS + 1):
                elapsed = time.time() - started_at
                if elapsed > NON_STREAM_MAX_ELAPSED_SECONDS:
                    return (
                        "[ERROR] LLM non-streaming call exceeded time budget "
                        f"({NON_STREAM_MAX_ELAPSED_SECONDS}s)."
                    )
                try:
                    print(
                        f"[APEX llm] chat round={attempt}/{MAX_KEY_ROTATION_ROUNDS} "
                        f"msgs={len(messages)} elapsed={elapsed:.1f}s",
                        flush=True,
                    )
                    trimmed = trim_messages_to_budget(messages, max_tokens=ctx)
                    payload = {
                        "model": MODEL,
                        "messages": trimmed,
                        "temperature": temperature,
                        "top_p": 0.95,
                        "max_tokens": out_tokens,
                        "stream": False,
                        **_no_thinking_options(API_URL),
                    }
                    resp = None
                    last_retry_after: Optional[float] = None
                    shrunk_413 = False
                    for key in API_KEYS:
                        r = requests.post(
                            API_URL, headers=_request_headers(key), json=payload,
                            timeout=(CONNECT_TIMEOUT, READ_TIMEOUT)
                        )
                        if r.status_code == 200:
                            resp = r
                            break
                        # Handle 403 guardrail responses
                        if r.status_code == 403:
                            try:
                                guardrail_data = r.json()
                                if guardrail_data.get("guardrail"):
                                    # Extract the guardrail message from the response
                                    guardrail_message = guardrail_data.get("choices", [{}])[0].get("message", {}).get("content", "")
                                    return blocked_answer(guardrail_message, guardrail_data)
                            except (json.JSONDecodeError, KeyError, IndexError):
                                pass
                            # Continue to next key if no guardrail data
                            continue
                        ra = _parse_retry_after_seconds(r)
                        if ra is not None:
                            last_retry_after = ra
                        print(
                            f"[APEX llm] chat key rejected HTTP {r.status_code} (try next key or backoff)",
                            flush=True,
                        )
                        if r.status_code == 413:
                            ctx = max(2000, ctx // 2)
                            shrunk_413 = True
                            break
                        if r.status_code in (401, 429):
                            continue
                        return f"[ERROR] LLM HTTP {r.status_code}: {(r.text or '')[:400]}"

                    if shrunk_413:
                        if attempt < 8:
                            continue
                        return (
                            "[ERROR] LLM call failed: 413 Payload Too Large even after shrinking context. "
                            "Try a smaller email/file or split the content."
                        )

                    if resp is None:
                        # Use the new rate limiting utilities
                        wait = _wait_for_rate_limit(last_retry_after, attempt)
                        if attempt < MAX_KEY_ROTATION_ROUNDS:
                            print(
                                f"[APEX llm] chat all keys exhausted; sleep {wait:.1f}s then retry",
                                flush=True,
                            )
                            continue
                        return (
                            "[ERROR] LLM call failed: 429 Too Many Requests (all keys exhausted). "
                            "Wait a few minutes or add another Groq API key in llm.env."
                        )

                    resp.raise_for_status()
                    data = resp.json()
                    print(
                        f"[APEX llm] chat finished chars={len(data['choices'][0]['message']['content'])}",
                        flush=True,
                    )
                    return data["choices"][0]["message"]["content"]

                except requests.exceptions.ConnectionError:
                    last_error = "Cannot connect to LLM API at " + API_URL
                    if attempt < MAX_RETRIES:
                        time.sleep(RETRY_DELAY)
                    else:
                        return f"[ERROR] {last_error}"

                except requests.exceptions.Timeout:
                    return "[ERROR] LLM request timed out."

                except requests.exceptions.HTTPError as exc:
                    last_error = str(exc)
                    if exc.response is not None and exc.response.status_code == 429:
                        # Use the new rate limiting utilities
                        retry_after = _parse_retry_after_seconds(exc.response)
                        wait = _wait_for_rate_limit(retry_after, attempt)
                        if attempt < 4:
                            continue
                    return f"[ERROR] LLM call failed: {last_error}"

                except Exception as exc:
                    return f"[ERROR] LLM call failed: {exc}"
    except TimeoutError:
        return "[ERROR] LLM is busy at the moment. Please retry shortly."
    return f"[ERROR] LLM call failed after retries. {last_error or 'Unknown error'}"


# ---------- streaming call that prints + returns ----------
def stream_and_print(
    messages: List[Dict],
    temperature: float = 0.2,
    max_tokens: int = 4096,
    prefix: str = "",
) -> str:
    """
    Stream LLM response directly to stdout with optional prefix.
    Returns the full response text.
    """
    if prefix:
        print(prefix, flush=True)

    tokens = []

    def collect(delta):
        tokens.append(delta)
        print(delta, end="", flush=True)

    result = stream_chat(messages, temperature=temperature, max_tokens=max_tokens, on_token=collect)
    print()  # newline after streaming
    return result


def summarize_images(
    user_prompt: str,
    images: List[Dict[str, bytes]],
    *,
    intent_system: Optional[str] = None,
    temperature: float = 0.2,
    max_tokens: int = 2500,
    conversation_history: Optional[List[Dict[str, str]]] = None,
    force_structured_summary: bool = False,
) -> str:
    """Vision call. Always labelled ``vision`` for the guardrail."""
    with apex_call_context(call_site="vision"):
        return _summarize_images_impl(
            user_prompt, images, intent_system=intent_system, temperature=temperature,
            max_tokens=max_tokens, conversation_history=conversation_history,
            force_structured_summary=force_structured_summary,
        )


def _summarize_images_impl(
    user_prompt: str,
    images: List[Dict[str, bytes]],
    *,
    intent_system: Optional[str] = None,
    temperature: float = 0.2,
    max_tokens: int = 2500,
    conversation_history: Optional[List[Dict[str, str]]] = None,
    force_structured_summary: bool = False,
) -> str:
    if not images:
        return "[ERROR] No images provided for image summary."

    selected_images = images[: max(1, IMAGE_MAX_IMAGES)]
    user_text_clean = (user_prompt or "").strip()
    has_question = bool(user_text_clean)

    if has_question:
        text_instruction = user_text_clean
        if intent_system:
            text_instruction = (
                f"{user_text_clean}\n\n"
                f"(Mode hint, do not override the user's question: {intent_system.strip()})"
            )
    else:
        if force_structured_summary:
            text_instruction = (
                "Summarize this image clearly and concisely. Cover what it shows, "
                "any important visible text, and the main takeaways. Use short "
                "paragraphs or bullets -- whatever reads best for a human. "
                "Do not invent details that are not visible."
            )
            if intent_system:
                text_instruction += f"\n\nExtra guidance: {intent_system.strip()}"
        else:
            text_instruction = (
                "Describe this image in 2-4 sentences, in plain language. "
                "Mention the most important thing on screen. Skip boilerplate "
                "like 'Overview:' or 'Observations:'."
            )

    user_blocks: List[Dict[str, str]] = [{"type": "text", "text": text_instruction}]

    def _mime_from_name(name: str) -> str:
        n = (name or "").lower()
        if n.endswith(".png"):
            return "image/png"
        if n.endswith(".webp"):
            return "image/webp"
        if n.endswith(".gif"):
            return "image/gif"
        return "image/jpeg"

    added = 0
    for item in selected_images:
        name = str(item.get("name", "image"))
        data = item.get("bytes") or b""
        if not isinstance(data, (bytes, bytearray)) or not data:
            continue
        if len(data) > IMAGE_MAX_IMAGE_BYTES:
            continue
        mime = _mime_from_name(name)
        b64 = base64.b64encode(bytes(data)).decode("ascii")
        user_blocks.append({"type": "image_url", "image_url": {"url": f"data:{mime};base64,{b64}"}})
        added += 1

    if added == 0:
        return "[ERROR] No valid image bytes available (or image too large)."

    system_prompt = (
        "You are a helpful, conversational AI assistant. You can see any image "
        "the user attaches. Your job is to answer the user's actual question "
        "in a natural, human tone -- not to produce a report.\n\n"
        "Rules:\n"
        "- ALWAYS answer the user's latest message directly.\n"
        "- Use the image as context/evidence for your answer.\n"
        "- Do not invent details that are not visible.\n"
        "- Keep answers proportional to the question."
    )

    history_messages: List[Dict[str, object]] = []
    if conversation_history:
        recent = [
            turn for turn in conversation_history
            if isinstance(turn, dict)
            and turn.get("role") in ("user", "assistant")
            and isinstance(turn.get("content"), str)
            and turn.get("content", "").strip()
        ][-8:]
        for turn in recent:
            history_messages.append({"role": turn["role"], "content": turn["content"]})

    messages: List[Dict[str, object]] = [{"role": "system", "content": system_prompt}]
    messages.extend(history_messages)
    messages.append({"role": "user", "content": user_blocks})

    out_tokens = _clamp_requested_tokens(max_tokens, MAX_IMAGE_OUTPUT_TOKENS)
    model_candidates: List[str] = [IMAGE_MODEL] + [m for m in IMAGE_MODEL_FALLBACKS if m != IMAGE_MODEL]
    decommissioned_models: set[str] = set()
    last_error: Optional[str] = None
    try:
        with _llm_capacity_guard("vision"):
            for model_name in model_candidates:
                for attempt in range(1, MAX_KEY_ROTATION_ROUNDS + 1):
                    payload = {
                        "model": model_name,
                        "messages": messages,
                        "temperature": temperature,
                        "top_p": 0.95,
                        "max_tokens": out_tokens,
                        "stream": False,
                        **_no_thinking_options(IMAGE_API_URL),
                    }
                    print(
                        f"[APEX llm] summarize_images model={model_name} round={attempt}/{MAX_KEY_ROTATION_ROUNDS} images={added}",
                        flush=True,
                    )
                    for vkey in IMAGE_API_KEYS:
                        try:
                            r = requests.post(
                                IMAGE_API_URL,
                                headers=_request_headers(vkey, api_url=IMAGE_API_URL),
                                json=payload,
                                timeout=(IMAGE_CONNECT_TIMEOUT, IMAGE_READ_TIMEOUT),
                            )
                            if r.status_code == 200:
                                data = r.json()
                                content = data["choices"][0]["message"]["content"]
                                if isinstance(content, list):
                                    content = "\n".join(
                                        c.get("text", "") for c in content if isinstance(c, dict)
                                    ).strip()
                                return str(content)
                            body = (r.text or "")[:400]
                            low = body.lower()
                            if (
                                r.status_code == 400
                                and (
                                    "model_decommissioned" in low
                                    or "no longer supported" in low
                                    or "decommissioned" in low
                                )
                            ):
                                decommissioned_models.add(model_name)
                                last_error = f"Model decommissioned: {model_name}"
                                break
                            if r.status_code == 403:
                                # A guardrail refusal is a verdict, not a bad key: rotating keys
                                # and retrying it is the multi-minute retry storm the chat paths
                                # already avoid (see chat()/stream_chat()).
                                try:
                                    _gd = r.json()
                                    if isinstance(_gd, dict) and _gd.get("guardrail"):
                                        _msg = (_gd.get("choices") or [{}])[0].get("message", {}).get("content", "")
                                        return blocked_answer(_msg, _gd)
                                except (ValueError, KeyError, IndexError, AttributeError):
                                    pass
                            if r.status_code in (401, 403, 429):
                                last_error = f"HTTP {r.status_code}"
                                # Use the new rate limiting utilities for 429
                                if r.status_code == 429:
                                    retry_after = _parse_retry_after_seconds(r)
                                    _wait_for_rate_limit(retry_after, attempt)
                                continue
                            return f"[ERROR] Image summary LLM HTTP {r.status_code}: {body}"
                        except requests.exceptions.Timeout:
                            last_error = "Timeout"
                        except Exception as exc:
                            last_error = str(exc)
                    if model_name in decommissioned_models:
                        break
                    if attempt < MAX_KEY_ROTATION_ROUNDS:
                        time.sleep(min(8, 1 + attempt))
    except TimeoutError:
        return "[ERROR] Vision model is busy at the moment. Please retry shortly."
    return (
        "[ERROR] Image summary model call failed after retries. "
        f"Last error: {last_error or 'Unknown error'}"
    )

