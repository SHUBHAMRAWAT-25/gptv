"""Email operations endpoints using NSE Splitter service.

This module provides FastAPI routes for sending emails via the NSE Splitter API.
It can be used for various email notifications in the APEX marketplace.

Routes:
    POST /email/send - Send a single email
    POST /email/send-bulk - Send multiple emails
    GET /email/status/{transaction_id} - Get email delivery status
    POST /email/send-template - Send email using a template
"""

import os
from typing import List, Optional, Dict, Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse

from apex_backend.core.logging.structured_logging import get_logger, request_id_var
from apex_backend.services.email.splitter_email import (
    send_email,
    send_bulk_emails,
    get_email_status,
    send_template_email,
    SplitterConfig
)

logger = get_logger("apex.email.routes")
router = APIRouter()


# ── Email Configuration ─────────────────────────────────────────────────────────

def _get_splitter_config() -> SplitterConfig:
    """Get Splitter configuration from environment variables."""
    return SplitterConfig(
        api_url=os.environ.get("SPLITTER_API_URL", "https://uatnotificationsplitter.nse.co.in:8060"),
        api_version=os.environ.get("SPLITTER_API_VERSION", "v3"),
        auth_token=os.environ.get("SPLITTER_AUTH_TOKEN", ""),
        app_name=os.environ.get("SPLITTER_APP_NAME", "MF_UAT"),
        default_from=os.environ.get("SPLITTER_DEFAULT_FROM", "")
    )


# ── Request Models ──────────────────────────────────────────────────────────────

class EmailSendRequest:
    """Request model for sending an email."""
    
    def __init__(self, data: Dict[str, Any]):
        self.to = data.get("to", "")
        self.subject = data.get("subject", "")
        self.html_content = data.get("html_content", "")
        self.from_email = data.get("from_email")
        self.app_name = data.get("app_name")


class BulkEmailSendRequest:
    """Request model for sending bulk emails."""
    
    def __init__(self, data: Dict[str, Any]):
        self.emails = data.get("emails", [])
        self.app_name = data.get("app_name")


class TemplateEmailRequest:
    """Request model for sending template email."""
    
    def __init__(self, data: Dict[str, Any]):
        self.to = data.get("to", "")
        self.template_id = data.get("template_id", "")
        self.principal_entity_id = data.get("principal_entity_id", "")
        self.dynamic_data = data.get("dynamic_data")
        self.from_email = data.get("from_email")


# ── Email Endpoints ─────────────────────────────────────────────────────────────

