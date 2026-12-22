"""In-process SymSpell checker for the chat composer.

The dictionary loads once. Product terms are inserted with a high count so
they are treated as real words and are not rewritten.
"""

from __future__ import annotations

import importlib.resources as resources
import re
import threading

from symspellpy import SymSpell, Verbosity

_WORD = re.compile(r"^[a-z]+(?:'[a-z]+)?$")
_CONTRACTION = re.compile(r"^[a-z]+(?:n't|'s|'re|'ve|'ll|'d|'m)$")

# High-count entries so acronyms and product names stay as typed.
_ALLOWLIST = (
    "apex",
    "nse",
    "nseindia",
    "ldap",
    "groq",
    "openai",
    "chatgpt",
    "gpt",
    "llm",
    "npm",
    "jwt",
    "oauth",
    "saml",
    "idam",
    "pptx",
    "docx",
    "xlsx",
    "kubernetes",
    "k8s",
    "postgres",
    "webhook",
    "frontend",
    "backend",
    "codebase",
    "middleware",
    "tooltip",
    "filename",
    "yaml",
    "yml",
    "jsx",
    "tsx",
    "csv",
    "sql",
    "json",
    "html",
    "css",
    "pdf",
    "regex",
    "api",
    "url",
    "uri",
    "ios",
    "ide",
    "ssh",
    "http",
    "https",
    "www",
    "cpu",
    "gpu",
    "xml",
    "sdk",
    "cli",
    "ajax",
    "smtp",
    "vpn",
    "dns",
    "dont",
    "wont",
    "cant",
    "im",
    "thats",
)

_lock = threading.Lock()
_sym: SymSpell | None = None


def warm_spellchecker() -> None:
    """Load the dictionary. Safe to call more than once."""
    _get_symspell()


def _get_symspell() -> SymSpell:
    global _sym
    if _sym is not None:
        return _sym
    with _lock:
        if _sym is not None:
            return _sym
        sym = SymSpell(max_dictionary_edit_distance=2, prefix_length=7)
        dictionary = resources.files("symspellpy").joinpath("frequency_dictionary_en_82_765.txt")
        loaded = sym.load_dictionary(str(dictionary), term_index=0, count_index=1)
        if not loaded:
            raise RuntimeError("SymSpell frequency dictionary failed to load")
        for word in _ALLOWLIST:
            sym.create_dictionary_entry(word, 1_000_000)
        _sym = sym
        return sym


def _score(distance: int, count: int, typed_len: int, suggestion_len: int) -> float:
    # A two-edit candidate has to be far more common than a one-edit fix.
    # Shortening the typed token (becau -> beau) is a weak signal.
    score = count / (100 ** max(distance - 1, 0))
    if suggestion_len < typed_len:
        score *= 0.01
    return score


def suggest_word(word: str) -> dict:
    """Return up to three suggestions and the one Space should accept.

    ``accept`` is null when the word is already known or the top two fixes
    are too close to choose automatically.
    """
    raw = (word or "").strip().lower()
    empty = {"suggestions": [], "accept": None}
    if not _WORD.match(raw) or len(raw) < 3 or len(raw) > 32:
        return empty
    if _CONTRACTION.match(raw):
        return empty

    hits = _get_symspell().lookup(raw, Verbosity.ALL, max_edit_distance=2)
    if any(item.distance == 0 and item.term == raw for item in hits):
        return empty

    ranked: list[tuple[float, int, int, str]] = []
    seen: set[str] = set()
    for item in hits:
        if item.distance < 1 or item.term == raw or item.term in seen:
            continue
        if len(item.term) < 3:
            continue
        seen.add(item.term)
        ranked.append((
            _score(item.distance, item.count, len(raw), len(item.term)),
            item.distance,
            item.count,
            item.term,
        ))

    if not ranked:
        return empty

    ranked.sort(key=lambda row: row[0], reverse=True)
    top_score = ranked[0][0]
    kept = [row for row in ranked if row[0] >= top_score / 12][:3]
    suggestions = [row[3] for row in kept]

    accept = None
    top_score, top_distance, top_count, top_term = kept[0]
    second_score = kept[1][0] if len(kept) > 1 else None
    margin = 3 if top_distance == 1 else 2
    clear = second_score is None or top_score >= second_score * margin
    if clear and top_distance == 1 and top_count >= 100_000:
        accept = top_term
    elif (
        clear
        and top_distance == 2
        and len(raw) >= 5
        and top_count >= 1_000_000
        and 0 < len(top_term) - len(raw) <= 2
    ):
        accept = top_term

    if accept and accept not in suggestions:
        suggestions = [accept, *suggestions][:3]

    return {"suggestions": suggestions, "accept": accept}
