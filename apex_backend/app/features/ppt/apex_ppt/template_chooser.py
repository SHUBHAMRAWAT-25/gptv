"""Deterministic template auto-choice. Returns (theme_id, reason) or (None, "")."""
import re
from .themes import all_theme_names

# Order matters: first match wins. Edit freely later.
_RULES = (
    (r"\b(mom|minutes of meeting|meeting|review|status|weekly|monthly|standup|sync)\b", "nse_corporate", "meeting review"),
    (r"\b(board|leadership|exec|cxo|director|governance|committee)\b",                  "nse_indigo", "board and leadership"),
    (r"\b(regulat|sebi|rbi|circular|compliance|audit|surveillance|clearing|inspection)\b", "nse_blue",     "regulatory and compliance"),
    (r"\b(strategy|proposal|roadmap|business case|plan|initiative)\b",                  "bcg_green", "strategy and proposals"),
    (r"\b(mckinsey|consulting)\b",                                                       "nse_blue", "consulting style"),
    (r"\b(bcg)\b",                                                                       "bcg_green", "consulting style"),
    (r"\b(bain)\b",                                                                      "bain_red", "editorial style"),
    (r"\b(pitch|demo day|startup|launch)\b",                                             "dark_neutral", "pitch style"),
    (r"\b(training|onboarding|overview|introduction|basics)\b",                          "nse_blue", "general audience"),
)

def choose_template(text: str):
    low = (text or "").lower()
    valid = set(all_theme_names())
    for pattern, theme, reason in _RULES:
        if theme in valid and re.search(pattern, low):
            return theme, reason
    return None, ""