@router.post("/email/send")
@router.post("/email/send/")
async def send_single_email(request: Request):
    """Send a single email via Splitter API.
    
    Request Body (JSON):
        {
            "to": "recipient@example.com",
            "subject": "Email Subject",
            "html_content": "<h1>Hello</h1><p>This is a test email.</p>",
            "from_email": "sender@example.com",  // optional
            "app_name": "MF_UAT"                 // optional
        }
    
    Response:
        {
            "success": true,
            "transaction_id": "txn_123456",
            "status_code": 200,
            "message": "Email sent successfully"
        }
    """
    req_id = request_id_var.get(None) or "-"
    config = _get_splitter_config()
    
    try:
        form = await request.json()
    except Exception as e:
        logger.error(
            "[email] Invalid JSON request",
            extra={"error": str(e), "request_id": req_id}
        )
        raise HTTPException(
            status_code=400,
            detail={
                "success": False,
                "error_code": "INVALID_JSON",
                "message": "Invalid JSON in request body",
                "request_id": req_id
            }
        )
    
    # Validate required fields
    if not form.get("to"):
        logger.warning(
            "[email] Missing 'to' field",
            extra={"request_id": req_id}
        )
        raise HTTPException(
            status_code=400,
            detail={
                "success": False,
                "error_code": "MISSING_TO",
                "message": "Field 'to' (recipient email) is required",
                "request_id": req_id
            }
        )
    
    if not form.get("subject"):
        logger.warning(
            "[email] Missing 'subject' field",
            extra={"request_id": req_id}
        )
        raise HTTPException(
            status_code=400,
            detail={
                "success": False,
                "error_code": "MISSING_SUBJECT",
                "message": "Field 'subject' is required",
                "request_id": req_id
            }
        )
    
    if not form.get("html_content"):
        logger.warning(
            "[email] Missing 'html_content' field",
            extra={"request_id": req_id}
        )
        raise HTTPException(
            status_code=400,
            detail={
                "success": False,
                "error_code": "MISSING_HTML",
                "message": "Field 'html_content' is required",
                "request_id": req_id
            }
        )
    
    # Check default sender is configured
    if not config.default_from and not form.get("from_email"):
        logger.error(
            "[email] No sender email configured",
            extra={"request_id": req_id}
        )
        raise HTTPException(
            status_code=500,
            detail={
                "success": False,
                "error_code": "NO_SENDER",
                "message": "No sender email configured. Set SPLITTER_DEFAULT_FROM environment variable.",
                "request_id": req_id
            }
        )
    
    # Parse request
    email_req = EmailSendRequest(form)
    
    logger.info(
        "[email] Sending email",
        extra={
            "to": email_req.to,
            "subject": email_req.subject,
            "request_id": req_id
        }
    )
    
    try:
        result = await send_email(
            to=email_req.to,
            subject=email_req.subject,
            html_content=email_req.html_content,
            from_email=email_req.from_email,
            config=config,
            app_name=email_req.app_name
        )
        
        if result["success"]:
            logger.info(
                "[email] Email sent successfully",
                extra={
                    "to": email_req.to,
                    "transaction_id": result.get("transaction_id"),
                    "request_id": req_id
                }
            )
            return {
                "success": True,
                "transaction_id": result.get("transaction_id"),
                "status_code": result.get("status_code"),
                "message": "Email sent successfully",
                "request_id": req_id
            }
        else:
            logger.error(
                "[email] Failed to send email",
                extra={
                    "to": email_req.to,
                    "error": result.get("error"),
                    "request_id": req_id
                }
            )
            raise HTTPException(
                status_code=500,
                detail={
                    "success": False,
                    "error_code": "EMAIL_SEND_FAILED",
                    "message": result.get("error", "Failed to send email"),
                    "transaction_id": result.get("transaction_id"),
                    "request_id": req_id
                }
            )
            
    except HTTPException:
        raise
    except Exception as e:
        logger.error(
            "[email] Unexpected error",
            extra={"error": str(e), "request_id": req_id}
        )
        raise HTTPException(
            status_code=500,
            detail={
                "success": False,
                "error_code": "INTERNAL_ERROR",
                "message": "An unexpected error occurred",
                "request_id": req_id
            }
        )


@router.post("/email/send-bulk")
@router.post("/email/send-bulk/")
async def send_bulk_email(request: Request):
    """Send multiple emails concurrently via Splitter API.
    
    Request Body (JSON):
        {
            "emails": [
                {
                    "to": "user1@example.com",
                    "subject": "Email 1",
                    "html_content": "<p>Message 1</p>"
                },
                {
                    "to": "user2@example.com",
                    "subject": "Email 2",
                    "html_content": "<p>Message 2</p>"
                }
            ],
            "app_name": "MF_UAT"            // optional
        }
    
    Response:
        {
            "success": true,
            "results": [
                {"to": "user1@example.com", "success": true, "transaction_id": "txn_1"},
                {"to": "user2@example.com", "success": false, "error": "Invalid email"}
            ],
            "total": 2,
            "sent": 1,
            "failed": 1
        }
    """
    req_id = request_id_var.get(None) or "-"
    config = _get_splitter_config()
    
    try:
        form = await request.json()
    except Exception as e:
        logger.error(
            "[email-bulk] Invalid JSON request",
            extra={"error": str(e), "request_id": req_id}
        )
        raise HTTPException(
            status_code=400,
            detail={
                "success": False,
                "error_code": "INVALID_JSON",
                "message": "Invalid JSON in request body",
                "request_id": req_id
            }
        )
    
    if not form.get("emails"):
        logger.warning(
            "[email-bulk] Missing 'emails' field",
            extra={"request_id": req_id}
        )
        raise HTTPException(
            status_code=400,
            detail={
                "success": False,
                "error_code": "MISSING_EMAILS",
                "message": "Field 'emails' is required",
                "request_id": req_id
            }
        )
    
    emails = form["emails"]
    if not isinstance(emails, list) or len(emails) == 0:
        logger.warning(
            "[email-bulk] 'emails' must be a non-empty list",
            extra={"request_id": req_id}
        )
        raise HTTPException(
            status_code=400,
            detail={
                "success": False,
                "error_code": "INVALID_EMAILS",
                "message": "Field 'emails' must be a non-empty list",
                "request_id": req_id
            }
        )
    
    logger.info(
        "[email-bulk] Sending bulk emails",
        extra={
            "count": len(emails),
            "request_id": req_id
        }
    )
    
    try:
        # Prepare email data for bulk send
        email_data = []
        for email in emails:
            if not email.get("to") or not email.get("subject") or not email.get("html_content"):
                logger.warning(
                    "[email-bulk] Invalid email entry",
                    extra={"email": email, "request_id": req_id}
                )
                continue
            email_data.append({
                "to": email.get("to"),
                "subject": email.get("subject"),
                "html_content": email.get("html_content"),
                "from_email": email.get("from_email"),
                "app_name": email.get("app_name")
            })
        
        results = await send_bulk_emails(email_data, config)
        
        # Build response
        response_results = []
        sent_count = 0
        failed_count = 0
        
        for i, result in enumerate(results):
            email_to = email_data[i].get("to", "unknown")
            if result["success"]:
                sent_count += 1
                response_results.append({
                    "to": email_to,
                    "success": True,
                    "transaction_id": result.get("transaction_id")
                })
            else:
                failed_count += 1
                response_results.append({
                    "to": email_to,
                    "success": False,
                    "error": result.get("error", "Unknown error")
                })
        
        logger.info(
            "[email-bulk] Bulk email send completed",
            extra={
                "total": len(emails),
                "sent": sent_count,
                "failed": failed_count,
                "request_id": req_id
            }
        )
        
        return {
            "success": True,
            "results": response_results,
            "total": len(emails),
            "sent": sent_count,
            "failed": failed_count,
            "request_id": req_id
        }
        
    except Exception as e:
        logger.error(
            "[email-bulk] Unexpected error",
            extra={"error": str(e), "request_id": req_id}
        )
        raise HTTPException(
            status_code=500,
            detail={
                "success": False,
                "error_code": "INTERNAL_ERROR",
                "message": "An unexpected error occurred",
                "request_id": req_id
            }
        )


