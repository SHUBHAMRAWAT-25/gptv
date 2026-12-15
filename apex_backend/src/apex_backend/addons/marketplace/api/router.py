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

_logger = logging.getLogger("apex.marketplace.routes")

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
from apex_backend.services.email.splitter_email import send_email
from apex_backend.services.email.email_env_loader import load_email_config, validate_email_config, get_email_config_summary

from fastapi import APIRouter, HTTPException, Query, UploadFile, File, Form, Depends, Body
from fastapi.responses import JSONResponse, Response, FileResponse
from sqlalchemy.orm import Session, joinedload
from sqlalchemy import text

from apex_backend.addons.marketplace.database import (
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
from apex_backend.addons.marketplace.file_storage import (
    save_yaml_file,
    read_yaml_file,
    file_exists,
    get_agent_file_path
)

# Import SQLAlchemy text for raw SQL queries
from sqlalchemy import text

router = APIRouter(tags=["marketplace"])

# Import session_manager for session store initialization
from apex_backend.infrastructure.session_manager import session_manager

# ===== Utility Functions =====

def is_superadmin(login_id: str, db: Session) -> bool:
    """Check if user is superadmin."""
    # Hardcoded superadmins for marketplace
    hardcoded_superadmins = {"smartavya_anangare", "mpuri"}

    if login_id in hardcoded_superadmins:
        return True

    admin = db.query(Admin).filter(
        Admin.username == login_id,
        Admin.is_superadmin == True,
        Admin.is_active == True
    ).first()
    return admin is not None

def is_admin(login_id: str, db: Session) -> bool:
    """Check if user is admin or superadmin."""
    # Hardcoded admins for marketplace
    hardcoded_admins = {"ptandel", "sandipc", "sakash","testuser"}

    if login_id in hardcoded_admins:
        return True

    admin = db.query(Admin).filter(
        Admin.username == login_id,
        Admin.is_active == True
    ).first()
    return admin is not None

def generate_slug(name: str) -> str:
    """Generate URL-safe slug from name."""
    slug = re.sub(r'[^a-z0-9]+', '-', name.lower()).strip('-')
    # Add UUID suffix to ensure uniqueness
    return f"{slug}-{uuid.uuid4().hex[:8]}"

# ===== Skill Upload Endpoint =====

@router.post("/skills/upload")
async def upload_skill(
    name: str = Form(...),
    description: str = Form(...),
    category: str = Form(...),
    tags: str = Form(""),
    markdown_file: UploadFile = File(...),
    login_id: str = Query(...),
    session_id: str = Query(...),
    db: Session = Depends(get_db)
):
    """Upload a new skill (creates pending skill)."""
    try:
        # Load email configuration from llm.env
        load_email_config("llm.env")

        if not login_id:
            raise HTTPException(status_code=400, detail="Missing loginId")

        # Initialize session store
        if login_id and session_id and session_manager:
            try:
                session_manager.get_or_create(login_id, session_id)
            except Exception as e:
                print(f"[MARKETPLACE] Session initialization error: {str(e)}")

        # Read Markdown file content
        markdown_content = await markdown_file.read()
        try:
            markdown_str = markdown_content.decode('utf-8')
        except UnicodeDecodeError:
            raise HTTPException(status_code=400, detail="Invalid Markdown file encoding")

        # Validate Markdown file size (max 1MB)
        if len(markdown_content) > 1024 * 1024:
            raise HTTPException(status_code=400, detail="Markdown file too large (max 1MB)")

        # Use login_id directly as user identifier (username)
        # The database schema supports both numeric IDs and usernames
        user_id = login_id

        # Create pending skill as an agent (with is_skill=True)
        # Note: Oracle requires yaml_content to be NOT NULL, so we use empty string
        # For Oracle, we need to generate the ID client-side since the table doesn't have IDENTITY column
        if _is_oracle:
            # Use timestamp-based ID for Oracle
            skill_id = int(time.time() * 1000)  # Millisecond timestamp as ID
        else:
            skill_id = None

        agent = Agent(
            id=skill_id,
            name=name,
            slug=generate_slug(name),
            description=description,
            category=category,
            tags=tags or "",
            yaml_content="",  # Empty string to satisfy Oracle NOT NULL constraint
            yaml_filename=markdown_file.filename or "skill.md",
            status="pending",
            submitted_by=user_id,
            submitted_at=datetime.utcnow(),
        )

        db.add(agent)
        try:
            # For Oracle with sequences, flush() should automatically retrieve the generated ID
            db.flush()

            # Set the SKILL column using raw SQL since it's not mapped in the SQLAlchemy model
            # This works for both Oracle and other databases
            db.execute(text("""
                UPDATE agents
                SET skill = 'skill'
                WHERE id = :agent_id
            """), {"agent_id": agent.id})

            db.commit()

        except Exception as e:
            db.rollback()
            raise HTTPException(status_code=500, detail=f"Database commit failed: {str(e)}")

        # Save Markdown content to physical storage
        try:
            save_yaml_file(
                agent_id=agent.id,
                filename=markdown_file.filename or "skill.md",
                file_content=markdown_content
            )
        except Exception as e:
            # Clean up database record if file save fails
            db.delete(agent)
            db.commit()
            raise HTTPException(status_code=500, detail=f"Failed to save Markdown file: {str(e)}")

        # Send email notification after successful upload using NSE Splitter API
        # Note: Email sending is non-blocking and won't fail the upload if it fails
        try:
            # Load and validate email configuration
            load_email_config("llm.env")
            email_config_summary = get_email_config_summary()

            # Log email configuration for debugging
            _logger.info(
                "Email notification configuration check",
                extra={
                    "skill_id": agent.id,
                    "login_id": login_id,
                    "recipients_count": email_config_summary.get("recipients_count", 0),
                    "recipients": email_config_summary.get("recipients", "NOT CONFIGURED"),
                    "splitter_default_from_set": email_config_summary.get("default_from_set", False),
                    "splitter_api_url": email_config_summary.get("api_url", "not set"),
                    "splitter_api_version": email_config_summary.get("api_version", "not set"),
                    "is_configured": email_config_summary.get("is_configured", False)
                }
            )

            recipients = email_config_summary.get("recipients", [])

            if recipients:
                # Create HTML email content
                html_content = f"""
                <!DOCTYPE html>
                <html>
                <head>
                    <meta charset="UTF-8">
                    <style>
                        body {{ font-family: Arial, sans-serif; line-height: 1.6; color: #000; }}
                        .container {{ max-width: 600px; margin: 0 auto; padding: 20px; }}
                        .header {{ padding: 20px; }}
                        .content {{ padding: 20px; }}
                        .info-table {{ width: 100%; border-collapse: collapse; margin: 20px 0; }}
                        .info-table th, .info-table td {{ border: 1px solid #000; padding: 12px; text-align: left; }}
                        .footer {{ text-align: center; padding: 15px; font-size: 12px; }}
                    </style>
                </head>
                <body>
                    <div class="container">
                        <div class="header">
                            <h1>New Skill Uploaded</h1>
                        </div>
                        <div class="content">
                            <p>A new skill has been uploaded to the APEX Marketplace and is pending review.</p>

                            <table class="info-table">
                                <tr>
                                    <th>User Information</th>
                                    <td><strong>{login_id}</strong></td>
                                </tr>
                                <tr>
                                    <th>Upload Timestamp</th>
                                    <td>{agent.submitted_at.strftime('%Y-%m-%d %H:%M:%S')} UTC</td>
                                </tr>
                                <tr>
                                    <th>Skill Details</th>
                                    <td><strong>{name}</strong></td>
                                </tr>
                                <tr>
                                    <th>Skill ID</th>
                                    <td>{agent.id}</td>
                                </tr>
                                <tr>
                                    <th>Upload Source</th>
                                    <td>Marketplace Web Interface</td>
                                </tr>
                                <tr>
                                    <th>Markdown Filename</th>
                                    <td>{markdown_file.filename or "skill.md"}</td>
                                </tr>
                                <tr>
                                    <th>Category</th>
                                    <td>{category}</td>
                                </tr>
                                <tr>
                                    <th>Tags</th>
                                    <td>{tags or "N/A"}</td>
                                </tr>
                                <tr>
                                    <th>Status</th>
                                    <td><strong>Pending Review</strong></td>
                                </tr>
                            </table>

                            <p><strong>Next Steps:</strong></p>
                            <ol>
                                <li>Review the uploaded skill in the Admin Panel</li>
                                <li>Test the skill functionality</li>
                                <li>Approve or reject the skill with appropriate remarks</li>
                            </ol>

                            <p><em>This is an automated notification from APEX Marketplace. Please do not reply directly to this email.</em></p>
                        </div>
                        <div class="footer">
                            &copy; 2026 APEX Marketplace. All rights reserved.<br>
                            System generated email - do not reply
                        </div>
                    </div>
                </body>
                </html>
                """

                # Send email to each recipient
                for recipient in recipients:
                    print(f"[MARKETPLACE_UPLOAD] Calling send_email for recipient: {recipient}")
                    print(f"[MARKETPLACE_UPLOAD] SPLITTER_API_URL: {os.environ.get('SPLITTER_API_URL', 'NOT SET')}")
                    print(f"[MARKETPLACE_UPLOAD] SPLITTER_DEFAULT_FROM: {os.environ.get('SPLITTER_DEFAULT_FROM', 'NOT SET')}")
                    result = await send_email(
                        to=recipient,
                        subject=f"[APEX Marketplace] New Skill Uploaded: {name}",
                        html_content=html_content,
                        from_email=os.environ.get("SPLITTER_DEFAULT_FROM")
                    )
                    if result["success"]:
                        _logger.info(
                            f"Skill upload notification email sent to {recipient}",
                            extra={
                                "skill_id": agent.id,
                                "login_id": login_id,
                                "recipient": recipient,
                                "transaction_id": result.get("transaction_id"),
                                "status_code": result.get("status_code")
                            }
                        )
                    else:
                        _logger.error(
                            f"Failed to send email notification to {recipient}: {result.get('error')}",
                            extra={
                                "skill_id": agent.id,
                                "login_id": login_id,
                                "recipient": recipient,
                                "error": result.get("error"),
                                "raw_response": result.get("raw_response"),
                                "status_code": result.get("status_code")
                            }
                        )
            else:
                _logger.warning(
                    "No email recipients configured for skill upload notifications",
                    extra={
                        "skill_id": agent.id,
                        "login_id": login_id,
                        "SPLITTER_EMAIL_RECIPIENTS": os.environ.get("SPLITTER_EMAIL_RECIPIENTS", "not set"),
                        "EMAIL_RECIPIENTS": os.environ.get("EMAIL_RECIPIENTS", "not set")
                    }
                )
        except Exception as email_error:
            # Log the error but don't fail the upload if email fails
            _logger.error(
                f"Failed to send email notification for skill upload: {email_error}",
                extra={
                    "skill_id": agent.id,
                    "login_id": login_id,
                    "error_type": type(email_error).__name__,
                    "error_details": str(email_error),
                    "traceback": traceback.format_exc()
                }
            )

        return JSONResponse(
            status_code=201,
            content={
                "message": "Skill uploaded successfully and is pending review",
                "request_id": agent.id,
                "skill_name": name,
                "status": "pending_review",
                "submitted_at": agent.submitted_at.isoformat()
            }
        )
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        print(f"Error uploading skill: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Failed to upload skill: {str(e)}")

@router.get("/user/role")
async def get_user_role(
    login_id: str = Query(...),
    session_id: Optional[str] = Query(None),
    db: Session = Depends(get_db)
):
    """Return the marketplace role for a given login_id.

    Checks the admins table and hardcoded admin list:
      - superadmin  → is_superadmin=True  in admins or hardcoded superadmin
      - admin       → is_active=True in admins (not superadmin) or hardcoded admin
      - user        → not in admins table at all and not hardcoded
    """
    if not login_id:
        return {"role": "user", "is_admin": False, "is_superadmin": False}

    # Check hardcoded admins first
    hardcoded_superadmins = {"smartavya_anangare", "mpuri"}
    hardcoded_admins = {"ptandel", "sandipc", "sakash"}

    if login_id in hardcoded_superadmins:
        return {
            "role": "superadmin",
            "is_admin": True,
            "is_superadmin": True,
        }

    if login_id in hardcoded_admins:
        return {
            "role": "admin",
            "is_admin": True,
            "is_superadmin": False,
        }

    # Try exact match first
    admin = db.query(Admin).filter(
        Admin.username == login_id,
        Admin.is_active == True
    ).first()

    # If not found, try case-insensitive match for Oracle compatibility
    if not admin:
        admin = db.query(Admin).filter(
            Admin.username.ilike(login_id),
            Admin.is_active == True
        ).first()

    if not admin:
        # User is not an admin - return user role
        # Note: This endpoint only checks admin status, not user authentication
        # User authentication should be handled by the session manager
        return {"role": "user", "is_admin": False, "is_superadmin": False}

    return {
        "role": "superadmin" if admin.is_superadmin else "admin",
        "is_admin": True,
        "is_superadmin": bool(admin.is_superadmin),
    }

# Alias route for backward compatibility with frontend (without /marketplace prefix)
@router.get("/agents-marketplace")
@router.get("/agents")
async def get_agents_alias(
    category: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    q: Optional[str] = Query(None),  # alias for search (frontend uses ?q=)
    login_id: Optional[str] = Query(None),
    session_id: Optional[str] = Query(None),
    page: Optional[int] = Query(1),
    limit: Optional[int] = Query(20),
    sort: Optional[str] = Query(None),
    order: Optional[str] = Query(None),
    db: Session = Depends(get_db)
):
    """Alias endpoint for /agents to support legacy frontend calls."""
    # Initialize session store if login_id and session_id are provided
    if login_id and session_id and session_manager:
        try:
            session_manager.get_or_create(login_id, session_id)
        except Exception as e:
            # Log the error but don't fail the request
            print(f"[MARKETPLACE] Session initialization error: {str(e)}")
            # Continue with the request even if session initialization fails

    # Get approved agents
    query = db.query(Agent).filter(Agent.status == "approved")

    # Add sorting support
    if sort:
        if sort == "approved_at":
            query = query.order_by(Agent.approved_at.desc() if order == "desc" else Agent.approved_at.asc())
        elif sort == "name":
            query = query.order_by(Agent.name.desc() if order == "desc" else Agent.name.asc())
        elif sort == "download_count":
            query = query.order_by(Agent.download_count.desc() if order == "desc" else Agent.download_count.asc())
        elif sort == "like_count":
            query = query.order_by(Agent.like_count.desc() if order == "desc" else Agent.like_count.asc())
        elif sort == "submitted_at":
            query = query.order_by(Agent.submitted_at.desc() if order == "desc" else Agent.submitted_at.asc())

    if category:
        query = query.filter(Agent.category == category)

    # Support both ?search= and ?q= (frontend uses ?q=)
    search_term = search or q
    if search_term:
        search_lower = search_term.lower()
        query = query.filter(
            (Agent.name.ilike(f"%{search_lower}%")) |
            (Agent.description.ilike(f"%{search_lower}%"))
        )

    # Get total count before pagination
    total = query.count()

    # Apply pagination
    if page is None or page < 1:
        page = 1
    if limit is None or limit < 1:
        limit = 20
    offset = (page - 1) * limit
    agents = query.offset(offset).limit(limit).all()

    # Get user identifier if login_id provided
    user_id = None
    if login_id:
        # Use login_id directly as user_id (string)
        # Note: This endpoint doesn't require user authentication from TBL_APEX_USER_MANAGEMENT
        user_id = login_id

    # UserLike table is not available in Oracle database, so user_reaction is always None
    # The Agent model has pre-aggregated like_count and dislike_count fields

    return {
        "agents": [
            {
                "id": a.id,
                "name": a.name,
                "slug": a.slug,
                "description": a.description,
                "category": a.category,
                "tags": a.tags.split(",") if a.tags else [],
                "yaml_version": a.yaml_version or "1.0.0",
                "status": a.status,
                # submitted_by is now an ID from TBL_APEX_USER_MANAGEMENT
                "submitted_by": a.submitted_by,
                "submitted_by_username": a.submitted_by,  # Placeholder - should query TBL_APEX_USER_MANAGEMENT
                "submitted_at": a.submitted_at.isoformat(),
                "download_count": a.download_count,
                "view_count": a.view_count,
                "like_count": a.like_count,
                "dislike_count": a.dislike_count,
                "user_reaction": None,  # UserLike table not available; use Agent.like_count/dislike_count instead
                "is_updated_agent": False,  # Add this field to match frontend expectations
            }
            for a in agents
        ],
        "total": total,
        "page": page,
        "limit": limit,
        "total_pages": (total + limit - 1) // limit if total > 0 else 1
    }

@router.get("/agents")
async def get_agents(
    category: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    q: Optional[str] = Query(None),  # alias for search (frontend uses ?q=)
    login_id: Optional[str] = Query(None),
    session_id: Optional[str] = Query(None),
    page: Optional[int] = Query(1),
    limit: Optional[int] = Query(20),
    db: Session = Depends(get_db)
):
    """Get approved agents list."""
    # Initialize session store if login_id and session_id are provided
    if login_id and session_id and session_manager:
        try:
            session_manager.get_or_create(login_id, session_id)
        except Exception as e:
            # Log the error but don't fail the request
            print(f"[MARKETPLACE] Session initialization error: {str(e)}")
            # Continue with the request even if session initialization fails

    # Get approved agents
    query = db.query(Agent).filter(Agent.status == "approved")

    if category:
        query = query.filter(Agent.category == category)

    # Support both ?search= and ?q= (frontend uses ?q=)
    search_term = search or q
    if search_term:
        search_lower = search_term.lower()
        query = query.filter(
            (Agent.name.ilike(f"%{search_lower}%")) |
            (Agent.description.ilike(f"%{search_lower}%"))
        )

    # Get total count before pagination
    total = query.count()

    # Apply pagination
    if page is None or page < 1:
        page = 1
    if limit is None or limit < 1:
        limit = 20
    offset = (page - 1) * limit
    agents = query.offset(offset).limit(limit).all()

    # Get user identifier if login_id provided
    user_id = None
    if login_id:
        # Use login_id directly as user_id (string)
        # Note: This endpoint doesn't require user authentication from TBL_APEX_USER_MANAGEMENT
        user_id = login_id

    # UserLike table is not available in Oracle database, so user_reaction is always None
    # The Agent model has pre-aggregated like_count and dislike_count fields

    return {
        "agents": [
            {
                "id": a.id,
                "name": a.name,
                "slug": a.slug,
                "description": a.description,
                "category": a.category,
                "tags": a.tags.split(",") if a.tags else [],
                "yaml_version": a.yaml_version or "1.0.0",
                "status": a.status,
                # submitted_by is now an ID from TBL_APEX_USER_MANAGEMENT
                "submitted_by": a.submitted_by,
                "submitted_by_username": a.submitted_by,  # Placeholder - should query TBL_APEX_USER_MANAGEMENT
                "submitted_at": a.submitted_at.isoformat(),
                "download_count": a.download_count,
                "view_count": a.view_count,
                "like_count": a.like_count,
                "dislike_count": a.dislike_count,
                "user_reaction": None,  # UserLike table not available; use Agent.like_count/dislike_count instead
                "is_updated_agent": False,  # Add this field to match frontend expectations
            }
            for a in agents
        ],
        "total": total,
        "page": page,
        "limit": limit,
        "total_pages": (total + limit - 1) // limit if total > 0 else 1
    }

# Alias route for backward compatibility with frontend (without /marketplace prefix)
@router.post("/agents/upload")
# Alias route for backward compatibility with frontend URL pattern (with /marketplace prefix)
@router.post("/agents-marketplace/upload")
async def upload_agent(
    name: str = Form(...),
    description: str = Form(...),
    category: str = Form(...),
    tags: str = Form(""),
    yaml_file: UploadFile = File(...),
    login_id: str = Query(...),
    session_id: str = Query(...),
    db: Session = Depends(get_db)
):
    """Upload a new agent (creates pending agent)."""
    try:
        # Load email configuration from llm.env
        load_email_config("llm.env")

        if not login_id:
            raise HTTPException(status_code=400, detail="Missing loginId")

        # Initialize session store
        if login_id and session_id and session_manager:
            try:
                session_manager.get_or_create(login_id, session_id)
            except Exception as e:
                print(f"[MARKETPLACE] Session initialization error: {str(e)}")

        # Read YAML file content
        yaml_content = await yaml_file.read()
        try:
            yaml_str = yaml_content.decode('utf-8')
        except UnicodeDecodeError:
            raise HTTPException(status_code=400, detail="Invalid YAML file encoding")

        # Validate YAML file size (max 1MB)
        if len(yaml_content) > 1024 * 1024:
            raise HTTPException(status_code=400, detail="YAML file too large (max 1MB)")

        # Use login_id directly as user identifier (username)
        # The database schema supports both numeric IDs and usernames
        user_id = login_id

        # Create pending agent (with empty yaml_content - will be stored in physical file)
        # Note: Oracle requires yaml_content to be NOT NULL, so we use empty string
        # For Oracle, we need to generate the ID client-side since the table doesn't have IDENTITY column
        if _is_oracle:
            # Use timestamp-based ID for Oracle
            agent_id = int(time.time() * 1000)  # Millisecond timestamp as ID
        else:
            agent_id = None

        agent = Agent(
            id=agent_id,
            name=name,
            slug=generate_slug(name),
            description=description,
            category=category,
            tags=tags or "",
            yaml_content="",  # Empty string to satisfy Oracle NOT NULL constraint
            yaml_filename=yaml_file.filename or "agent.yaml",
            status="pending",
            submitted_by=user_id,
            submitted_at=datetime.utcnow(),
        )

        db.add(agent)
        try:
            # For Oracle with sequences, flush() should automatically retrieve the generated ID
            db.flush()
            db.commit()

        except Exception as e:
            db.rollback()
            raise HTTPException(status_code=500, detail=f"Database commit failed: {str(e)}")

        # Save YAML content to physical storage
        try:
            save_yaml_file(
                agent_id=agent.id,
                filename=yaml_file.filename or "agent.yaml",
                file_content=yaml_content
            )
        except Exception as e:
            # Clean up database record if file save fails
            db.delete(agent)
            db.commit()
            raise HTTPException(status_code=500, detail=f"Failed to save YAML file: {str(e)}")

        # Send email notification after successful upload using NSE Splitter API
        # Note: Email sending is non-blocking and won't fail the upload if it fails
        try:
            # Load and validate email configuration
            load_email_config("llm.env")
            email_config_summary = get_email_config_summary()

            # Log email configuration for debugging
            _logger.info(
                "Email notification configuration check",
                extra={
                    "agent_id": agent.id,
                    "login_id": login_id,
                    "recipients_count": email_config_summary.get("recipients_count", 0),
                    "recipients": email_config_summary.get("recipients", "NOT CONFIGURED"),
                    "splitter_default_from_set": email_config_summary.get("default_from_set", False),
                    "splitter_api_url": email_config_summary.get("api_url", "not set"),
                    "splitter_api_version": email_config_summary.get("api_version", "not set"),
                    "is_configured": email_config_summary.get("is_configured", False)
                }
            )

            recipients = email_config_summary.get("recipients", [])

            if recipients:
                # Create HTML email content
                html_content = f"""
                <!DOCTYPE html>
                <html>
                <head>
                    <meta charset="UTF-8">
                    <style>
                        body {{ font-family: Arial, sans-serif; line-height: 1.6; color: #000; }}
                        .container {{ max-width: 600px; margin: 0 auto; padding: 20px; }}
                        .header {{ padding: 20px; }}
                        .content {{ padding: 20px; }}
                        .info-table {{ width: 100%; border-collapse: collapse; margin: 20px 0; }}
                        .info-table th, .info-table td {{ border: 1px solid #000; padding: 12px; text-align: left; }}
                        .footer {{ text-align: center; padding: 15px; font-size: 12px; }}
                    </style>
                </head>
                <body>
                    <div class="container">
                        <div class="header">
                            <h1>New Agent Uploaded</h1>
                        </div>
                        <div class="content">
                            <p>A new agent has been uploaded to the APEX Marketplace and is pending review.</p>

                            <table class="info-table">
                                <tr>
                                    <th>User Information</th>
                                    <td><strong>{login_id}</strong></td>
                                </tr>
                                <tr>
                                    <th>Upload Timestamp</th>
                                    <td>{agent.submitted_at.strftime('%Y-%m-%d %H:%M:%S')} UTC</td>
                                </tr>
                                <tr>
                                    <th>Agent Details</th>
                                    <td><strong>{name}</strong></td>
                                </tr>
                                <tr>
                                    <th>Agent ID</th>
                                    <td>{agent.id}</td>
                                </tr>
                                <tr>
                                    <th>Upload Source</th>
                                    <td>Marketplace Web Interface</td>
                                </tr>
                                <tr>
                                    <th>YAML Filename</th>
                                    <td>{yaml_file.filename or "agent.yaml"}</td>
                                </tr>
                                <tr>
                                    <th>Category</th>
                                    <td>{category}</td>
                                </tr>
                                <tr>
                                    <th>Tags</th>
                                    <td>{tags or "N/A"}</td>
                                </tr>
                                <tr>
                                    <th>Status</th>
                                    <td><strong>Pending Review</strong></td>
                                </tr>
                            </table>

                            <p><strong>Next Steps:</strong></p>
                            <ol>
                                <li>Review the uploaded agent in the Admin Panel</li>
                                <li>Test the agent functionality</li>
                                <li>Approve or reject the agent with appropriate remarks</li>
                            </ol>

                            <p><em>This is an automated notification from APEX Marketplace. Please do not reply directly to this email.</em></p>
                        </div>
                        <div class="footer">
                            &copy; 2026 APEX Marketplace. All rights reserved.<br>
                            System generated email - do not reply
                        </div>
                    </div>
                </body>
                </html>
                """

                # Send email to each recipient
                for recipient in recipients:
                    print(f"[MARKETPLACE_UPLOAD] Calling send_email for recipient: {recipient}")
                    print(f"[MARKETPLACE_UPLOAD] SPLITTER_API_URL: {os.environ.get('SPLITTER_API_URL', 'NOT SET')}")
                    print(f"[MARKETPLACE_UPLOAD] SPLITTER_DEFAULT_FROM: {os.environ.get('SPLITTER_DEFAULT_FROM', 'NOT SET')}")
                    result = await send_email(
                        to=recipient,
                        subject=f"[APEX Marketplace] New Agent Uploaded: {name}",
                        html_content=html_content,
                        from_email=os.environ.get("SPLITTER_DEFAULT_FROM")
                    )
                    if result["success"]:
                        _logger.info(
                            f"Agent upload notification email sent to {recipient}",
                            extra={
                                "agent_id": agent.id,
                                "login_id": login_id,
                                "recipient": recipient,
                                "transaction_id": result.get("transaction_id"),
                                "status_code": result.get("status_code")
                            }
                        )
                    else:
                        _logger.error(
                            f"Failed to send email notification to {recipient}: {result.get('error')}",
                            extra={
                                "agent_id": agent.id,
                                "login_id": login_id,
                                "recipient": recipient,
                                "error": result.get("error"),
                                "raw_response": result.get("raw_response"),
                                "status_code": result.get("status_code")
                            }
                        )
            else:
                _logger.warning(
                    "No email recipients configured for agent upload notifications",
                    extra={
                        "agent_id": agent.id,
                        "login_id": login_id,
                        "SPLITTER_EMAIL_RECIPIENTS": os.environ.get("SPLITTER_EMAIL_RECIPIENTS", "not set"),
                        "EMAIL_RECIPIENTS": os.environ.get("EMAIL_RECIPIENTS", "not set")
                    }
                )
        except Exception as email_error:
            # Log the error but don't fail the upload if email fails
            _logger.error(
                f"Failed to send email notification for agent upload: {email_error}",
                extra={
                    "agent_id": agent.id,
                    "login_id": login_id,
                    "error_type": type(email_error).__name__,
                    "error_details": str(email_error),
                    "traceback": traceback.format_exc()
                }
            )

        return JSONResponse(
            status_code=201,
            content={
                "message": "Agent uploaded successfully and is pending review",
                "request_id": agent.id,
                "agent_name": name,
                "status": "pending_review",
                "submitted_at": agent.submitted_at.isoformat()
            }
        )
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        print(f"Error uploading agent: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Failed to upload agent: {str(e)}")

@router.get("/agents/{agent_id}")
async def get_agent(
    agent_id: int,
    db: Session = Depends(get_db)
):
    """Get agent details."""
    agent = db.query(Agent).filter(Agent.id == agent_id).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")

    return {
        "id": agent.id,
        "name": agent.name,
        "slug": agent.slug,
        "description": agent.description,
        "category": agent.category,
        "tags": agent.tags.split(",") if agent.tags else [],
        "status": agent.status,
        "submitted_by": agent.submitted_by,  # ID from TBL_APEX_USER_MANAGEMENT
        "submitted_by_username": agent.submitted_by,  # Placeholder - should query TBL_APEX_USER_MANAGEMENT
        "submitted_at": agent.submitted_at.isoformat(),
        "download_count": agent.download_count,
        "view_count": agent.view_count,
        "like_count": agent.like_count,
        "dislike_count": agent.dislike_count,
    }

# ===== Admin Request Endpoints =====

@router.get("/admin/requests")
async def get_pending_requests(
    login_id: str = Query(...),
    session_id: str = Query(...),
    db: Session = Depends(get_db)
):
    """Get pending agent requests (admin only)."""
    if not login_id or not is_admin(login_id, db):
        raise HTTPException(status_code=403, detail="Admin access required")

    # Initialize session store
    if login_id and session_id and session_manager:
        try:
            session_manager.get_or_create(login_id, session_id)
        except Exception as e:
            print(f"[MARKETPLACE] Session initialization error: {str(e)}")

    # Get pending agents
    pending = db.query(Agent).filter(Agent.status == "pending").all()

    return {
        "requests": [
            {
                "id": a.id,
                "agent_name": a.name,
                "description": a.description,
                "category": a.category,
                "tags": a.tags.split(",") if a.tags else [],
                "yaml_version": a.yaml_version or "1.0.0",
                "yaml_filename": a.yaml_filename,
                # Return indicator that file exists in physical storage
                "yaml_content": "FILE_STORED_IN_PHYSICAL_STORAGE",
                "yaml_file_exists": file_exists(a.id, a.yaml_filename),
                "submitted_by": a.submitted_by,  # ID from TBL_APEX_USER_MANAGEMENT
                "submitted_by_username": a.submitted_by,  # Placeholder - should query TBL_APEX_USER_MANAGEMENT
                "submitted_at": a.submitted_at.isoformat(),
                "status": a.status,
            }
            for a in pending
        ]
    }

# Alias route for backward compatibility with frontend URL pattern (without /marketplace prefix)
@router.get("/agents-marketplace/admin/requests")
async def get_pending_requests_alias(
    login_id: str = Query(...),
    session_id: str = Query(...),
    db: Session = Depends(get_db)
):
    """Alias endpoint for /admin/requests to support legacy frontend calls."""
    return await get_pending_requests(login_id=login_id, session_id=session_id, db=db)

# Alias routes for backward compatibility with frontend URL pattern (without /marketplace prefix)
@router.post("/agents-marketplace/admin/requests/{request_id}/approve")
async def approve_request_alias(
    request_id: int,
    body: dict = Body(...),
    db: Session = Depends(get_db)
):
    """Alias endpoint for /admin/requests/{request_id}/approve to support legacy frontend calls."""
    return await approve_request(request_id=request_id, body=body, db=db)

@router.post("/agents-marketplace/admin/requests/{request_id}/reject")
async def reject_request_alias(
    request_id: int,
    body: dict = Body(...),
    db: Session = Depends(get_db)
):
    """Alias endpoint for /admin/requests/{request_id}/reject to support legacy frontend calls."""
    return await reject_request(request_id=request_id, body=body, db=db)

@router.post("/admin/requests/{request_id}/approve")
async def approve_request(
    request_id: int,
    body: dict = Body(...),
    db: Session = Depends(get_db)
):
    """Approve a pending request (admin only)."""
    # Support both camelCase and snake_case
    login_id = body.get("login_id") or body.get("loginId")
    session_id = body.get("session_id") or body.get("sessionId")
    review_notes = body.get("review_notes", "")

    if not login_id or not is_admin(login_id, db):
        raise HTTPException(status_code=403, detail="Admin access required")

    agent = db.query(Agent).filter(Agent.id == request_id).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")

    if agent.status != "pending":
        raise HTTPException(status_code=400, detail="Agent is not in pending status")

    # Validate review_notes is provided
    if not review_notes or not review_notes.strip():
        raise HTTPException(status_code=400, detail="Remark is required for approval")

    # Admin has the option to override the YAML filename and version
    if body.get("yaml_filename"):
        agent.yaml_filename = body.get("yaml_filename")
    if body.get("yaml_version"):
        agent.yaml_version = body.get("yaml_version")

    # Update agent status - approved_by now stores admin username (string)
    agent.status = "approved"
    agent.approved_by = login_id  # Store admin username instead of user ID
    agent.approved_at = datetime.utcnow()
    agent.review_notes = review_notes  # Store the remark in review_notes column

    # Explicitly flush to ensure changes are written to database
    db.flush()

    # Debug: Log the values before commit
    _logger.info(f"[approve_request] Setting review_notes to: '{review_notes}' for agent {agent.id}")
    _logger.info(f"[approve_request] Agent object before commit: status={agent.status}, review_notes={agent.review_notes}")

    db.commit()

    # Debug: Refresh and check after commit
    db.refresh(agent)
    _logger.info(f"[approve_request] Agent object after commit: review_notes={agent.review_notes}")

    # Send email notification to the agent submitter and approver
    try:
        load_email_config("llm.env")
        email_config_summary = get_email_config_summary()

        _logger.info(
            "Email notification configuration check for approval",
            extra={
                "agent_id": agent.id,
                "submitted_by": agent.submitted_by,
                "approved_by": agent.approved_by,
                "recipients_count": email_config_summary.get("recipients_count", 0),
                "recipients": email_config_summary.get("recipients", "NOT CONFIGURED"),
                "is_configured": email_config_summary.get("is_configured", False)
            }
        )

        # Get base recipients from environment variable
        base_recipients = email_config_summary.get("recipients", [])

        # Get uploader's email from TBL_APEX_USER_MANAGEMENT
        uploader_email = None
        if agent.submitted_by:
            try:
                # Query TBL_APEX_USER_MANAGEMENT to get the uploader's email
                result = db.execute(text("""
                    SELECT email FROM TBL_APEX_USER_MANAGEMENT
                    WHERE AUM_USERID = :user_id
                """), {"user_id": agent.submitted_by})
                row = result.fetchone()
                if row and row[0]:
                    uploader_email = row[0]
                    _logger.info(f"Found uploader email: {uploader_email} for user {agent.submitted_by}")
            except Exception as e:
                _logger.warning(f"Failed to get uploader email for user {agent.submitted_by}: {e}")

        # Get approver's email from TBL_APEX_USER_MANAGEMENT
        approver_email = None
        if agent.approved_by:
            try:
                # Query TBL_APEX_USER_MANAGEMENT to get the approver's email
                result = db.execute(text("""
                    SELECT email FROM TBL_APEX_USER_MANAGEMENT
                    WHERE AUM_USERID = :user_id
                """), {"user_id": agent.approved_by})
                row = result.fetchone()
                if row and row[0]:
                    approver_email = row[0]
                    _logger.info(f"Found approver email: {approver_email} for user {agent.approved_by}")
            except Exception as e:
                _logger.warning(f"Failed to get approver email for user {agent.approved_by}: {e}")

        # Combine all recipients: base recipients + uploader + approver
        all_recipients = list(set(base_recipients))
        if uploader_email:
            all_recipients.append(uploader_email)
        if approver_email and approver_email != uploader_email:
            all_recipients.append(approver_email)

        _logger.info(f"Total recipients for approval email: {all_recipients}")

        if all_recipients:
            # Create HTML email content for approval
            html_content = f"""
            <!DOCTYPE html>
            <html>
            <head>
                <meta charset="UTF-8">
                <style>
                    body {{ font-family: Arial, sans-serif; line-height: 1.6; color: #000; }}
                    .container {{ max-width: 600px; margin: 0 auto; padding: 20px; }}
                    .header {{ padding: 20px; }}
                    .content {{ padding: 20px; }}
                    .info-table {{ width: 100%; border-collapse: collapse; margin: 20px 0; }}
                    .info-table th, .info-table td {{ border: 1px solid #000; padding: 12px; text-align: left; }}
                    .footer {{ text-align: center; padding: 15px; font-size: 12px; }}
                </style>
            </head>
            <body>
                <div class="container">
                    <div class="header">
                        <h1>Agent Approved Successfully!</h1>
                    </div>
                    <div class="content">
                        <p>Congratulations! Your agent has been approved and is now available in the APEX Marketplace.</p>

                        <table class="info-table">
                            <tr>
                                <th>Agent Details</th>
                                <td><strong>{agent.name}</strong></td>
                            </tr>
                            <tr>
                                <th>Agent ID</th>
                                <td>{agent.id}</td>
                            </tr>
                            <tr>
                                <th>Category</th>
                                <td>{agent.category}</td>
                            </tr>
                            <tr>
                                <th>Submitted By</th>
                                <td>{agent.submitted_by}</td>
                            </tr>
                            <tr>
                                <th>Submitted At</th>
                                <td>{agent.submitted_at.strftime('%Y-%m-%d %H:%M:%S')} UTC</td>
                            </tr>
                            <tr>
                                <th>Approved By</th>
                                <td>{login_id}</td>
                            </tr>
                            <tr>
                                <th>Approved At</th>
                                <td>{agent.approved_at.strftime('%Y-%m-%d %H:%M:%S')} UTC</td>
                            </tr>
                            <tr>
                                <th>Status</th>
                                <td>Approved</td>
                            </tr>
                        </table>

                        <div style="padding: 15px; margin: 20px 0;">
                            <h3 style="margin-top: 0;">Review Remarks:</h3>
                            <p style="margin: 0; white-space: pre-wrap;">{review_notes}</p>
                        </div>

                        <p><strong>Your agent is now live and available for download!</strong></p>
                        <p><em>This is an automated notification from APEX Marketplace. Please do not reply directly to this email.</em></p>
                    </div>
                    <div class="footer">
                        &copy; 2026 APEX Marketplace. All rights reserved.<br>
                        System generated email - do not reply
                    </div>
                </div>
            </body>
            </html>
            """

            # Send email to each recipient
            for recipient in all_recipients:
                print(f"[MARKETPLACE_APPROVE] Calling send_email for recipient: {recipient}")
                result = await send_email(
                    to=recipient,
                    subject=f"[APEX Marketplace] Agent Approved: {agent.name}",
                    html_content=html_content,
                    from_email=os.environ.get("SPLITTER_DEFAULT_FROM")
                )
                if result["success"]:
                    _logger.info(
                        f"Agent approval notification email sent to {recipient}",
                        extra={
                            "agent_id": agent.id,
                            "submitted_by": agent.submitted_by,
                            "recipient": recipient,
                            "transaction_id": result.get("transaction_id"),
                            "status_code": result.get("status_code")
                        }
                    )
                else:
                    _logger.error(
                        f"Failed to send email notification to {recipient}: {result.get('error')}",
                        extra={
                            "agent_id": agent.id,
                            "submitted_by": agent.submitted_by,
                            "recipient": recipient,
                            "error": result.get("error"),
                            "raw_response": result.get("raw_response"),
                            "status_code": result.get("status_code")
                        }
                    )
        else:
            _logger.warning(
                "No email recipients configured for agent approval notifications",
                extra={
                    "agent_id": agent.id,
                    "submitted_by": agent.submitted_by,
                    "SPLITTER_EMAIL_RECIPIENTS": os.environ.get("SPLITTER_EMAIL_RECIPIENTS", "not set")
                }
            )
    except Exception as email_error:
        # Log the error but don't fail the approval if email fails
        _logger.error(
            f"Failed to send email notification for agent approval: {email_error}",
            extra={
                "agent_id": agent.id,
                "submitted_by": agent.submitted_by,
                "error_type": type(email_error).__name__,
                "error_details": str(email_error),
                "traceback": traceback.format_exc()
            }
        )

    return {"message": "Request approved successfully", "agent_id": agent.id}

@router.post("/admin/requests/{request_id}/reject")
async def reject_request(
    request_id: int,
    body: dict = Body(...),
    db: Session = Depends(get_db)
):
    """Reject a pending request (admin only)."""
    # Support both camelCase and snake_case
    login_id = body.get("login_id") or body.get("loginId")
    session_id = body.get("session_id") or body.get("sessionId")
    review_notes = body.get("review_notes", "")

    if not login_id or not is_admin(login_id, db):
        raise HTTPException(status_code=403, detail="Admin access required")

    agent = db.query(Agent).filter(Agent.id == request_id).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")

    if agent.status not in ["pending", "approved"]:
        raise HTTPException(status_code=400, detail="Agent cannot be rejected")

    # Validate review_notes is provided
    if not review_notes or not review_notes.strip():
        raise HTTPException(status_code=400, detail="Remark is required for rejection")

    # Update agent status - rejected_by now stores admin username (string)
    agent.status = "rejected"
    agent.rejected_by = login_id  # Store admin username instead of user ID
    agent.rejected_at = datetime.utcnow()
    agent.review_notes = review_notes

    # Explicitly flush to ensure changes are written to database
    db.flush()

    # Debug: Log the values before commit
    _logger.info(f"[reject_request] Setting review_notes to: '{review_notes}' for agent {agent.id}")
    _logger.info(f"[reject_request] Agent object before commit: status={agent.status}, review_notes={agent.review_notes}")

    db.commit()

    # Debug: Refresh and check after commit
    db.refresh(agent)
    _logger.info(f"[reject_request] Agent object after commit: review_notes={agent.review_notes}")

    # Send email notification to the agent submitter
    try:
        load_email_config("llm.env")
        email_config_summary = get_email_config_summary()

        _logger.info(
            "Email notification configuration check for rejection",
            extra={
                "agent_id": agent.id,
                "submitted_by": agent.submitted_by,
                "recipients_count": email_config_summary.get("recipients_count", 0),
                "recipients": email_config_summary.get("recipients", "NOT CONFIGURED"),
                "is_configured": email_config_summary.get("is_configured", False)
            }
        )

        recipients = email_config_summary.get("recipients", [])

        if recipients:
            # Create HTML email content for rejection
            html_content = f"""
            <!DOCTYPE html>
            <html>
            <head>
                <meta charset="UTF-8">
                <style>
                    body {{ font-family: Arial, sans-serif; line-height: 1.6; color: #000; }}
                    .container {{ max-width: 600px; margin: 0 auto; padding: 20px; }}
                    .header {{ padding: 20px; }}
                    .content {{ padding: 20px; }}
                    .info-table {{ width: 100%; border-collapse: collapse; margin: 20px 0; }}
                    .info-table th, .info-table td {{ border: 1px solid #000; padding: 12px; text-align: left; }}
                    .footer {{ text-align: center; padding: 15px; font-size: 12px; }}
                </style>
            </head>
            <body>
                <div class="container">
                    <div class="header">
                        <h1>Agent Rejected</h1>
                    </div>
                    <div class="content">
                        <p>Your agent submission has been reviewed and rejected.</p>

                        <table class="info-table">
                            <tr>
                                <th>Agent Details</th>
                                <td><strong>{agent.name}</strong></td>
                            </tr>
                            <tr>
                                <th>Agent ID</th>
                                <td>{agent.id}</td>
                            </tr>
                            <tr>
                                <th>Category</th>
                                <td>{agent.category}</td>
                            </tr>
                            <tr>
                                <th>Submitted By</th>
                                <td>{agent.submitted_by}</td>
                            </tr>
                            <tr>
                                <th>Submitted At</th>
                                <td>{agent.submitted_at.strftime('%Y-%m-%d %H:%M:%S')} UTC</td>
                            </tr>
                            <tr>
                                <th>Rejected By</th>
                                <td>{login_id}</td>
                            </tr>
                            <tr>
                                <th>Rejected At</th>
                                <td>{agent.rejected_at.strftime('%Y-%m-%d %H:%M:%S')} UTC</td>
                            </tr>
                            <tr>
                                <th>Status</th>
                                <td>Rejected</td>
                            </tr>
                        </table>

                        <div style="padding: 15px; margin: 20px 0;">
                            <h3 style="margin-top: 0;">Review Remarks:</h3>
                            <p style="margin: 0; white-space: pre-wrap;">{review_notes}</p>
                        </div>

                        <p><em>This is an automated notification from APEX Marketplace. Please do not reply directly to this email.</em></p>
                    </div>
                    <div class="footer">
                        &copy; 2026 APEX Marketplace. All rights reserved.<br>
                        System generated email - do not reply
                    </div>
                </div>
            </body>
            </html>
            """

            # Send email to each recipient
            for recipient in recipients:
                print(f"[MARKETPLACE_REJECT] Calling send_email for recipient: {recipient}")
                result = await send_email(
                    to=recipient,
                    subject=f"[APEX Marketplace] Agent Rejected: {agent.name}",
                    html_content=html_content,
                    from_email=os.environ.get("SPLITTER_DEFAULT_FROM")
                )
                if result["success"]:
                    _logger.info(
                        f"Agent rejection notification email sent to {recipient}",
                        extra={
                            "agent_id": agent.id,
                            "submitted_by": agent.submitted_by,
                            "recipient": recipient,
                            "transaction_id": result.get("transaction_id"),
                            "status_code": result.get("status_code")
                        }
                    )
                else:
                    _logger.error(
                        f"Failed to send email notification to {recipient}: {result.get('error')}",
                        extra={
                            "agent_id": agent.id,
                            "submitted_by": agent.submitted_by,
                            "recipient": recipient,
                            "error": result.get("error"),
                            "raw_response": result.get("raw_response"),
                            "status_code": result.get("status_code")
                        }
                    )
        else:
            _logger.warning(
                "No email recipients configured for agent rejection notifications",
                extra={
                    "agent_id": agent.id,
                    "submitted_by": agent.submitted_by,
                    "SPLITTER_EMAIL_RECIPIENTS": os.environ.get("SPLITTER_EMAIL_RECIPIENTS", "not set")
                }
            )
    except Exception as email_error:
        # Log the error but don't fail the rejection if email fails
        _logger.error(
            f"Failed to send email notification for agent rejection: {email_error}",
            extra={
                "agent_id": agent.id,
                "submitted_by": agent.submitted_by,
                "error_type": type(email_error).__name__,
                "error_details": str(email_error),
                "traceback": traceback.format_exc()
            }
        )

    return {"message": "Request rejected"}

# ===== Admin Management Endpoints =====

@router.get("/admin/admins")
async def get_admins(
    login_id: str = Query(...),
    session_id: str = Query(...),
    db: Session = Depends(get_db)
):
    """Get list of admins (superadmin only)."""
    if not login_id or not is_superadmin(login_id, db):
        raise HTTPException(status_code=403, detail="Superadmin access required")

    # Initialize session store
    if login_id and session_id and session_manager:
        try:
            session_manager.get_or_create(login_id, session_id)
        except Exception as e:
            print(f"[MARKETPLACE] Session initialization error: {str(e)}")

    admins = db.query(Admin).filter(Admin.is_active == True).all()

    return {
        "admins": [
            {
                "id": a.id,
                "username": a.username,
                "name": a.name,
                "is_superadmin": a.is_superadmin,
            }
            for a in admins
        ]
    }

@router.post("/admin/admins")
async def add_admin(
    body: dict = Body(...),
    db: Session = Depends(get_db)
):
    """Add a new admin (superadmin only)."""
    # Support both camelCase and snake_case
    login_id = body.get("login_id") or body.get("loginId")
    session_id = body.get("session_id") or body.get("sessionId")
    name = body.get("name")
    username = body.get("username")

    if not login_id or not is_superadmin(login_id, db):
        raise HTTPException(status_code=403, detail="Superadmin access required")

    if not name or not username:
        raise HTTPException(status_code=400, detail="Missing name or username")

    # Check if admin already exists
    existing = db.query(Admin).filter(Admin.username == username).first()
    if existing:
        raise HTTPException(status_code=400, detail="Admin already exists")

    # For Oracle, we need to generate the ID client-side since the table doesn't have IDENTITY column
    if _is_oracle:
        # Use timestamp-based ID for Oracle
        admin_id = int(time.time() * 1000)  # Millisecond timestamp as ID
        new_admin = Admin(
            id=admin_id,
            username=username,
            name=name,
            is_superadmin=False,
            is_active=True
        )
    else:
        new_admin = Admin(
            username=username,
            name=name,
            is_superadmin=False,
            is_active=True
        )

    db.add(new_admin)
    try:
        # For Oracle with sequences, flush() should automatically retrieve the generated ID
        db.flush()
        db.commit()

    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=500, detail=f"Database commit failed: {str(e)}")

    return {
        "message": "Admin added successfully",
        "admin": {
            "id": new_admin.id,
            "username": new_admin.username,
            "name": new_admin.name,
            "is_superadmin": new_admin.is_superadmin,
        }
    }

