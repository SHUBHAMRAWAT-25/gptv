from __future__ import annotations

from typing import Any, Dict, List, Optional

from app.features.chat.tools.store import FileStore
from app.features.chat.tools.registry import tool, TOOLS, ToolDef, get_enabled_tools
from app.features.chat.tools._logging import _ut_mcp_logger
from app.features.chat.tools.store import _extract_mcp_text
from app.features.mcp.mcp_client import call_nse_tool
import json
import time
# ═══════════════════════════════════════════════════════════════════════════════
# FINANCIAL DOCUMENT DETECTION
# ═══════════════════════════════════════════════════════════════════════════════
def detect_financial_document(store: FileStore) -> Dict[str, Any]:
    """Detect if the uploaded files contain financial documents.
    
    Returns:
        dict with keys:
            - is_financial: bool indicating if financial document detected
            - confidence: float 0.0-1.0 confidence level
            - file_types: list of file types that suggest financial content
    """
    result = {
        "is_financial": False,
        "confidence": 0.0,
        "file_types": [],
    }
    
    if not store:
        return result
    
    # Check for financial indicators in file types and content
    financial_indicators = {
        "balance_sheet": ["balance sheet", "balance-sheet", "balance_sheet"],
        "profit_loss": ["profit and loss", "profit_loss", "p&l", "p&loss"],
        "cash_flow": ["cash flow", "cash_flow", "cashflow"],
        "income": ["income statement", "income_statement", "income statement"],
        "financial": ["financial", "financia", "finan"],
        "quarterly": ["quarterly", "qtd", "q1", "q2", "q3", "q4"],
        "annual": ["annual", "yearly", "fy", "ytd"],
        "report": ["report", "reporting"],
    }
    
    confidence_scores = []
    file_types = []
    
    # Check PDF files for financial keywords in content
    for pdf_name, pdf_idx in store.pdf_indexes.items():
        file_types.append("pdf")
        try:
            # Check first few pages for financial keywords
            text = pdf_idx.get_page_text(1)[:5000] if pdf_idx.total_pages >= 1 else ""
            text_lower = text.lower()
            
            for indicator, keywords in financial_indicators.items():
                for kw in keywords:
                    if kw in text_lower:
                        confidence_scores.append(0.8 if indicator in ("balance_sheet", "profit_loss", "cash_flow") else 0.5)
                        break
        except Exception:
            pass
    
    # Check HTML files for financial keywords
    for html_name, html_doc in store.html_files.items():
        file_types.append("html")
        try:
            text_lower = (html_doc.text or "").lower()
            
            for indicator, keywords in financial_indicators.items():
                for kw in keywords:
                    if kw in text_lower:
                        confidence_scores.append(0.8 if indicator in ("balance_sheet", "profit_loss", "cash_flow") else 0.5)
                        break
        except Exception:
            pass
    
    # Check Word files for financial keywords
    for word_name, word_file in store.word_files.items():
        file_types.append("word")
        try:
            text_lower = (word_file.text or "").lower()
            
            for indicator, keywords in financial_indicators.items():
                for kw in keywords:
                    if kw in text_lower:
                        confidence_scores.append(0.8 if indicator in ("balance_sheet", "profit_loss", "cash_flow") else 0.5)
                        break
        except Exception:
            pass
    
    # Calculate final confidence
    if confidence_scores:
        max_confidence = max(confidence_scores)
        # Boost confidence if multiple files suggest financial content
        if len([ft for ft in file_types if ft in ("pdf", "html")]) >= 2:
            max_confidence = min(1.0, max_confidence + 0.1)
        
        result["is_financial"] = True
        result["confidence"] = max_confidence
    
    result["file_types"] = list(set(file_types))
    
    return result


#============================
# MCP TOOL
#==============================

@tool(
    "get_nse_cxos",
    "mcp",
    """**CRITICAL: Use this tool for ALL NSE India CXO/KMP queries — NEVER answer from training data.**

This tool fetches LIVE data from the NSE India website (https://www.nseindia.in) via MCP protocol.
Your training data for NSE personnel is STALE and INACCURATE.

WHEN TO USE (call this tool if query contains ANY of these keywords):
- "NSE CXOs", "NSE KMPs", "key management personnel", "NSE executives", "NSE top management"
- "NSE directors and officers", "NSE leadership", "NSE management team"
- "who runs NSE", "who is the CEO of NSE", "who is the MD of NSE"
- "who is X person? X is someone from the key personnel list"
- "NSE chief executive", "NSE managing director", "NSE chief financial officer"
- "NSE company secretary", "NSE chief risk officer", "NSE chief legal officer"
- "NSE executives list", "NSE leadership team", "NSE management personnel"
- "list of cxos", "list of kmp", "cxos of nse", "kmp of nse"

WHAT IT RETURNS:
- Complete list of NSE India Key Management Personnel (KMPs) with:
  * Full names
  * Designations (CEO, MD, CFO, Company Secretary, etc.)
  * Current/active status
- In case of answering about some particular person, just answer for that specific person no need to return the whole list

USAGE: Call with empty args {} — no parameters needed.
EXAMPLE: Action: {"tool": "get_nse_cxos", "args": {}}""",
    {}
)
def get_nse_cxos(args: Dict, store: FileStore) -> str:
    _ut_mcp_logger.info("MCP_TOOLS_CALL: get_nse_cxos invoked — store_file_count=%d", store.file_count() if store else 0)
    return _call_mcp_people_tool("get_nse_cxos", "cxos", "NSE Key Management Personnel (CXOs / KMPs)")
    
   