@router.get("/email/status/{transaction_id}")
@router.get("/email/status/{transaction_id}/")
async def get_email_status_endpoint(transaction_id: str, request: Request):
    """Get the delivery status of a sent email.
    
    Path Parameters:
        transaction_id - The transaction ID from the send email response
    
    Response:
        {
            "success": true,
            "transaction_id": "txn_123456",
            "status": "delivered",
            "data": {...}
        }
    """
    req_id = request_id_var.get(None) or "-"
    config = _get_splitter_config()
    
    if not transaction_id:
        logger.warning(
            "[email-status] Missing transaction_id",
            extra={"request_id": req_id}
        )
        raise HTTPException(
            status_code=400,
            detail={
                "success": False,
                "error_code": "MISSING_TRANSACTION_ID",
                "message": "Transaction ID is required",
                "request_id": req_id
            }
        )
    
    logger.info(
        "[email-status] Checking email status",
        extra={
            "transaction_id": transaction_id,
            "request_id": req_id
        }
    )
    
    try:
        result = await get_email_status(
            transaction_id=transaction_id,
            config=config
        )
        
        if result["success"]:
            logger.info(
                "[email-status] Status retrieved successfully",
                extra={
                    "transaction_id": transaction_id,
                    "request_id": req_id
                }
            )
            return {
                "success": True,
                "transaction_id": transaction_id,
                "data": result.get("data"),
                "request_id": req_id
            }
        else:
            logger.error(
                "[email-status] Failed to get status",
                extra={
                    "transaction_id": transaction_id,
                    "error": result.get("error"),
                    "request_id": req_id
                }
            )
            raise HTTPException(
                status_code=500,
                detail={
                    "success": False,
                    "error_code": "STATUS_FETCH_FAILED",
                    "message": result.get("error", "Failed to get email status"),
                    "request_id": req_id
                }
            )
            
    except HTTPException:
        raise
    except Exception as e:
        logger.error(
            "[email-status] Unexpected error",
            extra={"error": str(e), "request_id": req_id}
        )
        raise HTTPException(
            status_code=500,
            detail={
                "success": False,
                "error_code": "INTERNAL_ERROR",
                "message": "An unexpected error occurred",
                "request_id": req_id
            }
        )