@router.delete("/admin/admins/{admin_id}")
async def delete_admin(
    admin_id: int,
    body: dict = Body(...),
    db: Session = Depends(get_db)
):
    """Delete an admin (superadmin only)."""
    # Support both camelCase and snake_case
    login_id = body.get("login_id") or body.get("loginId")
    session_id = body.get("session_id") or body.get("sessionId")

    if not login_id or not is_superadmin(login_id, db):
        raise HTTPException(status_code=403, detail="Superadmin access required")

    admin = db.query(Admin).filter(Admin.id == admin_id).first()
    if not admin:
        raise HTTPException(status_code=404, detail="Admin not found")

    if admin.is_superadmin:
        raise HTTPException(status_code=400, detail="Cannot delete superadmin")

    # Soft delete - mark as inactive
    admin.is_active = False
    db.commit()

    return {"message": "Admin deleted successfully"}

# ===== Reactions Endpoints =====

@router.post("/agents/{agent_id}/reaction")
async def add_reaction(
    agent_id: int,
    reaction_type: str = Query(...),  # 'like' or 'dislike'
    login_id: str = Query(...),
    session_id: str = Query(...),
    db: Session = Depends(get_db)
):
    """Add like or dislike reaction to an agent."""
    if not login_id:
        raise HTTPException(status_code=400, detail="Missing loginId")

    # Initialize session store
    if login_id and session_id and session_manager:
        try:
            session_manager.get_or_create(login_id, session_id)
        except Exception as e:
            print(f"[MARKETPLACE] Session initialization error: {str(e)}")

    agent = db.query(Agent).filter(Agent.id == agent_id).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")

    # Use login_id as user_id
    # The user_likes table stores user_id as VARCHAR2(50) to match the actual Oracle schema
    user_id = login_id

    # Check if user already has a reaction
    existing_like = db.query(UserLike).filter(
        UserLike.user_id == user_id,  # user_id is already a string
        UserLike.agent_id == agent_id
    ).first()

    if existing_like:
        # Toggle reaction or remove
        if existing_like.reaction_type == reaction_type:
            # Remove reaction
            if reaction_type == "like":
                agent.like_count = max(0, agent.like_count - 1)
            else:
                agent.dislike_count = max(0, agent.dislike_count - 1)
            db.delete(existing_like)
        else:
            # Switch reaction
            if existing_like.reaction_type == "like":
                agent.like_count = max(0, agent.like_count - 1)
            else:
                agent.dislike_count = max(0, agent.dislike_count - 1)

            if reaction_type == "like":
                agent.like_count += 1
            else:
                agent.dislike_count += 1

            # Update the existing reaction
            existing_like.reaction_type = reaction_type
    else:
        # New reaction
        if reaction_type == "like":
            agent.like_count += 1
        else:
            agent.dislike_count += 1

        # For Oracle, we need to generate the ID client-side since the table doesn't have IDENTITY column
        # Use timestamp-based ID for Oracle
        like_id = int(time.time() * 1000)  # Millisecond timestamp as ID
        new_like = UserLike(
            id=like_id,
            user_id=user_id,  # user_id is already a string (username)
            agent_id=agent_id,
            reaction_type=reaction_type
            # liked_at will be set automatically by the __init__ method
        )
        db.add(new_like)

    # Commit all changes to database
    db.commit()

    # Refresh agent to get updated counts
    db.refresh(agent)

    # Return current reaction state
    current_reaction = db.query(UserLike).filter(
        UserLike.user_id == user_id,
        UserLike.agent_id == agent_id
    ).first()

    return {
        "message": "Reaction recorded",
        "reaction": current_reaction.reaction_type if current_reaction else None,
        "like_count": agent.like_count,
        "dislike_count": agent.dislike_count
    }

