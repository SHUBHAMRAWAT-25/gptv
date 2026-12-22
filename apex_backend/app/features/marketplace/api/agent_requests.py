"""Marketplace admin routes: pending agent requests, approve and reject.

Moved out of router.py unchanged; imported by router.py in the original order.
"""

import os
import traceback
from datetime import datetime
from app.features.reports.email.splitter_email import send_email
from app.features.reports.email.email_env_loader import (
    load_email_config,
    get_email_config_summary,
)
from fastapi import HTTPException, Query, Depends, Body
from sqlalchemy.orm import Session
from sqlalchemy import text
from app.features.marketplace.database import Agent, get_db
from app.features.marketplace.file_storage import file_exists
from sqlalchemy import text
from app.shared.session_manager import session_manager
from app.features.marketplace.api.routes_common import _logger, router, is_admin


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