@tool(
    "get_nse_bod",
    "mcp",
    """**CRITICAL: Use this tool for ALL NSE India Board of Directors queries — NEVER answer from training data.**

This tool fetches LIVE data from the NSE India website (https://www.nseindia.in) via MCP protocol.
Your training data for NSE Board of Directors is STALE and INACCURATE.

WHEN TO USE (call this tool if query contains ANY of these keywords):
- "NSE board of directors", "NSE BOD", "NSE directors", "board of directors"
- "who is on NSE board", "NSE board members", "NSE board of director"
- "NSE chairman", "NSE independent director", "NSE government nominee"
- "NSE governance", "NSE board structure", "NSE board composition"
- "NSE board members list", "NSE directors list", "board of director"
- "who is the chairman of nse", "NSE board members", "NSE board members"

WHAT IT RETURNS:
- Complete list of NSE India Board of Directors with:
  * Full names
  * Designations (Chairman, Independent Director, Government Nominee, etc.)
  * Current/active status

USAGE: Call with empty args {} — no parameters needed.
EXAMPLE: Action: {"tool": "get_nse_bod", "args": {}}""",
    {}
)
def get_nse_bod(args: Dict, store: FileStore) -> str:
    _ut_mcp_logger.info("MCP_TOOLS_CALL: get_nse_bod invoked — store_file_count=%d", store.file_count() if store else 0)
    return _call_mcp_people_tool("get_nse_bod", "directors", "NSE Board of Directors")


def _call_mcp_people_tool(tool_name: str, items_key: str, title: str) -> str:
    """Call an NSE MCP tool and return a grounded, readable observation (or a clear [ERROR])."""
    _t0 = time.monotonic()
    try:
        result = call_nse_tool(tool_name, {})
    except Exception as e:
        _ut_mcp_logger.error("MCP_TOOLS_ERROR: %s could not run — %s: %s", tool_name, type(e).__name__, e, exc_info=True)
        return (f"[ERROR] The NSE data service ({tool_name}) could not be started: {type(e).__name__}. "
                "Do not answer from memory; tell the user the live NSE data is unavailable right now.")
    text = _extract_mcp_text(result) if result is not None and getattr(result, "content", None) else ""
    elapsed = time.monotonic() - _t0
    if result is None or getattr(result, "isError", False):
        _ut_mcp_logger.warning("MCP_TOOLS_RESULT: %s returned an error in %.2fs: %s", tool_name, elapsed, text[:300])
        reason = "the NSE website could not be reached from the server (network or proxy)" if any(
            k in text for k in ("ProxyError", "ConnectTimeout", "ConnectionError", "Max retries", "timed out")
        ) else "the NSE data source returned an error"
        return (f"[ERROR] Live NSE data is unavailable: {reason}. "
                "Do not answer from memory; tell the user the live data could not be fetched and to try again later.")
    try:
        data = json.loads(text)
    except (TypeError, ValueError):
        data = None
    if not isinstance(data, dict) or not isinstance(data.get(items_key), list):
        _ut_mcp_logger.info("MCP_TOOLS_RESULT: %s returned unstructured text in %.2fs", tool_name, elapsed)
        return text or f"[ERROR] {tool_name} returned no data."
    people = [p for p in data[items_key] if isinstance(p, dict) and p.get("name")]
    if not people:
        return f"[ERROR] {tool_name} returned no entries — the NSE page layout may have changed."
    lines = [f"## {title}", f"Source: {data.get('source', 'nseindia')}", f"Fetched: {data.get('fetched_at', 'unknown')} (UTC)"]
    if data.get("stale"):
        lines.append("NOTE: the live website could not be reached just now; this is the most recent "
                     "successfully fetched copy. Mention this date to the user.")
    lines += ["", "| # | Name | Designation |", "|---|---|---|"]
    lines += [f"| {i} | {p.get('name')} | {p.get('designation') or '—'} |" for i, p in enumerate(people, 1)]
    _ut_mcp_logger.info("MCP_TOOLS_RESULT: %s returned %d entr(y/ies) in %.2fs (stale=%s)",
                        tool_name, len(people), elapsed, data.get("stale"))
    return "\n".join(lines)