# ===== Download Endpoint =====

# Alias route for backward compatibility with frontend
@router.post("/agents-marketplace/{agent_id}/download")
@router.post("/agents/{agent_id}/download")
async def download_agent(
    agent_id: int,
    login_id: str = Query(...),
    session_id: str = Query(...),
    db: Session = Depends(get_db)
):
    """Record agent download and return the actual YAML file from physical storage."""
    if not login_id:
        raise HTTPException(status_code=400, detail="Missing loginId")

    # Initialize session store
    if login_id and session_id and session_manager:
        try:
            session_manager.get_or_create(login_id, session_id)
        except Exception as e:
            print(f"[MARKETPLACE] Session initialization error: {str(e)}")

    agent = db.query(Agent).filter(Agent.id == agent_id).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")

    # Use login_id directly as user_id since TBL_APEX_USER_MANAGEMENT doesn't have a username column
    # The table only has AUM_USERID, AUM_LOGIN_TIMESTAMP, and AUM_FEATURE_OPTIONS
    user_id = login_id

    # Debug: Log the agent and user information
    _logger.info(f"Download request for agent {agent_id} (name: {agent.name}) by user {user_id}")

    # Every download increments the counter (no duplicate prevention)
    _logger.info(f"User {user_id} is downloading agent {agent_id}, incrementing counter from {agent.download_count} to {agent.download_count + 1}")

    # New download - increment counter
    # For Oracle, the user_downloads table uses GENERATED BY DEFAULT AS IDENTITY
    # Use a simple integer ID instead of UUID to match Oracle schema
    download_id = int(time.time() * 1000)  # Millisecond timestamp as ID
    download = UserDownload(
        id=download_id,
        user_id=str(user_id),
        agent_id=agent_id
        # downloaded_at will be set automatically by the __init__ method
    )
    db.add(download)
    agent.download_count += 1

    # Commit the transaction to save both the download record and the updated counter
    db.commit()
    # Refresh agent to get the updated download_count
    db.refresh(agent)
    download_count = agent.download_count
    _logger.info(f"Successfully recorded download for agent {agent_id} by user {user_id}")

    # Get filename from agent record
    filename = agent.yaml_filename or f"agent_{agent_id}.yaml"

    # Check if file exists in physical storage
    if not file_exists(agent_id, filename):
        # Fallback: try to read from database if file doesn't exist in storage
        # This handles legacy agents that haven't been migrated yet
        if agent.yaml_content:
            return Response(
                content=agent.yaml_content.encode("utf-8"),
                media_type="application/x-yaml",
                headers={
                    "Content-Disposition": f'attachment; filename="{filename}"',
                },
            )
        else:
            raise HTTPException(status_code=404, detail="YAML file not found")

    # Return file from physical storage using FileResponse
    # This is more efficient and proper for file downloads
    file_path = get_agent_file_path(agent_id, filename)

    return FileResponse(
        file_path,
        filename=filename,
        media_type="application/x-yaml",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "public, max-age=3600",  # Cache for 1 hour
            "X-Download-Count": str(download_count),  # Return the updated download count
        }
    )

