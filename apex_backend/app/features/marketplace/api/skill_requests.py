"""Marketplace admin routes: pending skill requests, approve, reject and download.

Moved out of router.py unchanged; imported by router.py in the original order.
"""

import os
import traceback
from datetime import datetime
from typing import Optional
from app.features.reports.email.splitter_email import send_email
from app.features.reports.email.email_env_loader import (
    load_email_config,
    get_email_config_summary,
)
from fastapi import HTTPException, Query, Depends, Body
from fastapi.responses import Response
from sqlalchemy.orm import Session
from sqlalchemy import text
from app.features.marketplace.database import Agent, get_db
from app.features.marketplace.file_storage import read_yaml_file, file_exists
from sqlalchemy import text
from app.shared.session_manager import session_manager
from app.features.marketplace.api.routes_common import _logger, router, is_admin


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
