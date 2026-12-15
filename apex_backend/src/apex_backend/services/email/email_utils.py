"""Email notification utilities for APEX marketplace.

This module provides functionality to send email notifications for various
marketplace events, particularly agent uploads.

Email Configuration (via environment variables):
    SMTP_HOST: SMTP server hostname (default: smtp.office365.com)
    SMTP_PORT: SMTP server port (default: 587 for TLS)
    SMTP_USERNAME: SMTP username/email (required)
    SMTP_PASSWORD: SMTP password or app password (required)
    SENDER_EMAIL: Sender email address (defaults to SMTP_USERNAME)
    EMAIL_RECIPIENTS: Comma-separated list of recipient emails (required)

Usage:
    from apex_backend.services.email.email_utils import send_agent_upload_notification
    
    result = send_agent_upload_notification(
        user_name="john.doe",
        agent_id=123,
        agent_name="My Agent",
        upload_timestamp=datetime.utcnow(),
        metadata={
            'filename': 'agent.yaml',
            'category': 'data_processing',
            'tags': 'tag1,tag2'
        }
    )
"""

import logging
import os
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from datetime import datetime
from typing import Dict, Any, Optional, List

from apex_backend.core.logging.structured_logging import get_logger

# Configure logger
logger = get_logger("apex.email")

# Default SMTP configuration for Office 365
DEFAULT_SMTP_HOST = "smtp.office365.com"
DEFAULT_SMTP_PORT = 587


def _get_recipients() -> List[str]:
    """Get email recipients from environment variable.
    
    Returns:
        List of email addresses to notify.
    """
    recipients_str = os.environ.get("EMAIL_RECIPIENTS", "")
    if not recipients_str.strip():
        logger.warning("EMAIL_RECIPIENTS not configured - email notifications disabled")
        return []
    
    return [r.strip() for r in recipients_str.split(",") if r.strip()]


def _get_smtp_config() -> Dict[str, Any]:
    """Get SMTP configuration from environment variables.
    
    Returns:
        Dictionary with SMTP configuration values.
    """
    config = {
        "host": os.environ.get("SMTP_HOST", DEFAULT_SMTP_HOST),
        "port": int(os.environ.get("SMTP_PORT", str(DEFAULT_SMTP_PORT))),
        "username": os.environ.get("SMTP_USERNAME"),
        "password": os.environ.get("SMTP_PASSWORD"),
        "sender": os.environ.get("SENDER_EMAIL") or os.environ.get("SMTP_USERNAME"),
    }
    
    # Validate required fields
    missing = [k for k, v in config.items() if not v]
    if missing:
        logger.warning(f"SMTP configuration missing: {', '.join(missing)}")
        return {}
    
    return config