# ===== Agent Update Request Endpoints =====

@router.post("/agents/{agent_id}/request-update")
async def request_agent_update(
    agent_id: int,
    login_id: str = Query(...),
    session_id: Optional[str] = Query(None),
    db: Session = Depends(get_db)
):
    """User requests an update to an existing approved agent.

    Accepts multipart form data with:
    - proposed_name
    - proposed_description
    - proposed_category
    - proposed_tags (optional, comma-separated)
    - proposed_yaml_version
    - proposed_yaml (file upload)
    """
    if not login_id:
        raise HTTPException(status_code=400, detail="Missing loginId")

    # Get agent
    agent = db.query(Agent).filter(Agent.id == agent_id).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")

    if agent.status != "approved":
        raise HTTPException(status_code=400, detail="Can only request updates to approved agents")

    # Use login_id directly as user identifier (username)
    # The database schema supports both numeric IDs and usernames
    user_id = login_id

    # Check if there's already a pending update request for this agent
    existing_pending = db.query(AgentUpdateRequest).filter(
        AgentUpdateRequest.agent_id == agent_id,
        AgentUpdateRequest.status == "pending"
    ).first()

    if existing_pending:
        raise HTTPException(
            status_code=400,
            detail="An update request for this agent is already pending review"
        )

    raise HTTPException(
        status_code=501,
        detail="This endpoint should be called with form data. Use the multipart form endpoint."
    )

