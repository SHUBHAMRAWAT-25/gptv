"""Marketplace route: upload a skill.

Moved out of router.py unchanged. router.py imports this module first, so routes register in the original order.
"""

import os
import traceback
import time
from datetime import datetime
from app.features.reports.email.splitter_email import send_email
from app.features.reports.email.email_env_loader import (
    load_email_config,
    get_email_config_summary,
)
from fastapi import HTTPException, Query, UploadFile, File, Form, Depends
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session
from sqlalchemy import text
from app.features.marketplace.database import Agent, get_db, _is_oracle
from app.features.marketplace.file_storage import save_yaml_file
from sqlalchemy import text
from app.shared.session_manager import session_manager
from app.features.marketplace.api.routes_common import _logger, router, generate_slug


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
