"""
Keyword (sparse) vectors for hybrid search, computed locally: no extra model to download.

Documents get BM25 term-frequency weights; Qdrant applies IDF itself (the sparse vector is
created with ``modifier=idf``), so together this scores like BM25. Queries get weight 1 per
unique term. Tokens are hashed to stable 31-bit ids (crc32), so no vocabulary is stored.

Circular references are expanded so "NSE/CD/78050", "CD78050", "CD 78050" and "78050" all
match each other.
"""

from __future__ import annotations

import re
import zlib
from collections import Counter
from typing import Dict, List, Tuple

_K1 = 1.2
_B = 0.75
_AVG_DOC_TOKENS = 180.0

_TOKEN_RE = re.compile(r"[a-z0-9]+(?:[./&-][a-z0-9]+)*")
_REF_RE = re.compile(r"\b(?:nse/)?([a-z&]{2,8})[/\s-]?(\d{4,6})\b")

_STOPWORDS = frozenset(
    """
    a an and are as at be been but by can could did do does for from had has have he her his
    how i if in into is it its me my no not of on or our please she should so such tell than
    that the their them then there these they this those to was we were what when where which
    while who whom why will with would you your about above after all also any because before
    being below between both during each few further here just more most other over own same
    some only very
    """.split()
)


def _hash(token: str) -> int:
    return zlib.crc32(token.encode("utf-8")) & 0x7FFFFFFF


def tokenize(text: str) -> List[str]:
    lower = (text or "").lower()
    tokens: List[str] = []
    for raw in _TOKEN_RE.findall(lower):
        parts = re.split(r"[./&-]", raw) if any(c in raw for c in "./&-") else []
        if raw not in _STOPWORDS and (len(raw) > 1 or raw.isdigit()):
            tokens.append(raw)
        for p in parts:
            if p and p != raw and p not in _STOPWORDS and (len(p) > 1 or p.isdigit()):
                tokens.append(p)
    for dept, num in _REF_RE.findall(lower):
        tokens.append(f"{dept}{num}")
        tokens.append(num)
    return tokens


def _merge(pairs: Dict[int, float]) -> Tuple[List[int], List[float]]:
    items = sorted(pairs.items())
    return [i for i, _ in items], [round(v, 6) for _, v in items]


def document_vector(text: str) -> Tuple[List[int], List[float]]:
    tokens = tokenize(text)
    if not tokens:
        return [], []
    counts = Counter(tokens)
    length_norm = _K1 * (1 - _B + _B * (len(tokens) / _AVG_DOC_TOKENS))
    weights: Dict[int, float] = {}
    for tok, tf in counts.items():
        idx = _hash(tok)
        weights[idx] = weights.get(idx, 0.0) + tf * (_K1 + 1) / (tf + length_norm)
    return _merge(weights)


def query_vector(text: str) -> Tuple[List[int], List[float]]:
    return _merge({_hash(t): 1.0 for t in set(tokenize(text))})
