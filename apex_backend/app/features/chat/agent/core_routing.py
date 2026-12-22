"""Agent query routing: file, NSE, connector and research detection, fuzzy matching, tool ranking.

Moved out of core.py unchanged; core.py re-imports every name here.
"""

import json
import os
import re
from typing import List, Dict, Optional, Any, Tuple
from app.features.chat.tools import FileStore


# ── Keywords that signal "this query needs tool access" ──────────────────────
FILE_TOOL_TRIGGERS = [
    # File-type mentions
    "pdf", "excel", "xlsx", "xls", "csv", "word", "docx", "html", "htm",
    "code", "python", "java", "typescript", "javascript", ".py", ".java",
    ".ts", ".js", ".json", ".xml", ".yaml", ".yml", ".sql", ".sh", ".md",
    ".log", ".env", ".cfg", ".ini",
    # Action words that imply file/tool usage
    "analyze", "analyse", "extract", "parse", "read", "summarize", "summarise",
    "scan", "review", "inspect", "audit", "convert", "export",
    "upload", "file", "document", "sheet", "table", "column", "row",
    "page", "chart", "graph", "image", "ocr",
    # Domain-specific
    "brlm", "shareholding", "financial statement", "risk factor",
    "litigation", "capital structure", "ipo", "drhp", "rhp",
    "code review", "test case", "uml", "class diagram",
    "api endpoint", "complexity", "dependency",
    # NOTE: NSE / MCP words ("nse", "ceo", "md", "management", …) are deliberately NOT here. These
    # are plain substring matches ("md" is inside "command"), so they pushed ordinary questions into
    # the slow tool loop; NSE questions are routed by is_mcp_query() — and not at all when the user
    # switched MCP connectors off.
]


def _levenshtein_distance(s1: str, s2: str) -> int:
    """Calculate the Levenshtein (edit) distance between two strings."""
    if len(s1) < len(s2):
        return _levenshtein_distance(s2, s1)
    if len(s2) == 0:
        return len(s1)

    previous_row = range(len(s2) + 1)
    for i, c1 in enumerate(s1):
        current_row = [i + 1]
        for j, c2 in enumerate(s2):
            insertions = previous_row[j + 1] + 1
            deletions = current_row[j] + 1
            substitutions = previous_row[j] + (c1 != c2)
            current_row.append(min(insertions, deletions, substitutions))
        previous_row = current_row
    return previous_row[-1]


def _fuzzy_match(query: str, keyword: str, threshold: float = 0.8) -> bool:
    """
    Check if a query fuzzy-matches a keyword using Levenshtein distance.

    Args:
        query: The user query (lowercase)
        keyword: The keyword to match against (lowercase)
        threshold: Similarity threshold (0.0 to 1.0)

    Returns:
        True if the query contains text similar to the keyword
    """
    query = query.lower()
    keyword = keyword.lower()

    # Exact match first
    if keyword in query:
        return True

    # For short keywords, use substring matching with tolerance
    if len(keyword) <= 4:
        # For very short keywords, require exact match or close substring
        for i in range(len(query) - len(keyword) + 1):
            substring = query[i:i + len(keyword)]
            distance = _levenshtein_distance(substring, keyword)
            if distance <= 1:  # Allow 1 edit
                return True
        return False

    # For longer keywords, check if query contains similar text
    # Split query into words and check each for similarity
    query_words = re.findall(r'\b\w+\b', query)
    keyword_words = re.findall(r'\b\w+\b', keyword)

    for i in range(len(query_words) - len(keyword_words) + 1):
        window = ' '.join(query_words[i:i + len(keyword_words)])
        distance = _levenshtein_distance(window, keyword)
        max_distance = max(1, int(len(keyword) * (1 - threshold)))
        if distance <= max_distance:
            return True

    return False


# ── Direct MCP path for clear NSE people questions ─────────────────────────────
# The ReAct loop can reach these tools too, but small / local models often fail the tool-call
# format and then answer from (stale) training data. For an unambiguous NSE board / management
# question we call the MCP tool ourselves and let the LLM answer only from what it returned.
_NSE_REF = re.compile(r"\b(?:nse|national\s+stock\s+exchange)\b", re.IGNORECASE)


_NSE_BOD_RE = re.compile(
    r"\b(?:board\s+of\s+directors?|board\s+members?|bods?|board|directors?|chair(?:man|person|woman)|"
    r"independent\s+directors?|public\s+interest\s+directors?|shareholder\s+directors?|nominee\s+directors?)\b",
    re.IGNORECASE,
)


_NSE_KMP_RE = re.compile(
    r"\b(?:cxos?|kmps?|key\s+(?:management|managerial)(?:\s+personnel)?|ceo|md|md\s*&\s*ceo|"
    r"managing\s+director|chief\s+\w+(?:\s+\w+)?\s+officer|cfo|coo|cro|cto|ciso|cio|"
    r"company\s+secretary|compliance\s+officer|leadership(?:\s+team)?|top\s+management|"
    r"management\s+team|senior\s+management|executives?|who\s+(?:runs|heads|leads))\b",
    re.IGNORECASE,
)


_FILE_REFERENCE_RE = re.compile(r"\b(?:this|the|attached|uploaded)\s+(?:file|document|pdf|excel|sheet|report)\b", re.I)


