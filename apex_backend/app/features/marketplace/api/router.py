"""Marketplace API routes for APEX Backend.

Handles:
- Browsing approved agents and skills
- Uploading new agents and skills (stored as pending requests)
- Managing admins (superadmin only)
- Approving/rejecting agent and skill requests
- Agent and skill reactions (likes/dislikes)
- Download tracking
"""

import logging


import json
import os
import re
import uuid
import traceback
import time  # Added for download ID generation
from datetime import datetime
from pathlib import Path
from typing import List, Optional, Dict, Any

# Import email notification utility using NSE Splitter API
from app.features.reports.email.splitter_email import send_email
from app.features.reports.email.email_env_loader import load_email_config, validate_email_config, get_email_config_summary

from fastapi import APIRouter, HTTPException, Query, UploadFile, File, Form, Depends, Body
from fastapi.responses import JSONResponse, Response, FileResponse
from sqlalchemy.orm import Session, joinedload
from sqlalchemy import text

from app.features.marketplace.database import (
    Agent,
    UserDownload,
    UserView,
    UserLike,
    Admin,
    AgentUpdateRequest,
    get_db,
    _is_oracle,
)

# Import file storage utilities
from app.features.marketplace.file_storage import (
    save_yaml_file,
    read_yaml_file,
    file_exists,
    get_agent_file_path,
)

# Import SQLAlchemy text for raw SQL queries
from sqlalchemy import text


# Import session_manager for session store initialization
from app.shared.session_manager import session_manager
from .routes_common import (  # noqa: F401  (moved; re-exported here)
    _logger,
    router,
    is_superadmin,
    is_admin,
    generate_slug,
)
from .skill_upload import (  # noqa: F401  (moved; re-exported here)
    upload_skill,
)
from .agents import (  # noqa: F401  (moved; re-exported here)
    get_user_role,
    get_agents_alias,
    get_agents,
    upload_agent,
    get_agent,
)
from .agent_requests import (  # noqa: F401  (moved; re-exported here)
    get_pending_requests,
    get_pending_requests_alias,
    approve_request_alias,
    reject_request_alias,
    approve_request,
    reject_request,
)
from .admins import (  # noqa: F401  (moved; re-exported here)
    get_admins,
    add_admin,
    delete_admin,
)
from .agent_updates import (  # noqa: F401  (moved; re-exported here)
    add_reaction,
    download_agent,
    request_agent_update,
    request_agent_update_multipart,
    get_admin_update_requests,
    approve_update_request_alias,
    reject_update_request_alias,
    approve_update_request,
    reject_update_request,
    download_pending_request_yaml,
)
from .skill_requests import (  # noqa: F401  (moved; re-exported here)
    get_pending_skill_requests,
    approve_skill_request,
    reject_skill_request,
    download_pending_skill_request_markdown,
)

# ===== Utility Functions =====


# ===== Skill Upload Endpoint =====


# ===== Admin Request Endpoints =====


# ===== Admin Management Endpoints =====


# ===== Reactions Endpoints =====


# ===== Download Endpoint =====


# ===== Agent Update Request Endpoints =====


# ===== Admin Download Endpoints =====


# ===== Skill Request Endpoints =====


# ===== Admin Download Endpoints for Skills =====


@router.get("/admin/update-requests/{request_id}/yaml")
async def download_update_request_yaml(
    request_id: int,
    login_id: str = Query(...),
    session_id: Optional[str] = Query(None),
    db: Session = Depends(get_db)
):
    """Download proposed YAML file for an update request (admin only)."""
    if not login_id or not is_admin(login_id, db):
        raise HTTPException(status_code=403, detail="Admin access required")

    # Get the update request
    update_req = db.query(AgentUpdateRequest).filter(
        AgentUpdateRequest.id == request_id
    ).first()
    if not update_req:
        raise HTTPException(status_code=404, detail="Update request not found")

    # Get filename from update request record
    filename = update_req.proposed_yaml_filename or f"update_{request_id}.yaml"

    # Check if file exists in physical storage
    if not file_exists(request_id, filename):
        raise HTTPException(status_code=404, detail="YAML file not found in storage")

    # Read the proposed YAML file content
    try:
        yaml_content = read_yaml_file(request_id, filename)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="YAML file not found")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to read YAML file: {str(e)}")

    # Return the YAML content as a file download
    return Response(
        content=yaml_content,
        media_type="application/x-yaml",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
        },
    )
