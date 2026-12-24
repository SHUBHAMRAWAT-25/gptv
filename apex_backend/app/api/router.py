"""The one list of API routers.

``include_routers(app)`` adds every router to the FastAPI app, in this order.
Order matters: FastAPI answers with the first route that matches. Most routers
are served twice, at the plain path and under ``/apex-backend``.

The episodic memory routes (``/memory/*``) are not here: they need the memory
manager, so ``main._lifespan`` adds them when the app starts.
"""

from __future__ import annotations

from fastapi import FastAPI

from app.features.marketplace import router as marketplace_router
from app.api.v1.endpoints.audit import router as audit_router
from app.features.chat.conversations import router as conversations_router
from app.features.diff.api import router as diff_router
from app.features.document_parser.api import router as document_parser_router
from app.features.reports.email_api import router as email_router
from app.api.v1.endpoints.feature_audit import router as feature_audit_router
from app.api.v1.endpoints.feedback import router as feedback_router
from app.api.v1.endpoints.generation import router as api_endpoints_router
from app.api.v1.endpoints.health import router as health_router
from app.features.image_generation.api import router as image_generation_router
from app.features.mcp.api import router as mcp_router
from app.features.ppt.api_templates import router as ppt_templates_router
from app.features.spell.api import router as spell_router
from app.api.v1.endpoints.test import router as test_router
from app.api.v1.endpoints.ticker import router as ticker_router
from app.features.tts.api import router as tts_router
from app.features.files.api import router as upload_router
from app.features.chat.endpoints import router as chat_router
from app.core.logging.structured_logging import get_logger

# PPT Creator feature (optional, feature-flagged)
try:
    from app.features.ppt.creator import ppt_router
    from app.features.ppt.creator.config import get_ppt_settings

    _PPT_CREATOR_AVAILABLE = True
except ImportError:
    ppt_router = None
    _PPT_CREATOR_AVAILABLE = False

# Diagram generator (optional, separate package)
try:
    from diagram_generator.routes import router as diagram_router

    _DIAGRAM_ROUTER_AVAILABLE = True
except ImportError:
    diagram_router = None
    _DIAGRAM_ROUTER_AVAILABLE = False

logger = get_logger("apex.main")


def include_routers(app: FastAPI) -> None:
    """Add every API router to ``app`` (same order and prefixes as before)."""
    app.include_router(health_router)
    app.include_router(upload_router)
    app.include_router(conversations_router)
    app.include_router(tts_router, prefix="/apex-backend")
    app.include_router(chat_router)
    app.include_router(audit_router)
    app.include_router(feedback_router)
    app.include_router(spell_router)
    app.include_router(email_router, prefix="/apex-backend")
    app.include_router(feature_audit_router, prefix="/apex-backend")
    app.include_router(test_router)
    app.include_router(ticker_router)
    app.include_router(api_endpoints_router)
    if _DIAGRAM_ROUTER_AVAILABLE and diagram_router:
        app.include_router(diagram_router, prefix="/diagram")
    # Text-difference tool at both root and /apex-backend
    app.include_router(diff_router)
    app.include_router(diff_router, prefix="/apex-backend")
    # Marketplace with /marketplace prefix, and without it for older frontend calls
    app.include_router(marketplace_router, prefix="/marketplace")
    app.include_router(marketplace_router)
    app.include_router(ppt_templates_router)
    app.include_router(ppt_templates_router, prefix="/apex-backend")
    # MCP connector status (tool list + data freshness) for the UI
    app.include_router(mcp_router)
    app.include_router(mcp_router, prefix="/apex-backend")
    app.include_router(image_generation_router)
    app.include_router(image_generation_router, prefix="/apex-backend")
    # Document Parser: proxy to the external OCR service (OCR_SERVICE_URL in llm.env)
    app.include_router(document_parser_router)
    app.include_router(document_parser_router, prefix="/apex-backend")

    # PPT Creator router (feature-flagged, additive)
    if _PPT_CREATOR_AVAILABLE and ppt_router:
        try:
            settings = get_ppt_settings()
            if settings.creator_enabled:
                app.include_router(ppt_router)
                logger.info("PPT Creator feature enabled and routes registered")
        except Exception as exc:
            logger.warning(
                "PPT Creator feature disabled due to configuration error: %s. "
                "Set PPT_CREATOR_ENABLED=false to suppress this warning.",
                exc,
            )

    # Knowledge Base router (feature-flagged: KNOWLEDGE_BASE_ENABLED, default off)
    try:
        from app.features.knowledge_base.config import get_knowledge_base_settings

        if get_knowledge_base_settings().enabled:
            from app.features.knowledge_base.router import router as knowledge_base_router

            app.include_router(knowledge_base_router)
            app.include_router(knowledge_base_router, prefix="/apex-backend")
            logger.info("Knowledge Base feature enabled and routes registered")
    except Exception as exc:
        logger.warning("Knowledge Base routes not registered: %s", exc)

    # Image Studio sign-in (feature-flagged: IMAGE_GEN_SSO_ENABLED, default off)
    try:
        from app.features.image_studio_sso import mount as mount_image_studio_sso

        if mount_image_studio_sso(app):
            logger.info("Image Studio sign-in enabled and routes registered")
    except Exception as exc:
        logger.warning("Image Studio sign-in routes not registered: %s", exc)
