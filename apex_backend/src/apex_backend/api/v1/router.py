from fastapi import APIRouter

from apex_backend.api.v1.endpoints.audit import router as audit_router
from apex_backend.api.v1.endpoints.chat import router as chat_router
from apex_backend.api.v1.endpoints.conversations import router as conversations_router
from apex_backend.api.v1.endpoints.diff import router as diff_router
from apex_backend.api.v1.endpoints.email import router as email_router
from apex_backend.api.v1.endpoints.feature_audit import router as feature_audit_router
from apex_backend.api.v1.endpoints.feedback import router as feedback_router
from apex_backend.api.v1.endpoints.health import router as health_router
from apex_backend.api.v1.endpoints.image_generation import router as image_generation_router
from apex_backend.api.v1.endpoints.mcp import router as mcp_router
from apex_backend.api.v1.endpoints.ppt_templates import router as ppt_templates_router
from apex_backend.api.v1.endpoints.test import router as test_router
from apex_backend.api.v1.endpoints.ticker import router as ticker_router
from apex_backend.api.v1.endpoints.tts import router as tts_router
from apex_backend.api.v1.endpoints.upload import router as upload_router

api_router = APIRouter()
api_router.include_router(audit_router)
api_router.include_router(chat_router)
api_router.include_router(conversations_router)
api_router.include_router(diff_router)
api_router.include_router(email_router)
api_router.include_router(feature_audit_router)
api_router.include_router(feedback_router)
api_router.include_router(health_router)
api_router.include_router(image_generation_router)
api_router.include_router(mcp_router)
api_router.include_router(ppt_templates_router)
api_router.include_router(test_router)
api_router.include_router(ticker_router)
api_router.include_router(tts_router)
api_router.include_router(upload_router)