@router.post("/agents/{agent_id}/request-update-multipart")
async def request_agent_update_multipart(
    agent_id: int,
    login_id: str = Query(...),
    session_id: Optional[str] = Query(None),
    proposed_name: str = Form(...),
    proposed_description: str = Form(...),
    proposed_category: str = Form(...),
    proposed_tags: Optional[str] = Form(None),
    proposed_yaml_version: str = Form(...),
    proposed_yaml: UploadFile = File(...),
    db: Session = Depends(get_db)
):
    """User requests an update to an existing approved agent with YAML file upload."""
    try:
        if not login_id:
            raise HTTPException(status_code=400, detail="Missing loginId")

        # Get agent
        agent = db.query(Agent).filter(Agent.id == agent_id).first()
        if not agent:
            raise HTTPException(status_code=404, detail="Agent not found")

        if agent.status != "approved":
            raise HTTPException(status_code=400, detail="Can only request updates to approved agents")

        # Get user identifier
        # Store the username directly (string) instead of trying to convert to numeric ID
        user_id = login_id
        _logger.info(f"Using login_id '{login_id}' as requested_by for update request")

        # Check if there's already ANY update request for this agent
        existing_request = db.query(AgentUpdateRequest).filter(
            AgentUpdateRequest.agent_id == agent_id
        ).first()

        if existing_request and existing_request.status == "pending":
            raise HTTPException(
                status_code=400,
                detail="An update request for this agent is already pending review"
            )

        # Read and validate YAML file
        try:
            yaml_bytes = await proposed_yaml.read()
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"Invalid YAML file encoding: {str(e)}")

        # Validate YAML size (max 1MB)
        if len(yaml_bytes) > 1_000_000:
            raise HTTPException(status_code=400, detail="YAML file too large (max 1MB)")

        if existing_request:
            # Overwrite the existing request record because of the unique constraint on agent_id
            # Store the username directly (string)
            existing_request.requested_by = user_id

            existing_request.proposed_name = proposed_name
            existing_request.proposed_description = proposed_description
            existing_request.proposed_category = proposed_category
            existing_request.proposed_tags = proposed_tags
            existing_request.proposed_yaml_filename = proposed_yaml.filename
            existing_request.proposed_yaml_version = proposed_yaml_version
            existing_request.status = "pending"
            existing_request.requested_at = datetime.utcnow()
            existing_request.review_notes = None  # Clear old notes
            existing_request.approved_by = None
            existing_request.rejected_by = None

            update_request = existing_request
        else:
            # Create a brand new update request
            # Store the username directly (string)
            # For Oracle, we need to generate the ID client-side since the table doesn't have IDENTITY column
            if _is_oracle:
                # Use timestamp-based ID for Oracle
                update_request_id = int(time.time() * 1000)  # Millisecond timestamp as ID
                update_request = AgentUpdateRequest(
                    id=update_request_id,
                    agent_id=agent_id,
                    requested_by=user_id,  # Store username (string) instead of numeric ID
                    proposed_name=proposed_name,
                    proposed_description=proposed_description,
                    proposed_category=proposed_category,
                    proposed_tags=proposed_tags,
                    proposed_yaml_filename=proposed_yaml.filename,
                    proposed_yaml_version=proposed_yaml_version,
                    status="pending"
                )
            else:
                update_request = AgentUpdateRequest(
                    agent_id=agent_id,
                    requested_by=user_id,  # Store username (string) instead of numeric ID
                    proposed_name=proposed_name,
                    proposed_description=proposed_description,
                    proposed_category=proposed_category,
                    proposed_tags=proposed_tags,
                    proposed_yaml_filename=proposed_yaml.filename,
                    proposed_yaml_version=proposed_yaml_version,
                    status="pending"
                )
            db.add(update_request)
            try:
                # For Oracle with sequences, flush() should automatically retrieve the generated ID
                db.flush()
                db.commit()

            except Exception as e:
                db.rollback()
                raise HTTPException(status_code=500, detail=f"Database commit failed: {str(e)}")

        # Save the proposed YAML file to physical storage
        try:
            save_yaml_file(
                agent_id=update_request.id,  # Use update request ID for storage
                filename=proposed_yaml.filename,
                file_content=yaml_bytes
            )
        except Exception as e:
            # Clean up database record if file save fails
            db.delete(update_request)
            db.commit()
            raise HTTPException(status_code=500, detail=f"Failed to save proposed YAML file: {str(e)}")

        return {
            "id": update_request.id,
            "agent_id": agent_id,
            "status": "pending",
            "message": "Update request submitted successfully",
            "requested_at": update_request.requested_at.isoformat()
        }
    except HTTPException:
        raise
    except Exception as e:
        print("[MARKETPLACE][request-update-multipart] ERROR:", str(e))
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Internal server error: {str(e)}")