def _create_email_message(
    user_name: str,
    agent_id: int,
    agent_name: str,
    upload_timestamp: datetime,
    metadata: Dict[str, Any]
) -> MIMEMultipart:
    """Create the email message content.
    
    Args:
        user_name: Name of the user who uploaded the agent.
        agent_id: Database ID of the uploaded agent.
        agent_name: Name of the agent.
        upload_timestamp: When the agent was uploaded.
        metadata: Additional agent metadata (filename, category, tags, etc.).
    
    Returns:
        MIMEMultipart email message ready to send.
    """
    recipients = _get_recipients()
    if not recipients:
        raise ValueError("No email recipients configured")
    
    config = _get_smtp_config()
    if not config:
        raise ValueError("SMTP configuration incomplete")
    
    # Create message
    msg = MIMEMultipart()
    msg["From"] = config["sender"]
    msg["To"] = ", ".join(recipients)
    msg["Subject"] = f"[APEX Marketplace] New Agent Uploaded: {agent_name}"
    
    # Build HTML body
    html_content = f"""
<!DOCTYPE html>
<html>
<head>
    <meta charset="UTF-8">
    <style>
        body {{ font-family: Arial, sans-serif; line-height: 1.6; color: #333; }}
        .container {{ max-width: 600px; margin: 0 auto; padding: 20px; }}
        .header {{ background: linear-gradient(135deg, #667eea 0%, #764ba2 100%); 
                   color: white; padding: 20px; border-radius: 8px 8px 0 0; }}
        .header h1 {{ margin: 0; font-size: 24px; }}
        .content {{ background: #f9f9f9; padding: 20px; }}
        .info-table {{ width: 100%; border-collapse: collapse; margin: 20px 0; }}
        .info-table th, .info-table td {{ border: 1px solid #ddd; padding: 12px; text-align: left; }}
        .info-table th {{ background: #667eea; color: white; }}
        .info-table tr:nth-child(even) {{ background: #f2f2f2; }}
        .footer {{ text-align: center; padding: 15px; color: #666; font-size: 12px; }}
        .highlight {{ background: #fff3cd; padding: 5px 10px; border-radius: 3px; }}
    </style>
</head>
<body>
    <div class="container">
        <div class="header">
            <h1>New Agent Upload Notification</h1>
        </div>
        <div class="content">
            <p>A new agent has been uploaded to the APEX Marketplace and is pending review.</p>
            
            <table class="info-table">
                <tr>
                    <th>User Information</th>
                    <td><strong>{user_name}</strong></td>
                </tr>
                <tr>
                    <th>Upload Timestamp</th>
                    <td>{upload_timestamp.strftime('%Y-%m-%d %H:%M:%S')} UTC</td>
                </tr>
                <tr>
                    <th>Agent Details</th>
                    <td><span class="highlight">{agent_name}</span></td>
                </tr>
                <tr>
                    <th>Agent ID</th>
                    <td>{agent_id}</td>
                </tr>
                <tr>
                    <th>Upload Source</th>
                    <td>Marketplace Web Interface</td>
                </tr>
                <tr>
                    <th>YAML Filename</th>
                    <td>{metadata.get('filename', 'N/A')}</td>
                </tr>
                <tr>
                    <th>Category</th>
                    <td>{metadata.get('category', 'N/A')}</td>
                </tr>
                <tr>
                    <th>Tags</th>
                    <td>{metadata.get('tags', 'N/A')}</td>
                </tr>
                <tr>
                    <th>Status</th>
                    <td><span class="highlight">Pending Review</span></td>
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
    
    msg.attach(MIMEText(html_content, "html"))
    return msg


def send_agent_upload_notification(
    user_name: str,
    agent_id: int,
    agent_name: str,
    upload_timestamp: datetime,
    metadata: Dict[str, Any]
) -> bool:
    """Send email notification when an agent is uploaded.
    
    This function sends a notification email to designated recipients
    whenever a new agent is uploaded to the marketplace. The email includes:
    - User's name who uploaded the agent
    - Agent ID and name
    - Upload timestamp
    - YAML filename
    - Category and tags
    - Status (pending review)
    
    Args:
        user_name: Name of the user who uploaded the agent (login_id).
        agent_id: Database ID of the uploaded agent.
        agent_name: Name of the agent being uploaded.
        upload_timestamp: When the agent was uploaded (UTC).
        metadata: Dictionary containing additional metadata:
            - filename: YAML filename
            - category: Agent category
            - tags: Comma-separated tags
            - Any other relevant metadata
    
    Returns:
        True if email was sent successfully, False otherwise.
    
    Example:
        >>> result = send_agent_upload_notification(
        ...     user_name="john.doe",
        ...     agent_id=123,
        ...     agent_name="Data Processor",
        ...     upload_timestamp=datetime.utcnow(),
        ...     metadata={
        ...         'filename': 'data-processor.yaml',
        ...         'category': 'data_processing',
        ...         'tags': 'data,processor,etl'
        ...     }
        ... )
        >>> if result:
        ...     print("Email sent successfully!")
    """
    try:
        # Validate configuration
        recipients = _get_recipients()
        if not recipients:
            logger.warning(
                "Email notification skipped - no recipients configured",
                extra={"user": user_name, "agent_id": agent_id, "agent_name": agent_name}
            )
            return False
        
        config = _get_smtp_config()
        if not config:
            logger.warning(
                "Email notification skipped - SMTP not configured",
                extra={"user": user_name, "agent_id": agent_id, "agent_name": agent_name}
            )
            return False
        
        # Create email message
        msg = _create_email_message(user_name, agent_id, agent_name, upload_timestamp, metadata)
        
        # Send email
        with smtplib.SMTP(config["host"], config["port"]) as server:
            server.starttls()  # Secure the connection
            server.login(config["username"], config["password"])
            server.send_message(msg)
        
        logger.info(
            "Agent upload notification email sent successfully",
            extra={
                "user": user_name,
                "agent_id": agent_id,
                "agent_name": agent_name,
                "recipients": len(recipients)
            }
        )
        return True
        
    except smtplib.SMTPAuthenticationError as e:
        logger.error(
            "SMTP authentication failed - check credentials",
            extra={"error": str(e), "user": user_name, "agent_id": agent_id}
        )
        return False
        
    except smtplib.SMTPException as e:
        logger.error(
            "SMTP error while sending email",
            extra={"error": str(e), "user": user_name, "agent_id": agent_id}
        )
        return False
        
    except Exception as e:
        logger.error(
            "Failed to send email notification",
            extra={"error": str(e), "user": user_name, "agent_id": agent_id}
        )
        return False


def send_agent_status_change_notification(
    agent_id: int,
    agent_name: str,
    status: str,
    changed_by: str,
    review_notes: str,
    user_name: str
) -> bool:
    """Send email notification when an agent's status changes (approved/rejected).
    
    Args:
        agent_id: Database ID of the agent.
        agent_name: Name of the agent.
        status: New status ('approved' or 'rejected').
        changed_by: Username of the admin who made the change.
        review_notes: Review remarks provided by the admin.
        user_name: Original uploader's username.
    
    Returns:
        True if email was sent successfully, False otherwise.
    """
    try:
        recipients = _get_recipients()
        if not recipients:
            logger.warning(
                "Status change notification skipped - no recipients configured",
                extra={"agent_id": agent_id, "agent_name": agent_name, "status": status}
            )
            return False
        
        config = _get_smtp_config()
        if not config:
            logger.warning(
                "Status change notification skipped - SMTP not configured",
                extra={"agent_id": agent_id, "agent_name": agent_name, "status": status}
            )
            return False
        
        # Create message
        msg = MIMEMultipart()
        msg["From"] = config["sender"]
        msg["To"] = ", ".join(recipients)
        
        if status == "approved":
            msg["Subject"] = f"[APEX Marketplace] Agent Approved: {agent_name}"
        else:
            msg["Subject"] = f"[APEX Marketplace] Agent Rejected: {agent_name}"
        
        # Build HTML body
        status_emoji = "APPROVED" if status == "approved" else "REJECTED"
        status_text = "APPROVED" if status == "approved" else "REJECTED"
        html_content = f"""
