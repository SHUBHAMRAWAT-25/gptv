"""Routes for PPT Template Registry."""

from __future__ import annotations

import logging
from typing import Any, Dict, List

from fastapi import APIRouter
from starlette.responses import JSONResponse

from app.features.ppt.apex_ppt.themes import DEFAULT_THEME, SELECTABLE_THEMES, Theme, get_theme

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/ppt", tags=["ppt"])


def _theme_to_dict(t: Theme) -> Dict[str, Any]:
    return {
        "id": t.name,
        "label": t.label,
        "description": t.description,
        "category": t.category,
        "best_for": t.best_for,
        "dark": t.dark_mode,
        "is_default": t.name == DEFAULT_THEME,
        "palette": {
            "bg": t.bg_color,
            "title": t.title_color,
            "accent": t.accent_color,
            "secondary": t.secondary_accent,
            "body": t.body_color,
        },
        "fonts": {
            "title": t.title_font,
            "body": t.body_font,
        },
    }


@router.get("/templates")
async def get_templates():
    """Return selectable PPT templates ordered: default first, then nse, consulting, general, dark."""
    category_order = {"nse": 1, "consulting": 2, "general": 3, "dark": 4}
    themes = [get_theme(name) for name in SELECTABLE_THEMES]

    def sort_key(t: Theme):
        is_def = 0 if t.name == DEFAULT_THEME else 1
        cat_prio = category_order.get(t.category, 99)
        return (is_def, cat_prio, t.label)

    sorted_themes = sorted(themes, key=sort_key)
    payload = {
        "version": 1,
        "default": DEFAULT_THEME,
        "templates": [_theme_to_dict(t) for t in sorted_themes],
    }
    return JSONResponse(
        content=payload,
        headers={"Cache-Control": "private, max-age=300"},
    )