@router.get("/admin/update-requests")
async def get_admin_update_requests(
    login_id: str = Query(...),
    session_id: Optional[str] = Query(None),
    status: Optional[str] = Query(None),  # 'pending', 'approved', 'rejected'
    db: Session = Depends(get_db)
):
    """Get agent update requests for admin review."""
    if not login_id or not is_admin(login_id, db):
        raise HTTPException(status_code=403, detail="Admin access required")

    query = db.query(AgentUpdateRequest)

    if status:
        query = query.filter(AgentUpdateRequest.status == status)
    else:
        # Default to pending
        query = query.filter(AgentUpdateRequest.status == "pending")

    requests = query.order_by(AgentUpdateRequest.requested_at.desc()).all()

    return {
        "requests": [
            {
                "id": r.id,
                "agent_id": r.agent_id,
                "agent_name": r.agent.name if r.agent else "Unknown",
                "requested_by": r.requested_by,  # ID from TBL_APEX_USER_MANAGEMENT
                "requested_by_username": r.requested_by,  # Placeholder - should query TBL_APEX_USER_MANAGEMENT
                "status": r.status,
                "proposed_name": r.proposed_name,
                "proposed_description": r.proposed_description,
                "proposed_category": r.proposed_category,
                "proposed_tags": r.proposed_tags.split(",") if r.proposed_tags else [],
                "proposed_yaml_version": r.proposed_yaml_version,
                "proposed_yaml_filename": r.proposed_yaml_filename,
                "proposed_yaml_content": "FILE_STORED_IN_PHYSICAL_STORAGE",
                "proposed_yaml_file_exists": file_exists(r.id, r.proposed_yaml_filename),
                "requested_at": r.requested_at.isoformat(),
                "review_notes": r.review_notes
            }
            for r in requests
        ]
    }

# Alias routes for backward compatibility with frontend URL pattern (without /marketplace prefix)
@router.post("/agents-marketplace/admin/update-requests/{request_id}/approve")
async def approve_update_request_alias(
    request_id: int,
    login_id: str = Query(...),
    session_id: Optional[str] = Query(None),
    review_notes: Optional[str] = Query(None),
    db: Session = Depends(get_db)
):
    """Alias endpoint for /admin/update-requests/{request_id}/approve to support legacy frontend calls."""
    return await approve_update_request(request_id=request_id, login_id=login_id, session_id=session_id, review_notes=review_notes, db=db)

@router.post("/agents-marketplace/admin/update-requests/{request_id}/reject")
async def reject_update_request_alias(
    request_id: int,
    login_id: str = Query(...),
    session_id: Optional[str] = Query(None),
    review_notes: Optional[str] = Query(None),
    db: Session = Depends(get_db)
):
    """Alias endpoint for /admin/update-requests/{request_id}/reject to support legacy frontend calls."""
    return await reject_update_request(request_id=request_id, login_id=login_id, session_id=session_id, review_notes=review_notes, db=db)

