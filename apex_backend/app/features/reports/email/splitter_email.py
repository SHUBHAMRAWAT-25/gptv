"""Email notification service using NSE Splitter API.

This module provides functionality to send emails via the NSE Splitter service
which is accessible in the Aircap environment.

Splitter Configuration (via environment variables):
    SPLITTER_API_URL: Base URL for Splitter service (default: https://uatnotificationsplitter.nse.co.in:8060)
    SPLITTER_API_VERSION: API version to use (default: v3)
    SPLITTER_AUTH_TOKEN: Authorization token for Splitter API (required)
    # SPLITTER_SERVICE_PROVIDER: Deprecated - no longer used in v3 API
    SPLITTER_APP_NAME: Application name (default: MF_UAT)
    SPLITTER_DEFAULT_FROM: Default sender email address (required)

Usage:
    from app.features.reports.email.splitter_email import send_email
    
    result = send_email(
        to="user@example.com",
        subject="Test Email",
        html_content="<h1>Hello World</h1>",
        from_email="donotreply@nse.co.in"
    )
    
    if result["success"]:
        print(f"Email sent successfully! Transaction ID: {result['transaction_id']}")
    else:
        print(f"Failed to send email: {result['error']}")
"""

import asyncio
import logging
import os
from typing import Dict, Any, Optional, List
from dataclasses import dataclass

import httpx
from pythonjsonlogger import jsonlogger

from app.core.logging.structured_logging import get_logger

# Configure logger
logger = get_logger("apex.splitter.email")

# Default Splitter configuration
DEFAULT_SPLITTER_API_URL = "https://uatnotificationsplitter.nse.co.in:8060"
DEFAULT_SPLITTER_API_VERSION = "v3"
DEFAULT_SPLITTER_AUTH_TOKEN = ""
# SPLITTER_SERVICE_PROVIDER is deprecated in v3 API
DEFAULT_SPLITTER_APP_NAME = "MF_UAT"


@dataclass
class SplitterConfig:
    """Configuration for Splitter email service."""
    api_url: str
    api_version: str
    auth_token: str
    # service_provider: Deprecated - no longer used in v3 API
    app_name: str
    default_from: str
    
    @classmethod
    def from_env(cls) -> "SplitterConfig":
        """Create configuration from environment variables."""
        return cls(
            api_url=os.environ.get("SPLITTER_API_URL", DEFAULT_SPLITTER_API_URL),
            api_version=os.environ.get("SPLITTER_API_VERSION", DEFAULT_SPLITTER_API_VERSION),
            auth_token=os.environ.get("SPLITTER_AUTH_TOKEN", DEFAULT_SPLITTER_AUTH_TOKEN),
            # service_provider is deprecated in v3 API
            app_name=os.environ.get("SPLITTER_APP_NAME", DEFAULT_SPLITTER_APP_NAME),
            default_from=os.environ.get("SPLITTER_DEFAULT_FROM", ""),
        )


def _get_api_endpoint(config: SplitterConfig) -> str:
    """Get the full API endpoint URL based on configuration.
    
    Args:
        config: Splitter configuration object.
        
    Returns:
        Full URL for the email send endpoint.
    """
    version = config.api_version
    if version == "v1":
        return f"{config.api_url}/v1/email/send-email"
    else:  # v3 and default
        return f"{config.api_url}/v3/email/send"


def _get_auth_headers(auth_token: str) -> Dict[str, str]:
    """Get authorization headers for Splitter API.
    
    Args:
        auth_token: Authorization token string.
        
    Returns:
        Dictionary with Authorization header.
    """
    return {
        "Authorization": auth_token
    }