@router.post("/email/send-template")
@router.post("/email/send-template/")
async def send_template_email_endpoint(request: Request):
    """Send an email using a pre-configured template.
    
    Request Body (JSON):
        {
            "to": "recipient@example.com",
            "template_id": "1107176353613699520",
            "principal_entity_id": "110100001503",
            "dynamic_data": {
                "token": "V00000014",
                "url": "https://example.com"
            },
            "from_email": "sender@example.com"  // optional
        }
    
    Response:
        {
            "success": true,
            "transaction_id": "txn_123456",
            "message": "Template email sent successfully"
        }
    """
    req_id = request_id_var.get(None) or "-"
    config = _get_splitter_config()
    
    try:
        form = await request.json()
    except Exception as e:
        logger.error(
            "[email-template] Invalid JSON request",
            extra={"error": str(e), "request_id": req_id}
        )
        raise HTTPException(
            status_code=400,
            detail={
                "success": False,
                "error_code": "INVALID_JSON",
                "message": "Invalid JSON in request body",
                "request_id": req_id
            }
        )
    
    # Validate required fields
    if not form.get("to"):
        logger.warning(
            "[email-template] Missing 'to' field",
            extra={"request_id": req_id}
        )
        raise HTTPException(
            status_code=400,
            detail={
                "success": False,
                "error_code": "MISSING_TO",
                "message": "Field 'to' (recipient email) is required",
                "request_id": req_id
            }
        )
    
    if not form.get("template_id"):
        logger.warning(
            "[email-template] Missing 'template_id' field",
            extra={"request_id": req_id}
        )
        raise HTTPException(
            status_code=400,
            detail={
                "success": False,
                "error_code": "MISSING_TEMPLATE_ID",
                "message": "Field 'template_id' is required",
                "request_id": req_id
            }
        )
    
    if not form.get("principal_entity_id"):
        logger.warning(
            "[email-template] Missing 'principal_entity_id' field",
            extra={"request_id": req_id}
        )
        raise HTTPException(
            status_code=400,
            detail={
                "success": False,
                "error_code": "MISSING_PRINCIPAL_ENTITY",
                "message": "Field 'principal_entity_id' is required",
                "request_id": req_id
            }
        )
    
    # Check default sender is configured
    if not config.default_from and not form.get("from_email"):
        logger.error(
            "[email-template] No sender email configured",
            extra={"request_id": req_id}
        )
        raise HTTPException(
            status_code=500,
            detail={
                "success": False,
                "error_code": "NO_SENDER",
                "message": "No sender email configured. Set SPLITTER_DEFAULT_FROM environment variable.",
                "request_id": req_id
            }
        )
    
    # Parse request
    template_req = TemplateEmailRequest(form)
    
    logger.info(
        "[email-template] Sending template email",
        extra={
            "to": template_req.to,
            "template_id": template_req.template_id,
            "request_id": req_id
        }
    )
    
    try:
        result = await send_template_email(
            to=template_req.to,
            template_id=template_req.template_id,
            principal_entity_id=template_req.principal_entity_id,
            dynamic_data=template_req.dynamic_data,
            from_email=template_req.from_email,
            config=config
        )
        
        if result["success"]:
            logger.info(
                "[email-template] Template email sent successfully",
                extra={
                    "to": template_req.to,
                    "transaction_id": result.get("transaction_id"),
                    "request_id": req_id
                }
            )
            return {
                "success": True,
                "transaction_id": result.get("transaction_id"),
                "message": "Template email sent successfully",
                "request_id": req_id
            }
        else:
            logger.error(
                "[email-template] Failed to send template email",
                extra={
                    "to": template_req.to,
                    "error": result.get("error"),
                    "request_id": req_id
                }
            )
            raise HTTPException(
                status_code=500,
                detail={
                    "success": False,
                    "error_code": "TEMPLATE_SEND_FAILED",
                    "message": result.get("error", "Failed to send template email"),
                    "transaction_id": result.get("transaction_id"),
                    "request_id": req_id
                }
            )
            
    except HTTPException:
        raise
    except Exception as e:
        logger.error(
            "[email-template] Unexpected error",
            extra={"error": str(e), "request_id": req_id}
        )
        raise HTTPException(
            status_code=500,
            detail={
                "success": False,
                "error_code": "INTERNAL_ERROR",
                "message": "An unexpected error occurred",
                "request_id": req_id
            }
        )


# ── Helper Functions ────────────────────────────────────────────────────────────

