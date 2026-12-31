"""Smart profile update of one chat turn (PROFILE_SMART_UPDATE_ENABLED).

  1. The profile model lists facts from the user's message (prompt.py).
  2. facts.py refuses what the message does not clearly state. Repairable
     facts go back to the model once.
  3. Facts of the per-turn memory extraction fill what the model missed.
  4. rules.py saves them on the newest profile: Redis transaction with the
     hybrid store, Oracle directly without it.

A model failure still leaves step 3. Logs carry paths and codes, never values.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections import Counter
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from app.features.memory.profile_update import facts as f
from app.features.memory.profile_update import rules
from app.features.memory.profile_update.prompt import build_messages, repair_request

logger = logging.getLogger(__name__)

_MAX_OUTPUT_TOKENS = 2048
_PREVIOUS_CHARS = 1500
_STORE_ATTEMPTS = 3
_STORE_RETRY_S = 0.5
_FAILED_REPLIES = ("[ERROR]", "[GUARDRAIL_BLOCKED]")


def previous_exchange(history: Any) -> Optional[Dict[str, str]]:
    """The last user message and answer before this turn, shortened."""
    found: Dict[str, str] = {}
    for entry in reversed(history if isinstance(history, list) else []):
        role = entry.get("role") if isinstance(entry, dict) else None
        content = entry.get("content") if role in ("user", "assistant") else None
        if not isinstance(content, str) or not content.strip():
            continue
        if role in found or (role == "assistant" and "user" in found):
            break
        # A question comes at the end of an answer, a statement anywhere.
        found[role] = content.strip()[-_PREVIOUS_CHARS:]
        if len(found) == 2:
            break
    return {r: found[r] for r in ("user", "assistant") if r in found} or None


def answers_a_question(message: str, previous: Any) -> bool:
    """True for a short "yes" to the assistant's question, which is not trivial."""
    return isinstance(previous, dict) and bool(f.confirmed_question(message or "", previous))


# ---------------------------------------------------------------------------
# Model
# ---------------------------------------------------------------------------

def _parse(raw: str) -> Optional[List[Any]]:
    """The "facts" list of a reply, or None when there is none."""
    from app.features.memory.summaries import user_summary as us

    text = us._strip_model_thinking(raw)
    for candidate in [text, *us._balanced_json_objects(text)]:
        try:
            data = json.loads(candidate)
        except ValueError:
            continue
        if isinstance(data, dict) and isinstance(data.get("facts"), list):
            return data["facts"]
        if isinstance(data, list) and all(isinstance(x, dict) and "field" in x for x in data):
            return data
    return None