async def send_email(
    to: str,
    subject: str,
    html_content: str,
    from_email: Optional[str] = None,
    config: Optional[SplitterConfig] = None,
    app_name: Optional[str] = None,
    raise_on_error: bool = False
) -> Dict[str, Any]:
    """Send an email via the NSE Splitter service.
    
    This function sends an email using the Splitter API which is accessible
    in the Aircap environment. The email is sent as HTML content.
    
    Args:
        to: Recipient email address.
        subject: Email subject line.
        html_content: HTML content of the email.
        from_email: Sender email address. If not provided, uses SPLITTER_DEFAULT_FROM.
        config: Optional SplitterConfig object. If not provided, creates from env.
        app_name: Optional app name override.
        raise_on_error: If True, raise exception on failure instead of returning error dict.
        
    Returns:
        Dictionary with result information:
            - success: bool indicating if email was sent
            - transaction_id: Splitter's transaction ID if successful
            - status_code: HTTP status code
            - error: Error message if failed
            - raw_response: Raw response from Splitter API
        
    Example:
        >>> result = await send_email(
        ...     to="user@example.com",
        ...     subject="Welcome!",
        ...     html_content="<h1>Welcome to APEX</h1>",
        ...     from_email="donotreply@nse.co.in"
        ... )
        >>> if result["success"]:
        ...     print(f"Email sent! ID: {result['transaction_id']}")
    """
    if config is None:
        config = SplitterConfig.from_env()
    
    # Validate configuration
    if not config.default_from and not from_email:
        error_msg = "No sender email configured. Set SPLITTER_DEFAULT_FROM or provide from_email parameter."
        logger.error(error_msg, extra={"to": to, "subject": subject})
        if raise_on_error:
            raise ValueError(error_msg)
        return {
            "success": False,
            "error": error_msg,
            "transaction_id": None
        }
    
    sender = from_email or config.default_from
    
    # Validate required fields
    if not sender:
        error_msg = "Sender email (from) is required"
        logger.error(error_msg, extra={"to": to, "subject": subject})
        if raise_on_error:
            raise ValueError(error_msg)
        return {
            "success": False,
            "error": error_msg,
            "transaction_id": None
        }
    
    if not to:
        error_msg = "Recipient email (to) is required"
        logger.error(error_msg, extra={"from": sender, "subject": subject})
        if raise_on_error:
            raise ValueError(error_msg)
        return {
            "success": False,
            "error": error_msg,
            "transaction_id": None
        }
    
    if not subject:
        error_msg = "Email subject is required"
        logger.error(error_msg, extra={"from": sender, "to": to})
        if raise_on_error:
            raise ValueError(error_msg)
        return {
            "success": False,
            "error": error_msg,
            "transaction_id": None
        }
    
    # Prepare form data (matching Postman collection format)
    form_data = {
        "to": to,
        "subject": subject,
        "html": html_content,
        "from": sender,
        "appName": app_name or config.app_name
    }
    
    endpoint = _get_api_endpoint(config)
    headers = _get_auth_headers(config.auth_token)
    
    logger.info(
        "Sending email via Splitter",
        extra={
            "to": to,
            "from": sender,
            "subject": subject,
            "endpoint": endpoint
        }
    )
    
    # Debug: Log the full URL being called
    print(f"[SPLITTER_API_CALL] Calling Splitter API at: {endpoint}")
    print(f"[SPLITTER_API_CALL] Headers: {headers}")
    print(f"[SPLITTER_API_CALL] Form data keys: {list(form_data.keys())}")
    print(f"[SPLITTER_API_CALL] Recipient: {to}")
    print(f"[SPLITTER_API_CALL] Subject: {subject}")
    
    try:
        # Check if SSL verification should be disabled (for self-signed certificates)
        verify_ssl = os.environ.get("SPLITTER_VERIFY_SSL", "1").strip().lower() not in ("0", "false", "no")
        
        logger.info(
            "Making request to Splitter API",
            extra={
                "endpoint": endpoint,
                "headers": headers,
                "form_data_keys": list(form_data.keys()),
                "to": to,
                "from": sender,
                "subject": subject
            }
        )
        
        async with httpx.AsyncClient(timeout=30.0, verify=verify_ssl) as client:
            response = await client.post(
                endpoint,
                headers=headers,
                data=form_data
            )
            
            logger.info(
                "Received response from Splitter API",
                extra={
                    "status_code": response.status_code,
                    "response_headers": dict(response.headers),
                    "response_text": response.text[:500] if response.text else "empty",
                    "to": to,
                    "transaction_id": None
                }
            )
            
            result = {
                "success": response.status_code == 200,
                "status_code": response.status_code,
                "transaction_id": None,
                "error": None,
                "raw_response": response.text
            }
            
            if response.status_code == 200:
                try:
                    response_json = response.json()
                    # Extract transaction_id from response if available
                    if isinstance(response_json, dict):
                        result["transaction_id"] = response_json.get("transactionId") or \
                                                   response_json.get("transaction_id") or \
                                                   response_json.get("id") or \
                                                   response_json.get("messageId")
                    logger.info(
                        "Email sent successfully via Splitter",
                        extra={
                            "to": to,
                            "transaction_id": result["transaction_id"],
                            "status_code": response.status_code,
                            "from": sender,
                            "subject": subject
                        }
                    )
                except ValueError:
                    # Response is not JSON, return raw text as transaction_id
                    result["transaction_id"] = response.text.strip()
                    logger.info(
                        "Email sent successfully via Splitter (non-JSON response)",
                        extra={
                            "to": to,
                            "transaction_id": result["transaction_id"],
                            "status_code": response.status_code,
                            "from": sender,
                            "subject": subject
                        }
                    )
            else:
                error_msg = f"Splitter API returned status {response.status_code}: {response.text}"
                result["error"] = error_msg
                logger.error(
                    "Failed to send email via Splitter",
                    extra={
                        "to": to,
                        "status_code": response.status_code,
                        "error": error_msg,
                        "from": sender,
                        "subject": subject
                    }
                )
                if raise_on_error:
                    raise Exception(error_msg)
            
            return result
            
    except httpx.TimeoutException:
        error_msg = "Request to Splitter API timed out"
        logger.error(
            "Email sending timed out",
            extra={"to": to, "error": error_msg, "from": sender, "subject": subject}
        )
        if raise_on_error:
            raise Exception(error_msg)
        return {
            "success": False,
            "error": error_msg,
            "transaction_id": None
        }
    except httpx.RequestError as e:
        error_msg = f"Request error while sending email: {str(e)}"
        logger.error(
            "Request error sending email",
            extra={"to": to, "error": error_msg, "from": sender, "subject": subject}
        )
        if raise_on_error:
            raise Exception(error_msg)
        return {
            "success": False,
            "error": error_msg,
            "transaction_id": None
        }
    except Exception as e:
        error_msg = f"Unexpected error while sending email: {str(e)}"
        logger.error(
            "Unexpected error sending email",
            extra={"to": to, "error": error_msg, "from": sender, "subject": subject}
        )
        if raise_on_error:
            raise Exception(error_msg)
        return {
            "success": False,
            "error": error_msg,
            "transaction_id": None
        }


