"""POST /diff/compare — VSCode/Git-style text difference endpoint.

This module provides a REST API for comparing two texts and returning
a structured diff result suitable for side-by-side rendering in the frontend.
"""

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from apex_backend.core.logging.structured_logging import get_logger, request_id_var
from apex_backend.models import DiffRequest, DiffResponse
from apex_backend.services.diff_service import compute_diff, format_diff_for_frontend

logger = get_logger("apex.routes_diff")

router = APIRouter()


@router.post("/diff/compare")
async def diff_compare_endpoint(request: Request):
    """
    Compare two texts and return a VSCode/Git-style side-by-side diff.
    
    Request body:
        {
            "original": "original text content",
            "changed": "changed text content"
        }
    
    Response:
        {
            "success": true,
            "lines": [
                {
                    "line_type": "unchanged",
                    "original_text": "line 1",
                    "original_line_num": 1,
                    "changed_text": "line 1",
                    "changed_line_num": 1
                },
                {
                    "line_type": "added",
                    "changed_text": "new line",
                    "changed_line_num": 2
                },
                {
                    "line_type": "modified",
                    "original_text": "old code",
                    "original_line_num": 3,
                    "changed_text": "new code",
                    "changed_line_num": 3,
                    "original_segments": [{"text": "old", "status": "delete"}, ...],
                    "changed_segments": [{"text": "new", "status": "insert"}, ...]
                }
            ],
            "statistics": {
                "total_original": 10,
                "total_changed": 12,
                "added": 2,
                "removed": 1,
                "modified": 1,
                "unchanged": 9
            }
        }
    """
    req_id = request_id_var.get(None) or "-"
    
    # Parse request body
    try:
        body = await request.json()
    except Exception as exc:
        logger.warning(
            "[APEX diff] malformed JSON body",
            extra={"request_id": req_id, "error": str(exc)},
        )
        return JSONResponse(
            status_code=400,
            content={
                "success": False,
                "error_code": "INVALID_JSON",
                "message": "Request body must be valid JSON.",
                "request_id": req_id,
            },
        )
    
    # Validate request body is a dict
    if not isinstance(body, dict):
        logger.warning(
            "[APEX diff] request body is not a JSON object",
            extra={"request_id": req_id},
        )
        return JSONResponse(
            status_code=400,
            content={
                "success": False,
                "error_code": "INVALID_BODY",
                "message": "Request body must be a JSON object.",
                "request_id": req_id,
            },
        )
    
    # Parse and validate DiffRequest
    try:
        diff_request = DiffRequest(**body)
    except Exception as exc:
        logger.warning(
            "[APEX diff] validation error",
            extra={"request_id": req_id, "error": str(exc)},
        )
        return JSONResponse(
            status_code=422,
            content={
                "success": False,
                "error_code": "VALIDATION_ERROR",
                "message": "Invalid request format.",
                "request_id": req_id,
            },
        )
    
    logger.info(
        "[APEX diff] comparison request",
        extra={
            "request_id": req_id,
            "original_len": len(diff_request.original),
            "changed_len": len(diff_request.changed),
        },
    )
    
    try:
        # Compute the diff
        diff_result = compute_diff(diff_request.original, diff_request.changed)
        
        # Format for frontend
        response_data = format_diff_for_frontend(diff_result)
        
        return JSONResponse(
            content={
                "success": True,
                "lines": response_data["lines"],
                "statistics": response_data["statistics"],
            }
        )
        
    except Exception as exc:
        logger.error(
            "[APEX diff] comparison failed",
            extra={"request_id": req_id, "error": str(exc)},
            exc_info=True,
        )
        return JSONResponse(
            status_code=500,
            content={
                "success": False,
                "error_code": "INTERNAL_ERROR",
                "message": "An error occurred while computing the diff.",
                "request_id": req_id,
            },
        )


@router.get("/diff/health")
async def diff_health_check():
    """
    Health check endpoint for the diff service.
    
    Returns:
        {"status": "healthy", "service": "diff"}
    """
    return {"status": "healthy", "service": "diff"}