def _context_tokens(messages: Sequence[Mapping[str, str]]) -> Optional[int]:
    """A budget that keeps the client from cutting the prompt, or None for the default."""
    from app.shared.llm import client

    system = len(messages[0]["content"])
    total = sum(len(m["content"]) for m in messages)
    needed = max(2 * system, total) // client.CHARS_PER_TOKEN + 64
    if needed <= client.MAX_CONTEXT_TOKENS:
        return None
    logger.warning(
        "[PROFILE_UPDATE] Prompt needs about %d tokens, LLM_MAX_TOKENS is %d; sent whole. "
        "Check that the model's context window is large enough.",
        total // client.CHARS_PER_TOKEN, client.MAX_CONTEXT_TOKENS)
    return needed


async def _ask(messages: List[Dict[str, str]]) -> Optional[str]:
    """The model's reply, or None when the call failed."""
    from app.shared.llm import chat as llm_chat

    options: Dict[str, Any] = {"call_site": "summary_merge"}
    budget = _context_tokens(messages)
    if budget:
        options["max_context_tokens"] = budget
    try:
        raw = await asyncio.to_thread(llm_chat, messages, 0.0, _MAX_OUTPUT_TOKENS, **options)
    except Exception as exc:
        logger.warning("[PROFILE_UPDATE] Model call failed: %s", type(exc).__name__)
        return None
    if str(raw or "").lstrip().startswith(_FAILED_REPLIES):
        logger.warning("[PROFILE_UPDATE] Model call failed: error reply")
        return None
    return raw or ""


async def _model_facts(
    profile: Mapping[str, Any], message: str, answer: str,
    previous: Optional[Mapping[str, str]],
) -> Tuple[str, List[f.Fact], List[f.Refusal]]:
    """(status, facts, refused) of the profile model, with one repair request."""
    messages = build_messages(profile, message, answer, previous)
    raw = await _ask(messages)
    if raw is None:
        return "failed", [], []
    listed = _parse(raw)
    good, bad = f.read_model_facts(listed or [], message, previous)
    repairable = [r for r in bad if r.reason in f.RETRYABLE]
    if listed is not None and not repairable:
        return "ok" if listed else "none", good, bad

    raw_again = await _ask(messages + [
        {"role": "assistant", "content": raw[:6000]},
        {"role": "user", "content": repair_request(repairable)},
    ])
    listed_again = _parse(raw_again or "")
    if listed_again is None:
        return "unreadable" if listed is None else "ok", good, bad
    more, bad_again = f.read_model_facts(listed_again, message, previous)
    # The first reading of a field stands; the repair only adds.
    good = rules.combine(good, more)
    return "repaired", good, [r for r in bad if r.reason not in f.RETRYABLE] + bad_again


# ---------------------------------------------------------------------------
# Storage
# ---------------------------------------------------------------------------

async def _with_retries(action: Any) -> Any:
    """Run a hybrid-store action again after a short storage failure.

    Repeating a commit is safe: facts that are already saved change nothing.
    """
    from app.features.memory.summaries.summary_store import ProfileStoreError

    for attempt in range(1, _STORE_ATTEMPTS + 1):
        try:
            return await action()
        except ProfileStoreError:
            if attempt == _STORE_ATTEMPTS:
                raise
            await asyncio.sleep(_STORE_RETRY_S * attempt)


def _base(stored: Optional[Mapping[str, Any]], login_id: str) -> Dict[str, Any]:
    from app.features.memory.summaries import user_summary as us

    profile = us._normalize_summary(dict(stored)) if stored else us._empty_summary()
    if not isinstance(profile.get("profile"), dict):
        profile["profile"] = {}
    profile["profile"]["login_id"] = login_id
    return profile


async def _commit_hybrid(service: Any, login_id: str, facts: Sequence[f.Fact]) -> Tuple[bool, List[rules.Outcome]]:
    from app.features.memory.summaries import summary_store as store

    latest: List[rules.Outcome] = []

    def mutate(stored: Optional[Dict[str, Any]]) -> Any:
        result = rules.apply_facts(_base(stored, login_id), facts)
        latest[:] = result.outcomes
        if not result.changed:
            return store.MutateResult(None, store.UNCHANGED)
        return store.MutateResult(result.profile, store.COMMITTED, allow_empty=result.withdrew)

    outcome = await _with_retries(lambda: service.hybrid_store.commit(login_id, mutate))
    if outcome.status == store.RACE_LOST:
        logger.warning("[PROFILE_UPDATE] login=%s not saved: too many parallel updates", login_id)
    return outcome.status == store.COMMITTED, latest


async def _write_oracle(service: Any, login_id: str, profile: Dict[str, Any],
                        raise_on_oracle_failure: bool) -> bool:
    from app.features.memory.summaries.user_summary import summary_to_text

    if raise_on_oracle_failure:
        # No operations: when Oracle is down the turn is queued, not the
        # result, so the rules run on the profile stored at that time.
        return await service._write_profile_or_raise(login_id, profile, [])
    return bool(await service.oracle_dal.upsert_user_summary(
        login_id=login_id, summary_json=profile, summary_text=summary_to_text(profile)))


# ---------------------------------------------------------------------------
# One turn
# ---------------------------------------------------------------------------

async def update_from_turn(
    service: Any,
    login_id: str,
    human_message: str,
    ai_message: str,
    *,
    previous: Optional[Mapping[str, str]] = None,
    extracted_facts: Optional[Sequence[Any]] = None,
    raise_on_oracle_failure: bool = False,
) -> bool:
    """Update the profile from one turn; True when it changed.

    ``service`` is the UserSummaryService that owns the stores.
    """
    if not human_message or not human_message.strip():
        return False
    from app.features.memory.summaries.summary_store import ProfileStoreError

    hybrid = service.hybrid_enabled
    try:
        if hybrid:
            stored = (await _with_retries(lambda: service.hybrid_store.load(login_id))).profile
        elif raise_on_oracle_failure:
            stored = await service._read_profile_or_raise(login_id)
        else:
            stored = await service._get_session_summary(login_id)
    except ProfileStoreError as exc:
        # Unknown is not empty: never build on a profile that was not read.
        logger.warning("[PROFILE_UPDATE] login=%s skipped, profile not readable: %s",
                       login_id, type(exc).__name__)
        return False

    limit = int(service.config.memory_extraction_max_chars)
    message, answer = human_message[:limit], (ai_message or "")[:limit]
    profile = _base(stored, login_id)

    status, from_model, refused = await _model_facts(profile, message, answer, previous)
    extracted, extracted_refused = f.read_extracted_facts(extracted_facts or [], message)
    facts = rules.combine(from_model, extracted)

    changed, outcomes = False, []
    if facts:
        if hybrid:
            try:
                changed, outcomes = await _commit_hybrid(service, login_id, facts)
            except ProfileStoreError as exc:
                logger.warning("[PROFILE_UPDATE] login=%s not saved, store failed: %s",
                               login_id, type(exc).__name__)
        else:
            result = rules.apply_facts(profile, facts)
            outcomes = result.outcomes
            if result.changed:
                changed = await _write_oracle(
                    service, login_id, result.profile, raise_on_oracle_failure)
                if not changed:
                    logger.warning("[PROFILE_UPDATE] login=%s not saved, Oracle write failed",
                                   login_id)

    logger.info(
        "[PROFILE_UPDATE] login=%s saved=%s model=%s facts=%d extracted=%d outcomes=%s refused=%s",
        login_id, changed, status, len(from_model), len(facts) - len(from_model),
        [f"{o.path}:{o.code}" + (f"({o.detail})" if o.detail else "") for o in outcomes],
        dict(Counter(f"{r.path}:{r.reason}" for r in [*refused, *extracted_refused])),
    )
    return changed
