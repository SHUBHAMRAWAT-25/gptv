"""Test endpoint to verify backend is running"""

from fastapi import APIRouter
from fastapi.responses import JSONResponse
import logging

router = APIRouter()
logger = logging.getLogger(__name__)

@router.get("/test", include_in_schema=False)
async def test_endpoint() -> JSONResponse:
    """Test endpoint to verify backend is running"""
    logger.info("Test endpoint called")
    return JSONResponse(
        content={
            "success": True,
            "message": "Backend is running",
            "timestamp": "2026-10-16 11:20:00"
        }
    )