def send_email_sync(
    to: str,
    subject: str,
    html_content: str,
    from_email: Optional[str] = None,
    config: Optional[SplitterConfig] = None,
    app_name: Optional[str] = None,
    raise_on_error: bool = False
) -> Dict[str, Any]:
    """Synchronous version of send_email for use outside async contexts.
    
    Args:
        to: Recipient email address.
        subject: Email subject line.
        html_content: HTML content of the email.
        from_email: Sender email address. If not provided, uses SPLITTER_DEFAULT_FROM.
        config: Optional SplitterConfig object. If not provided, creates from env.
        app_name: Optional app name override.
        raise_on_error: If True, raise exception on failure instead of returning error dict.
        
    Returns:
        Dictionary with result information (same as send_email).
    """
    import asyncio
    
    return asyncio.run(
        send_email(
            to=to,
            subject=subject,
            html_content=html_content,
            from_email=from_email,
            config=config,
            app_name=app_name,
            raise_on_error=raise_on_error
        )
    )


async def send_bulk_emails(
    emails: List[Dict[str, Any]],
    config: Optional[SplitterConfig] = None
) -> List[Dict[str, Any]]:
    """Send multiple emails concurrently via Splitter API.
    
    Args:
        emails: List of email dictionaries with keys:
            - to: recipient email
            - subject: email subject
            - html_content: HTML content
            - from_email: optional sender
        config: Optional SplitterConfig object.
        
    Returns:
        List of result dictionaries for each email.
    """
    if config is None:
        config = SplitterConfig.from_env()
    
    tasks = [
        send_email(
            to=email.get("to"),
            subject=email.get("subject"),
            html_content=email.get("html_content"),
            from_email=email.get("from_email"),
            config=config
        )
        for email in emails
    ]
    
    return await asyncio.gather(*tasks)