def _create_welcome_email_html(user_name: str, user_email: str) -> str:
    """Create HTML content for a welcome email."""
    return f"""
    <!DOCTYPE html>
    <html>
    <head>
        <meta charset="UTF-8">
        <style>
            body {{ font-family: Arial, sans-serif; line-height: 1.6; color: #333; }}
            .container {{ max-width: 600px; margin: 0 auto; padding: 20px; }}
            .header {{ background: linear-gradient(135deg, #667eea 0%, #764ba2 100%); 
                       color: white; padding: 20px; border-radius: 8px 8px 0 0; }}
            .content {{ background: #f9f9f9; padding: 20px; }}
            .footer {{ text-align: center; padding: 15px; color: #666; font-size: 12px; }}
        </style>
    </head>
    <body>
        <div class="container">
            <div class="header">
                <h1>Welcome to APEX Marketplace!</h1>
            </div>
            <div class="content">
                <p>Dear <strong>{user_name}</strong>,</p>
                <p>Thank you for registering with APEX Marketplace. We're excited to have you on board!</p>
                <p>With your new account, you can:</p>
                <ul>
                    <li>Create and manage your own AI agents</li>
                    <li>Upload and share your custom models</li>
                    <li>Access a wide range of pre-built agents</li>
                    <li>Join our community of AI enthusiasts</li>
                </ul>
                <p>Get started by exploring our features and creating your first agent today!</p>
                <p>Best regards,<br>The APEX Team</p>
            </div>
            <div class="footer">
                &copy; 2026 APEX Marketplace. All rights reserved.<br>
                This is an automated message. Please do not reply directly to this email.
            </div>
        </div>
    </body>
    </html>
    """


def _create_notification_email_html(message: str, title: str = "Notification") -> str:
    """Create HTML content for a notification email."""
    return f"""
    <!DOCTYPE html>
    <html>
    <head>
        <meta charset="UTF-8">
        <style>
            body {{ font-family: Arial, sans-serif; line-height: 1.6; color: #333; }}
            .container {{ max-width: 600px; margin: 0 auto; padding: 20px; }}
            .header {{ background: linear-gradient(135deg, #667eea 0%, #764ba2 100%); 
                       color: white; padding: 20px; border-radius: 8px 8px 0 0; }}
            .content {{ background: #f9f9f9; padding: 20px; }}
            .footer {{ text-align: center; padding: 15px; color: #666; font-size: 12px; }}
        </style>
    </head>
    <body>
        <div class="container">
            <div class="header">
                <h1>{title}</h1>
            </div>
            <div class="content">
                <p>{message}</p>
                <p>This is an automated message from APEX Marketplace.</p>
            </div>
            <div class="footer">
                &copy; 2026 APEX Marketplace. All rights reserved.<br>
                This is an automated message. Please do not reply directly to this email.
            </div>
        </div>
    </body>
    </html>
    """


def _create_agent_upload_notification_html(
    user_name: str,
    agent_name: str,
    agent_id: int,
    upload_timestamp: str
) -> str:
    """Create HTML content for an agent upload notification email."""
    return f"""
    <!DOCTYPE html>
    <html>
    <head>
        <meta charset="UTF-8">
        <style>
            body {{ font-family: Arial, sans-serif; line-height: 1.6; color: #333; }}
            .container {{ max-width: 600px; margin: 0 auto; padding: 20px; }}
            .header {{ background: linear-gradient(135deg, #667eea 0%, #764ba2 100%); 
                       color: white; padding: 20px; border-radius: 8px 8px 0 0; }}
            .content {{ background: #f9f9f9; padding: 20px; }}
            .info-table {{ width: 100%; border-collapse: collapse; margin: 20px 0; }}
            .info-table th, .info-table td {{ border: 1px solid #ddd; padding: 12px; text-align: left; }}
            .info-table th {{ background: #667eea; color: white; }}
            .footer {{ text-align: center; padding: 15px; color: #666; font-size: 12px; }}
        </style>
    </head>
    <body>
        <div class="container">
            <div class="header">
                <h1>New Agent Uploaded</h1>
            </div>
            <div class="content">
                <p>A new agent has been uploaded to the APEX Marketplace.</p>
                
                <table class="info-table">
                    <tr>
                        <th>User</th>
                        <td>{user_name}</td>
                    </tr>
                    <tr>
                        <th>Agent Name</th>
                        <td>{agent_name}</td>
                    </tr>
                    <tr>
                        <th>Agent ID</th>
                        <td>{agent_id}</td>
                    </tr>
                    <tr>
                        <th>Upload Time</th>
                        <td>{upload_timestamp}</td>
                    </tr>
                </table>
                
                <p>Please review the agent in the admin panel.</p>
            </div>
            <div class="footer">
                &copy; 2026 APEX Marketplace. All rights reserved.<br>
                This is an automated message. Please do not reply directly to this email.
            </div>
        </div>
    </body>
    </html>
    """