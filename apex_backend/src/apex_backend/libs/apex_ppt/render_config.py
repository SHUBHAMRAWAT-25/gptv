"""
Code-level controls for PPTX output — **no llm.env required**.

Edit this file in source control to enforce:
  - A fixed on-disk "base" .pptx (slide masters / theme package embedded in the file)
  - Optional: refuse to start from a blank `Presentation()` if the file is missing
  - Optional: ignore `APEX_PPT_BASE_TEMPLATE` / `PPT_BASE_TEMPLATE_PPTX` environment variables
  - Optional: always use one named **shape** theme (`apex_ppt.themes`) and ignore `deck.theme`

**Important:** The renderer still draws shapes (titles, cards, tables) with colors/fonts from
`Theme` in `themes.py`. Loading a base .pptx supplies *masters*; it does not automatically
replace those shape colors. To use **only** the PPTX for slide background, set
`PRESERVE_BASE_SLIDE_MASTERS` and the renderer will skip solid full-slide overlays when True
(see `renderer._set_background` usage).

**Typical "corporate base only" setup in code:**

    REQUIRE_BASE_TEMPLATE = True
    IGNORE_ENV_BASE_TEMPLATE = True
    BASE_TEMPLATE_PPTX = str(Path(__file__).resolve().parent.parent / "pptx_templates" / "base.pptx")
    LOCK_RENDER_THEME = "corporate_neutral"  # or another single theme; None = use deck.theme
    PRESERVE_BASE_SLIDE_MASTERS = True
"""

from __future__ import annotations

import os
from pathlib import Path

from apex_backend.libs.paths import pptx_templates_dir, repo_root

_CODING_ASSISTANT_DIR = repo_root()

# Path to a .pptx whose slide master(s) you want every export to use.
# Use None to *only* use env (see IGNORE_ENV_BASE_TEMPLATE) or fall back to blank.
# Check a real file like ``pptx_templates/base.pptx`` into the repo, or set an absolute path.
# None = blank canvas; every theme paints its own background (a base.pptx master
# would force the same background onto every theme chosen in the wizard).
# Old value: str(pptx_templates_dir() / "base.pptx")
BASE_TEMPLATE_PPTX: str | None = None

# If True, ``Presentation()`` is **never** used; missing file → ``FileNotFoundError`` at render time.
# Keep False in CI until ``base.pptx`` exists.
REQUIRE_BASE_TEMPLATE: bool = False

# If True, environment variables ``APEX_PPT_BASE_TEMPLATE`` and ``PPT_BASE_TEMPLATE_PPTX``
# are not read — only ``BASE_TEMPLATE_PPTX`` (and the requirement flags) apply.
IGNORE_ENV_BASE_TEMPLATE: bool = False

# If set to a valid ``themes.Theme`` name, ``deck.theme`` is ignored for rendering
# (stops LLM/planner/QA from switching mckinsey/BCG/etc. when you want one look).
# None = use ``deck.theme`` as today.

# Unlocked so the wizard's template / background choice takes effect.
# Old value: "nse_corporate"
LOCK_RENDER_THEME: str | None = None

# If True, do not draw the full-bleed solid slide rectangle that would hide the
# template's background graphic (e.g. corporate logo on the slide master).
# Only meaningful together with BASE_TEMPLATE_PPTX.
PRESERVE_BASE_SLIDE_MASTERS: bool = False

# When the slide master is visible, skip the tall left accent strip on the
# title slide so it does not paint over a logo in the corner.
SKIP_TITLE_SLIDE_ACCENT_BAR_WHEN_MASTER_VISIBLE: bool = True