@router.post("/admin/update-requests/{request_id}/approve")
async def approve_update_request(
    request_id: int,
    login_id: str = Query(...),
    session_id: Optional[str] = Query(None),
    review_notes: Optional[str] = Query(None),
    db: Session = Depends(get_db)
):
    """Admin approves an agent update request and applies the changes."""
    if not login_id or not is_admin(login_id, db):
        raise HTTPException(status_code=403, detail="Admin access required")

    # Get update request
    update_req = db.query(AgentUpdateRequest).filter(
        AgentUpdateRequest.id == request_id
    ).first()

    if not update_req:
        raise HTTPException(status_code=404, detail="Update request not found")

    if update_req.status != "pending":
        raise HTTPException(status_code=400, detail="Update request is not pending")

    # Validate review_notes is provided
    if not review_notes or not review_notes.strip():
        raise HTTPException(status_code=400, detail="Remark is required for approval")

    # Get admin user
    admin = db.query(Admin).filter(Admin.username == login_id).first()
    if not admin:
        raise HTTPException(status_code=403, detail="Admin user not found")

    # Get the agent
    agent = db.query(Agent).filter(Agent.id == update_req.agent_id).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")

    # Apply the update to the agent
    agent.name = update_req.proposed_name
    agent.description = update_req.proposed_description
    agent.category = update_req.proposed_category
    agent.tags = update_req.proposed_tags
    agent.yaml_filename = update_req.proposed_yaml_filename
    agent.yaml_version = update_req.proposed_yaml_version
    agent.updated_at = datetime.utcnow()

    # Update the request status - approved_by now stores admin username (string)
    update_req.status = "approved"
    update_req.approved_by = login_id  # Store admin username instead of user ID
    update_req.approved_at = datetime.utcnow()
    update_req.review_notes = review_notes

    db.commit()

    # Copy the approved YAML file from update request storage to agent storage
    try:
        # Read the proposed YAML file
        proposed_file_path = get_agent_file_path(update_req.id, update_req.proposed_yaml_filename)
        if proposed_file_path.exists():
            proposed_content = read_yaml_file(update_req.id, update_req.proposed_yaml_filename)

            # Save to agent's storage location
            save_yaml_file(
                agent_id=agent.id,
                filename=update_req.proposed_yaml_filename,
                file_content=proposed_content
            )
    except Exception as e:
        _logger.error(f"Failed to copy YAML file for approved update request {request_id}: {e}")

    return {
        "id": request_id,
        "status": "approved",
        "message": "Update request approved and agent updated",
        "approved_at": update_req.approved_at.isoformat()
    }

@router.post("/admin/update-requests/{request_id}/reject")
async def reject_update_request(
    request_id: int,
    login_id: str = Query(...),
    session_id: Optional[str] = Query(None),
    review_notes: Optional[str] = Query(None),
    db: Session = Depends(get_db)
):
    """Admin rejects an agent update request."""
    if not login_id or not is_admin(login_id, db):
        raise HTTPException(status_code=403, detail="Admin access required")

    # Get update request
    update_req = db.query(AgentUpdateRequest).filter(
        AgentUpdateRequest.id == request_id
    ).first()

    if not update_req:
        raise HTTPException(status_code=404, detail="Update request not found")

    if update_req.status != "pending":
        raise HTTPException(status_code=400, detail="Update request is not pending")

    # Validate review_notes is provided
    if not review_notes or not review_notes.strip():
        raise HTTPException(status_code=400, detail="Remark is required for rejection")

    # Get admin user
    admin = db.query(Admin).filter(Admin.username == login_id).first()
    if not admin:
        raise HTTPException(status_code=403, detail="Admin user not found")

    # Update the request status - rejected_by now stores admin username (string)
    update_req.status = "rejected"
    update_req.rejected_by = login_id  # Store admin username instead of user ID
    update_req.rejected_at = datetime.utcnow()
    update_req.review_notes = review_notes

    db.commit()

    return {
        "id": request_id,
        "status": "rejected",
        "message": "Update request rejected",
        "rejected_at": update_req.rejected_at.isoformat()
    }

# ===== Admin Download Endpoints =====

@router.get("/admin/requests/{request_id}/yaml")
async def download_pending_request_yaml(
    request_id: int,
    login_id: str = Query(...),
    session_id: Optional[str] = Query(None),
    db: Session = Depends(get_db)
):
    """Download YAML file for a pending agent request (admin only)."""
    if not login_id or not is_admin(login_id, db):
        raise HTTPException(status_code=403, detail="Admin access required")

    # Get the pending agent
    agent = db.query(Agent).filter(Agent.id == request_id).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")

    if agent.status != "pending":
        raise HTTPException(status_code=400, detail="Agent is not in pending status")

    # Get filename from agent record
    filename = agent.yaml_filename or f"agent_{request_id}.yaml"

    # Check if file exists in physical storage
    if not file_exists(request_id, filename):
        raise HTTPException(status_code=404, detail="YAML file not found in storage")

    # Read the YAML file content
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

# ===== Skill Request Endpoints =====

@router.get("/skills/admin/requests")
async def get_pending_skill_requests(
    login_id: str = Query(...),
    session_id: str = Query(...),
    db: Session = Depends(get_db)
):
    """Get pending skill requests (admin only)."""
    if not login_id or not is_admin(login_id, db):
        raise HTTPException(status_code=403, detail="Admin access required")

    # Initialize session store
    if login_id and session_id and session_manager:
        try:
            session_manager.get_or_create(login_id, session_id)
        except Exception as e:
            print(f"[MARKETPLACE] Session initialization error: {str(e)}")

    # Get pending skills from agents table (where skill='skill')
    # Use SQLAlchemy query to get managed objects
    pending = db.query(Agent).filter(
        Agent.status == "pending"
    ).all()

    return {
        "requests": [
            {
                "id": s.id,
                "skill_name": s.name,
                "description": s.description,
                "category": s.category,
                "tags": s.tags.split(",") if s.tags else [],
                "markdown_version": s.yaml_version or "1.0.0",
                "markdown_filename": s.yaml_filename,
                # Return indicator that file exists in physical storage
                "markdown_content": "FILE_STORED_IN_PHYSICAL_STORAGE",
                "markdown_file_exists": file_exists(s.id, s.yaml_filename),
                "submitted_by": s.submitted_by,  # ID from TBL_APEX_USER_MANAGEMENT
                "submitted_by_username": s.submitted_by,  # Placeholder - should query TBL_APEX_USER_MANAGEMENT
                "submitted_at": s.submitted_at.isoformat(),
                "status": s.status,
            }
            for s in pending
        ]
    }

@router.post("/skills/admin/requests/{request_id}/approve")
async def approve_skill_request(
    request_id: int,
    body: dict = Body(...),
    db: Session = Depends(get_db)
):
    """Approve a pending skill request (admin only)."""
    # Support both camelCase and snake_case
    login_id = body.get("login_id") or body.get("loginId")
    session_id = body.get("session_id") or body.get("sessionId")
    review_notes = body.get("review_notes", "")

    if not login_id or not is_admin(login_id, db):
        raise HTTPException(status_code=403, detail="Admin access required")

    # Get skill from agents table (where skill='skill')
    # Use SQLAlchemy query to get a managed object
    skill = db.query(Agent).filter(
        Agent.id == request_id
    ).first()

    if not skill:
        raise HTTPException(status_code=404, detail="Skill not found")

    if skill.status != "pending":
        raise HTTPException(status_code=400, detail="Skill is not in pending status")

    # Validate review_notes is provided
    if not review_notes or not review_notes.strip():
        raise HTTPException(status_code=400, detail="Remark is required for approval")

    # Update skill status - approved_by now stores admin username (string)
    skill.status = "approved"
    skill.approved_by = login_id  # Store admin username instead of user ID
    skill.approved_at = datetime.utcnow()
    skill.review_notes = review_notes  # Store the remark in review_notes column

    # Explicitly flush to ensure changes are written to database
    db.flush()
    db.commit()

    # Send email notification to the skill submitter and approver
    try:
        load_email_config("llm.env")
        email_config_summary = get_email_config_summary()

        _logger.info(
            "Email notification configuration check for skill approval",
            extra={
                "skill_id": skill.id,
                "submitted_by": skill.submitted_by,
                "approved_by": skill.approved_by,
                "recipients_count": email_config_summary.get("recipients_count", 0),
                "recipients": email_config_summary.get("recipients", "NOT CONFIGURED"),
                "is_configured": email_config_summary.get("is_configured", False)
            }
        )

        # Get base recipients from environment variable
        base_recipients = email_config_summary.get("recipients", [])

        # Get uploader's email from TBL_APEX_USER_MANAGEMENT
        uploader_email = None
        if skill.submitted_by:
            try:
                # Query TBL_APEX_USER_MANAGEMENT to get the uploader's email
                result = db.execute(text("""
                    SELECT email FROM TBL_APEX_USER_MANAGEMENT
                    WHERE AUM_USERID = :user_id
                """), {"user_id": skill.submitted_by})
                row = result.fetchone()
                if row and row[0]:
                    uploader_email = row[0]
                    _logger.info(f"Found uploader email: {uploader_email} for user {skill.submitted_by}")
            except Exception as e:
                _logger.warning(f"Failed to get uploader email for user {skill.submitted_by}: {e}")

        # Get approver's email from TBL_APEX_USER_MANAGEMENT
        approver_email = None
        if skill.approved_by:
            try:
                # Query TBL_APEX_USER_MANAGEMENT to get the approver's email
                result = db.execute(text("""
                    SELECT email FROM TBL_APEX_USER_MANAGEMENT
                    WHERE AUM_USERID = :user_id
                """), {"user_id": skill.approved_by})
                row = result.fetchone()
                if row and row[0]:
                    approver_email = row[0]
                    _logger.info(f"Found approver email: {approver_email} for user {skill.approved_by}")
            except Exception as e:
                _logger.warning(f"Failed to get approver email for user {skill.approved_by}: {e}")

        # Combine all recipients: base recipients + uploader + approver
        all_recipients = list(set(base_recipients))
        if uploader_email:
            all_recipients.append(uploader_email)
        if approver_email and approver_email != uploader_email:
            all_recipients.append(approver_email)

        _logger.info(f"Total recipients for skill approval email: {all_recipients}")

        if all_recipients:
            # Create HTML email content for approval
            html_content = f"""
            <!DOCTYPE html>
            <html>
            <head>
                <meta charset="UTF-8">
                <style>
                    body {{ font-family: Arial, sans-serif; line-height: 1.6; color: #000; }}
                    .container {{ max-width: 600px; margin: 0 auto; padding: 20px; }}
                    .header {{ padding: 20px; }}
                    .content {{ padding: 20px; }}
                    .info-table {{ width: 100%; border-collapse: collapse; margin: 20px 0; }}
                    .info-table th, .info-table td {{ border: 1px solid #000; padding: 12px; text-align: left; }}
                    .footer {{ text-align: center; padding: 15px; font-size: 12px; }}
                </style>
            </head>
            <body>
                <div class="container">
                    <div class="header">
                        <h1>Skill Approved Successfully!</h1>
                    </div>
                    <div class="content">
                        <p>Congratulations! Your skill has been approved and is now available in the APEX Marketplace.</p>

                        <table class="info-table">
                            <tr>
                                <th>Skill Details</th>
                                <td><strong>{skill.name}</strong></td>
                            </tr>
                            <tr>
                                <th>Skill ID</th>
                                <td>{skill.id}</td>
                            </tr>
                            <tr>
                                <th>Category</th>
                                <td>{skill.category}</td>
                            </tr>
                            <tr>
                                <th>Submitted By</th>
                                <td>{skill.submitted_by}</td>
                            </tr>
                            <tr>
                                <th>Submitted At</th>
                                <td>{skill.submitted_at.strftime('%Y-%m-%d %H:%M:%S')} UTC</td>
                            </tr>
                            <tr>
                                <th>Approved By</th>
                                <td>{login_id}</td>
                            </tr>
                            <tr>
                                <th>Approved At</th>
                                <td>{skill.approved_at.strftime('%Y-%m-%d %H:%M:%S')} UTC</td>
                            </tr>
                            <tr>
                                <th>Status</th>
                                <td>Approved</td>
                            </tr>
                        </table>

                        <div style="padding: 15px; margin: 20px 0;">
                            <h3 style="margin-top: 0;">Review Remarks:</h3>
                            <p style="margin: 0; white-space: pre-wrap;">{review_notes}</p>
                        </div>

                        <p><strong>Your skill is now live and available for download!</strong></p>
                        <p><em>This is an automated notification from APEX Marketplace. Please do not reply directly to this email.</em></p>
                    </div>
                    <div class="footer">
                        &copy; 2026 APEX Marketplace. All rights reserved.<br>
                        System generated email - do not reply
                    </div>
                </div>
            </body>
            </html>
            """

            # Send email to each recipient
            for recipient in all_recipients:
                print(f"[MARKETPLACE_SKILL_APPROVE] Calling send_email for recipient: {recipient}")
                result = await send_email(
                    to=recipient,
                    subject=f"[APEX Marketplace] Skill Approved: {skill.name}",
                    html_content=html_content,
                    from_email=os.environ.get("SPLITTER_DEFAULT_FROM")
                )
                if result["success"]:
                    _logger.info(
                        f"Skill approval notification email sent to {recipient}",
                        extra={
                            "skill_id": skill.id,
                            "submitted_by": skill.submitted_by,
                            "recipient": recipient,
                            "transaction_id": result.get("transaction_id"),
                            "status_code": result.get("status_code")
                        }
                    )
                else:
                    _logger.error(
                        f"Failed to send email notification to {recipient}: {result.get('error')}",
                        extra={
                            "skill_id": skill.id,
                            "submitted_by": skill.submitted_by,
                            "recipient": recipient,
                            "error": result.get("error"),
                            "raw_response": result.get("raw_response"),
                            "status_code": result.get("status_code")
                        }
                    )
        else:
            _logger.warning(
                "No email recipients configured for skill approval notifications",
                extra={
                    "skill_id": skill.id,
                    "submitted_by": skill.submitted_by,
                    "SPLITTER_EMAIL_RECIPIENTS": os.environ.get("SPLITTER_EMAIL_RECIPIENTS", "not set")
                }
            )
    except Exception as email_error:
        # Log the error but don't fail the approval if email fails
        _logger.error(
            f"Failed to send email notification for skill approval: {email_error}",
            extra={
                "skill_id": skill.id,
                "submitted_by": skill.submitted_by,
                "error_type": type(email_error).__name__,
                "error_details": str(email_error),
                "traceback": traceback.format_exc()
            }
        )

    return {"message": "Skill request approved successfully", "skill_id": skill.id}

