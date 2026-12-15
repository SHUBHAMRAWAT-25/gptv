"""
PPT Creator API router.

This module defines the FastAPI router for the PPT Creator feature,
with all routes under /api/v1/ppt/ and feature flag protection.
"""

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import HTTPBearer

from .config import get_ppt_settings
from .schemas import HealthResponse

router = APIRouter(prefix="/api/v1/ppt", tags=["PPT Creator"])

security = HTTPBearer()

@router.get("/health", response_model=HealthResponse)
async def health_check(
    settings=Depends(get_ppt_settings)
) -> HealthResponse:
    """
    Health check endpoint for PPT Creator.

    Returns feature status and version information.
    """
    if not settings.creator_enabled:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="PPT Creator feature is disabled"
        )

    return HealthResponse(
        enabled=True,
        version="1.0.0",
        status="healthy"
    )

@router.get("/meetings", response_model=list[str])
async def list_meetings(
    settings=Depends(get_ppt_settings)
) -> list[str]:
    """
    List available meeting types.

    Returns a list of meeting IDs (e.g., ['scot', 'arb', 'arcc']).
    """
    if not settings.creator_enabled:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="PPT Creator feature is disabled"
        )

    # In Phase 1, return empty list
    # Phase 2 will implement the registry
    return []