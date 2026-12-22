"""
apex_ppt — McKinsey/BCG/Bain-tier AI-powered PPTX generation pipeline.

Public entry point:
    from app.features.ppt.apex_ppt.pipeline import run_pipeline

The pipeline operates on a single session state and always mutates the
`active_deck`.  See `state.py` for the Base PPTX Rule contract.

Architectural stages (all in their own modules):
    1.  intent.py   — classify user message into one of 7 intents
    2.  context.py  — assemble grounded context (chunking + insight pre-pass)
    3.  profile.py  — classify audience / tone / depth / purpose
    4.  planner.py  — narrative plan (SCR arc, action titles, layout choice)
    5.  content.py  — per-slide content generation (parallel LLM calls)
    6.  state.py    — versioned DeckState manager (active_deck / source_upload)
    7.  renderer.py — python-pptx rendering for every layout type
    8.  qa.py       — post-generation QA: titles, depth, MECE, annotations

Prompts, schemas and themes live in dedicated modules for traceability.

NSE Integration:
    - nse_theme.py  — NSE-specific theme definitions
    - nse_config.py — NSE configuration helpers
    - nse_styling.py — NSE styling application helpers
"""

from .pipeline import run_pipeline
from . import nse_theme
from . import nse_config
from . import nse_styling

__all__ = ["run_pipeline", "nse_theme", "nse_config", "nse_styling"]