<!DOCTYPE html>
<html>
<head>
    <meta charset="UTF-8">
    <style>
        body {{ font-family: Arial, sans-serif; line-height: 1.6; color: #333; }}
        .container {{ max-width: 600px; margin: 0 auto; padding: 20px; }}
        .header {{ background: linear-gradient(135deg, #667eea 0%, #764ba2 100%); 
                   color: white; padding: 20px; border-radius: 8px 8px 0 0; }}
        .header h1 {{ margin: 0; font-size: 24px; }}
        .content {{ background: #f9f9f9; padding: 20px; }}
        .info-table {{ width: 100%; border-collapse: collapse; margin: 20px 0; }}
        .info-table th, .info-table td {{ border: 1px solid #ddd; padding: 12px; text-align: left; }}
        .info-table th {{ background: #667eea; color: white; }}
        .status-approved {{ color: #28a745; font-weight: bold; }}
        .status-rejected {{ color: #dc3545; font-weight: bold; }}
        .footer {{ text-align: center; padding: 15px; color: #666; font-size: 12px; }}
    </style>
</head>
<body>
    <div class="container">
        <div class="header">
            <h1>{status_emoji}</h1>
        </div>
        <div class="content">
            <p>The agent has been <strong>{status}</strong> by {changed_by}.</p>
            
            <table class="info-table">
                <tr>
                    <th>Agent Name</th>
                    <td><strong>{agent_name}</strong></td>
                </tr>
                <tr>
                    <th>Agent ID</th>
                    <td>{agent_id}</td>
                </tr>
                <tr>
                    <th>Original Uploader</th>
                    <td>{user_name}</td>
                </tr>
                <tr>
                    <th>Status</th>
                    <td class="status-{status}">{status.upper()}</td>
                </tr>
                <tr>
                    <th>Changed By</th>
                    <td>{changed_by}</td>
                </tr>
                <tr>
                    <th>Review Notes</th>
                    <td>{review_notes if review_notes else 'N/A'}</td>
                </tr>
            </table>
            
            <p><em>This is an automated notification from APEX Marketplace.</em></p>
        </div>
        <div class="footer">
            &copy; 2026 APEX Marketplace. All rights reserved.
        </div>
    </div>
</body>
</html>
"""
        
        msg.attach(MIMEText(html_content, "html"))
        
        # Send email
        with smtplib.SMTP(config["host"], config["port"]) as server:
            server.starttls()
            server.login(config["username"], config["password"])
            server.send_message(msg)
        
        logger.info(
            f"Agent {status} notification email sent successfully",
            extra={
                "agent_id": agent_id,
                "agent_name": agent_name,
                "status": status,
                "changed_by": changed_by
            }
        )
        return True
        
    except Exception as e:
        logger.error(
            f"Failed to send {status} notification email",
            extra={"error": str(e), "agent_id": agent_id, "status": status}
        )
        return False