@router.post("/skills/admin/requests/{request_id}/reject")
async def reject_skill_request(
    request_id: int,
    body: dict = Body(...),
    db: Session = Depends(get_db)
):
    """Reject a pending skill request (admin only)."""
    # Support both camelCase and snake_case
    login_id = body.get("login_id") or body.get("loginId")
    session_id = body.get("session_id") or body.get("sessionId")
    review_notes = body.get("review_notes", "")

    if not login_id or not is_admin(login_id, db):
        raise HTTPException(status_code=403, detail="Admin access required")

    # Get skill from agents table
    skill = db.query(Agent).filter(
        Agent.id == request_id
    ).first()
    if not skill:
        raise HTTPException(status_code=404, detail="Skill not found")

    if skill.status not in ["pending", "approved"]:
        raise HTTPException(status_code=400, detail="Skill cannot be rejected")

    # Validate review_notes is provided
    if not review_notes or not review_notes.strip():
        raise HTTPException(status_code=400, detail="Remark is required for rejection")

    # Update skill status - rejected_by now stores admin username (string)
    skill.status = "rejected"
    skill.rejected_by = login_id  # Store admin username instead of user ID
    skill.rejected_at = datetime.utcnow()
    skill.review_notes = review_notes

    # Explicitly flush to ensure changes are written to database
    db.flush()
    db.commit()

    # Send email notification to the skill submitter
    try:
        load_email_config("llm.env")
        email_config_summary = get_email_config_summary()

        _logger.info(
            "Email notification configuration check for skill rejection",
            extra={
                "skill_id": skill.id,
                "submitted_by": skill.submitted_by,
                "recipients_count": email_config_summary.get("recipients_count", 0),
                "recipients": email_config_summary.get("recipients", "NOT CONFIGURED"),
                "is_configured": email_config_summary.get("is_configured", False)
            }
        )

        recipients = email_config_summary.get("recipients", [])

        if recipients:
            # Create HTML email content for rejection
            html_content = f"""
            <!DOCTYPE html>
            <html>
            <head>
                <meta charset="UTF-8">
                <style>
                    body {{ font-family: Arial, sans-serif; line-height: 1.6; color: #000; }}
                    .container {{ max-width: 600px; margin: 0 auto; padding: 20px; }}
                    .header {{ padding: 20px; }}
                    .content {{ padding: 20px; }}
                    .info-table {{ width: 100%; border-collapse: collapse; margin: 20px 0; }}
                    .info-table th, .info-table td {{ border: 1px solid #000; padding: 12px; text-align: left; }}
                    .footer {{ text-align: center; padding: 15px; font-size: 12px; }}
                </style>
            </head>
            <body>
                <div class="container">
                    <div class="header">
                        <h1>Skill Rejected</h1>
                    </div>
                    <div class="content">
                        <p>Your skill submission has been reviewed and rejected.</p>

                        <table class="info-table">
                            <tr>
                                <th>Skill Details</th>
                                <td><strong>{skill.name}</strong></td>
                            </tr>
                            <tr>
                                <th>Skill ID</th>
                                <td>{skill.id}</td>
                            </tr>
                            <tr>
                                <th>Category</th>
                                <td>{skill.category}</td>
                            </tr>
                            <tr>
                                <th>Submitted By</th>
                                <td>{skill.submitted_by}</td>
                            </tr>
                            <tr>
                                <th>Submitted At</th>
                                <td>{skill.submitted_at.strftime('%Y-%m-%d %H:%M:%S')} UTC</td>
                            </tr>
                            <tr>
                                <th>Rejected By</th>
                                <td>{login_id}</td>
                            </tr>
                            <tr>
                                <th>Rejected At</th>
                                <td>{skill.rejected_at.strftime('%Y-%m-%d %H:%M:%S')} UTC</td>
                            </tr>
                            <tr>
                                <th>Status</th>
                                <td>Rejected</td>
                            </tr>
                        </table>

                        <div style="padding: 15px; margin: 20px 0;">
                            <h3 style="margin-top: 0;">Review Remarks:</h3>
                            <p style="margin: 0; white-space: pre-wrap;">{review_notes}</p>
                        </div>

                        <p><em>This is an automated notification from APEX Marketplace. Please do not reply directly to this email.</em></p>
                    </div>
                    <div class="footer">
                        &copy; 2026 APEX Marketplace. All rights reserved.<br>
                        System generated email - do not reply
                    </div>
                </div>
            </body>
            </html>
            """

            # Send email to each recipient
            for recipient in recipients:
                print(f"[MARKETPLACE_SKILL_REJECT] Calling send_email for recipient: {recipient}")
                result = await send_email(
                    to=recipient,
                    subject=f"[APEX Marketplace] Skill Rejected: {skill.name}",
                    html_content=html_content,
                    from_email=os.environ.get("SPLITTER_DEFAULT_FROM")
                )
                if result["success"]:
                    _logger.info(
                        f"Skill rejection notification email sent to {recipient}",
                        extra={
                            "skill_id": skill.id,
                            "submitted_by": skill.submitted_by,
                            "recipient": recipient,
                            "transaction_id": result.get("transaction_id"),
                            "status_code": result.get("status_code")
                        }
                    )
                else:
                    _logger.error(
                        f"Failed to send email notification to {recipient}: {result.get('error')}",
                        extra={
                            "skill_id": skill.id,
                            "submitted_by": skill.submitted_by,
                            "recipient": recipient,
                            "error": result.get("error"),
                            "raw_response": result.get("raw_response"),
                            "status_code": result.get("status_code")
                        }
                    )
        else:
            _logger.warning(
                "No email recipients configured for skill rejection notifications",
                extra={
                    "skill_id": skill.id,
                    "submitted_by": skill.submitted_by,
                    "SPLITTER_EMAIL_RECIPIENTS": os.environ.get("SPLITTER_EMAIL_RECIPIENTS", "not set")
                }
            )
    except Exception as email_error:
        # Log the error but don't fail the rejection if email fails
        _logger.error(
            f"Failed to send email notification for skill rejection: {email_error}",
            extra={
                "skill_id": skill.id,
                "submitted_by": skill.submitted_by,
                "error_type": type(email_error).__name__,
                "error_details": str(email_error),
                "traceback": traceback.format_exc()
            }
        )

    return {"message": "Skill request rejected"}

# ===== Admin Download Endpoints for Skills =====

@router.get("/skills/admin/requests/{request_id}/markdown")
async def download_pending_skill_request_markdown(
    request_id: int,
    login_id: str = Query(...),
    session_id: Optional[str] = Query(None),
    db: Session = Depends(get_db)
):
    """Download markdown file for a pending skill request (admin only)."""
    if not login_id or not is_admin(login_id, db):
        raise HTTPException(status_code=403, detail="Admin access required")

    # Get the pending skill from agents table
    # Use SQLAlchemy query to get a managed object
    skill = db.query(Agent).filter(
        Agent.id == request_id
    ).first()

    if not skill:
        raise HTTPException(status_code=404, detail="Skill not found")

    if skill.status != "pending":
        raise HTTPException(status_code=400, detail="Skill is not in pending status")

    # Get filename from skill record
    filename = skill.yaml_filename or f"skill_{request_id}.md"

    # Check if file exists in physical storage
    if not file_exists(request_id, filename):
        raise HTTPException(status_code=404, detail="Markdown file not found in storage")

    # Read the markdown file content
    try:
        markdown_content = read_yaml_file(request_id, filename)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Markdown file not found")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to read markdown file: {str(e)}")

    # Return the markdown content as a file download
    return Response(
        content=markdown_content,
        media_type="text/markdown",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
        },
    )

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