def detect_nse_mcp_tools(user_query: str) -> List[str]:
    """MCP tools that clearly answer this question (empty list when not an NSE people question)."""
    q = user_query or ""
    if not _NSE_REF.search(q) or _FILE_REFERENCE_RE.search(q):
        return []
    tools = []
    if _NSE_KMP_RE.search(q):
        tools.append("get_nse_cxos")
    # "managing director" is a KMP role; only add the board when the board itself is asked about
    if _NSE_BOD_RE.search(re.sub(r"managing\s+director", " ", q, flags=re.I)):
        tools.append("get_nse_bod")
    return tools


def _connector_groups(store: FileStore) -> Dict[str, List[Any]]:
    groups: Dict[str, List[Any]] = {}
    for td in (getattr(store, "remote_mcp_tools", None) or {}).values():
        meta = getattr(td, "connector", None)
        if meta:
            groups.setdefault(meta["slug"], []).append(td)
    return groups


def detect_connector_mention(user_query: str, store: FileStore) -> Optional[str]:
    """Slug of the connector the user addressed (``@slug`` / ``@name`` / its name), else None."""
    q = user_query or ""
    groups = _connector_groups(store)
    for slug, tds in groups.items():
        name = tds[0].connector["name"]
        pats = [rf"@{re.escape(slug)}\b", rf"@{re.escape(name)}\b"]
        if len(name) >= 4:
            pats.append(rf"(?<![\w@]){re.escape(name)}(?!\w)")
        if any(re.search(p, q, re.IGNORECASE) for p in pats):
            return slug
    return None


def _first_json_object(text: str) -> Optional[Dict[str, Any]]:
    s = text or ""
    for i, ch in enumerate(s):
        if ch == "{":
            try:
                obj, _ = json.JSONDecoder().raw_decode(s[i:])
                if isinstance(obj, dict):
                    return obj
            except ValueError:
                continue
    return None


def _coerce_args(args: Dict[str, Any], schema: Dict[str, Any]) -> Dict[str, Any]:
    props = (schema or {}).get("properties") or {}
    out: Dict[str, Any] = {}
    for k, v in (args or {}).items():
        if k not in props:
            continue
        typ = (props[k] or {}).get("type")
        try:
            if typ == "number" and isinstance(v, str):
                v = float(v)
            elif typ == "integer" and isinstance(v, (str, float)):
                v = int(float(v))
            elif typ == "boolean" and isinstance(v, str):
                v = v.strip().lower() in ("true", "yes", "1")
            elif typ == "string" and not isinstance(v, str):
                v = str(v)
        except (TypeError, ValueError):
            pass
        out[k] = v
    return out


_RANK_STOPWORDS = {
    "the", "and", "for", "with", "from", "that", "this", "what", "which", "who", "how", "are", "was", "can",
    "you", "your", "please", "about", "into", "using", "use", "tool", "tools", "show", "tell", "give", "get",
    "find", "need", "want", "some", "any", "all", "list", "hugging", "face",
}


# Upper bound on how much of a tool result is passed to the LLM that writes the answer. Large results
# (search listings, documents) make CPU / small models very slow without improving the answer.
MCP_GROUNDING_MAX_CHARS = int(os.environ.get("APEX_MCP_GROUNDING_MAX_CHARS", "4000"))


_SEARCH_ARG_NAMES = {"query", "q", "search", "search_query", "searchquery", "keywords", "keyword", "text",
                     "question", "prompt", "term", "terms"}


def _rank_words(text: str) -> set:
    out = set()
    for w in re.findall(r"[a-z0-9]+", (text or "").lower()):
        if len(w) > 2 and w not in _RANK_STOPWORDS:
            out.add(w[:-1] if w.endswith("s") and len(w) > 4 else w)  # crude singular
    return out


def _rank_tools(question: str, tds: List[Any]) -> List[Tuple[int, Any]]:
    """Tools ordered by word overlap with the question (tool-name words count triple)."""
    q = _rank_words(question)
    scored = []
    for i, td in enumerate(tds):
        name_w = _rank_words(td.connector["tool"].replace("_", " ").replace("-", " "))
        desc_w = _rank_words(td.description.split("] ", 1)[-1])
        scored.append((3 * len(q & name_w) + len(q & desc_w), -i, td))
    scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
    return [(s, td) for s, _, td in scored]


RESEARCH_TRIGGERS = [
    "detailed", "comprehensive", "research", "everything",
    "full analysis", "deep dive", "explain completely",
    "understand the pdf", "summarize the entire",
    "all methods", "complete review", "thorough",
    "explain everything", "full report",
]


def is_research_query(query: str) -> bool:
    """Heuristic only (tests / tooling). HTTP /chat does not auto-route on this — use explicit
    ``detailed`` or ``mode=research`` in :mod:`app.routes_chat`.

    FIX 2.2 — Raised threshold from ≥2 to ≥3 trigger words to avoid routing
    ordinary sentences like 'Give me a comprehensive, detailed analysis' into
    the heavyweight research pipeline. A minimum query length guard prevents
    very short queries from ever going through research mode.
    """
    q = query.lower()
    # Very short queries never need the research orchestrator
    if len(q.split()) < 8:
        return False
    matches = sum(1 for t in RESEARCH_TRIGGERS if t in q)
    return matches >= 3
