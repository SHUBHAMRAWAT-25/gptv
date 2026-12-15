"""POST /audit — receive minimal frontend audit events (user + feature)."""

from typing import Any, Dict

from fastapi import APIRouter, Request

from apex_backend.core.audit.audit_log import record_audit

router = APIRouter()


@router.post("/audit")
async def audit_event(request: Request):
    """Body: ``{ "login_id": str, "feature": str, "surface": "frontend" }``."""
    try:
        body: Dict[str, Any] = await request.json()
    except Exception:
        return {"ok": False, "error": "invalid json"}

    login_id = str(body.get("login_id") or body.get("user") or "anonymous").strip()
    feature = str(body.get("feature") or "unknown").strip()
    surface = str(body.get("surface") or "frontend").strip().lower()
    if surface not in ("frontend", "backend"):
        surface = "frontend"

    if not feature or feature == "unknown":
        return {"ok": False, "error": "feature required"}

    record_audit(login_id, surface, feature)
    return {"ok": True}