async def get_email_status(
    transaction_id: str,
    config: Optional[SplitterConfig] = None
) -> Dict[str, Any]:
    """Get the delivery status of a sent email.
    
    Args:
        transaction_id: Transaction ID from send_email response.
        config: Optional SplitterConfig object.
        
    Returns:
        Dictionary with status information.
    """
    if config is None:
        config = SplitterConfig.from_env()
    
    endpoint = f"{config.api_url}/v3/email/status/{transaction_id}"
    headers = _get_auth_headers(config.auth_token)
    
    logger.info(
        "Checking email delivery status",
        extra={
            "transaction_id": transaction_id,
            "endpoint": endpoint
        }
    )
    
    try:
        # Check if SSL verification should be disabled (for self-signed certificates)
        verify_ssl = os.environ.get("SPLITTER_VERIFY_SSL", "1").strip().lower() not in ("0", "false", "no")
        
        async with httpx.AsyncClient(timeout=10.0, verify=verify_ssl) as client:
            response = await client.get(endpoint, headers=headers)
            
            result = {
                "success": response.status_code == 200,
                "status_code": response.status_code,
                "raw_response": response.text
            }
            
            if response.status_code == 200:
                try:
                    response_json = response.json()
                    result["data"] = response_json
                    logger.info(
                        "Email status retrieved successfully",
                        extra={
                            "transaction_id": transaction_id,
                            "status": response_json
                        }
                    )
                except ValueError:
                    result["data"] = {"raw": response.text}
            else:
                error_msg = f"Status API returned status {response.status_code}: {response.text}"
                result["error"] = error_msg
                logger.error(
                    "Failed to get email status",
                    extra={
                        "transaction_id": transaction_id,
                        "status_code": response.status_code
                    }
                )
            
            return result
            
    except Exception as e:
        error_msg = f"Error getting email status: {str(e)}"
        logger.error(
            "Error getting email status",
            extra={"transaction_id": transaction_id, "error": error_msg}
        )
        return {
            "success": False,
            "error": error_msg,
            "transaction_id": transaction_id
        }


async def send_template_email(
    to: str,
    template_id: str,
    principal_entity_id: str,
    dynamic_data: Optional[Dict[str, Any]] = None,
    from_email: Optional[str] = None,
    config: Optional[SplitterConfig] = None
) -> Dict[str, Any]:
    """Send an email using a pre-configured template.
    
    Args:
        to: Recipient email address.
        template_id: ID of the pre-configured template.
        principal_entity_id: Principal entity ID for DLT registration.
        dynamic_data: Optional dictionary of dynamic values for the template.
        from_email: Sender email address.
        config: Optional SplitterConfig object.
        
    Returns:
        Dictionary with result information.
    """
    if config is None:
        config = SplitterConfig.from_env()
    
    sender = from_email or config.default_from
    
    # Build message body with template
    message_body = {
        "messages": [{
            "regional": {
                "indiaDlt": {
                    "contentTemplateId": template_id,
                    "principalEntityId": principal_entity_id
                }
            },
            "destinations": [{
                "to": to
            }],
            "from": sender,
            "text": ""  # Template will be used instead
        }]
    }
    
    # Add dynamic data if provided
    if dynamic_data:
        message_body["messages"][0]["dynamicData"] = dynamic_data
    
    endpoint = _get_api_endpoint(config)
    headers = _get_auth_headers(config.auth_token)
    headers["Content-Type"] = "application/json"
    
    logger.info(
        "Sending template email via Splitter",
        extra={
            "to": to,
            "template_id": template_id,
            "endpoint": endpoint
        }
    )
    
    try:
        # Check if SSL verification should be disabled (for self-signed certificates)
        verify_ssl = os.environ.get("SPLITTER_VERIFY_SSL", "1").strip().lower() not in ("0", "false", "no")
        
        async with httpx.AsyncClient(timeout=30.0, verify=verify_ssl) as client:
            response = await client.post(
                endpoint,
                headers=headers,
                json=message_body
            )
            
            result = {
                "success": response.status_code == 200,
                "status_code": response.status_code,
                "transaction_id": None,
                "error": None,
                "raw_response": response.text
            }
            
            if response.status_code == 200:
                try:
                    response_json = response.json()
                    if isinstance(response_json, dict):
                        result["transaction_id"] = response_json.get("transactionId") or \
                                                   response_json.get("transaction_id") or \
                                                   response_json.get("id")
                except ValueError:
                    result["transaction_id"] = response.text.strip()
                
                logger.info(
                    "Template email sent successfully",
                    extra={
                        "to": to,
                        "transaction_id": result["transaction_id"]
                    }
                )
            else:
                error_msg = f"Template email API returned status {response.status_code}: {response.text}"
                result["error"] = error_msg
                logger.error(
                    "Failed to send template email",
                    extra={
                        "to": to,
                        "status_code": response.status_code
                    }
                )
            
            return result
            
    except Exception as e:
        error_msg = f"Error sending template email: {str(e)}"
        logger.error(
            "Error sending template email",
            extra={"to": to, "error": error_msg}
        )
        return {
            "success": False,
            "error": error_msg,
            "transaction_id": None
        }