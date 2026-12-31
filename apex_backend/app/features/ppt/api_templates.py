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
    """Return the selectable PPT templates in display order."""
    payload = {
        "version": 1,
        "default": DEFAULT_THEME,
        "templates": [_theme_to_dict(get_theme(name)) for name in SELECTABLE_THEMES],
    }
    return JSONResponse(
        content=payload,
        headers={"Cache-Control": "private, max-age=300"},
    )
