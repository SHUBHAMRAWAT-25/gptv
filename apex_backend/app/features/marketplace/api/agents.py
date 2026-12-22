"""Marketplace routes: user role, list, upload and view agents.

Moved out of router.py unchanged; imported by router.py in the original order.
"""

import os
import traceback
import time
from datetime import datetime
from typing import Optional
from app.features.reports.email.splitter_email import send_email
from app.features.reports.email.email_env_loader import (
    load_email_config,
    get_email_config_summary,
)
from fastapi import HTTPException, Query, UploadFile, File, Form, Depends
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session
from app.features.marketplace.database import Agent, Admin, get_db, _is_oracle
from app.features.marketplace.file_storage import save_yaml_file
from app.shared.session_manager import session_manager
from app.features.marketplace.api.routes_common import _logger, router, generate_slug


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
