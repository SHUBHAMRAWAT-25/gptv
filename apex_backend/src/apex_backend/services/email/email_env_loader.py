"""Environment variable loader for email notification configuration.

This module provides utilities to load and validate email notification
configuration from environment variables. It ensures that all required
configuration is available before attempting to send emails.

Environment Variables:
    SPLITTER_API_URL: Base URL for Splitter service (default: https://uatnotificationsplitter.nse.co.in:8060)
    SPLITTER_API_VERSION: API version to use (default: v3)
    SPLITTER_AUTH_TOKEN: Authorization token for Splitter API (required)
    SPLITTER_APP_NAME: Application name (default: MF_UAT)
    SPLITTER_DEFAULT_FROM: Default sender email address (required)
    SPLITTER_EMAIL_RECIPIENTS: Comma-separated list of recipient emails (required for notifications)
    EMAIL_RECIPIENTS: Fallback comma-separated list of recipient emails
    SPLITTER_VERIFY_SSL: Whether to verify SSL certificates (default: 1, set to 0 to disable)

Usage:
    from apex_backend.services.email.email_env_loader import load_email_config, validate_email_config
    
    # Load environment variables from .env files
    load_email_config()
    
    # Validate configuration
    config = validate_email_config()
    if config:
        print("Email configuration is valid")
    else:
        print("Email configuration is missing required values")
"""

import logging
import os
from typing import Dict, Any, Optional, List
from pathlib import Path

from apex_backend.core.logging.structured_logging import get_logger

# Configure logger
logger = get_logger("apex.email.env_loader")


def load_email_config(env_file: Optional[str] = None) -> bool:
    """Load email configuration from environment variables or .env file.
    
    This function loads environment variables from:
    1. System environment variables (highest priority)
    2. .env file in the current directory (if specified)
    3. Default values
    
    Args:
        env_file: Optional path to .env file. If None, looks for .env in current directory.
        
    Returns:
        True if configuration was loaded successfully, False otherwise.
    """
    # Default .env file path
    if env_file is None:
        env_file = ".env"
    
    # Try to load from .env file if it exists
    env_path = Path(env_file)
    if env_path.exists():
        try:
            with open(env_path, encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    # Skip empty lines and comments
                    if not line or line.startswith("#"):
                        continue
                    # Parse key=value pairs
                    if "=" in line:
                        key, _, value = line.partition("=")
                        key = key.strip()
                        value = value.strip().strip('"').strip("'")
                        # Only set if not already set (system env has priority)
                        if key and key not in os.environ:
                            os.environ[key] = value
            logger.info("Environment variables loaded from .env file", extra={"env_file": env_file})
            return True
        except Exception as e:
            logger.warning(f"Failed to load environment variables from {env_file}: {e}")
            return False
    else:
        logger.info("No .env file found, using system environment variables only", extra={"env_file": env_file})
        return True


def get_email_recipients() -> List[str]:
    """Get email recipients from environment variables.
    
    Checks in the following order:
    1. SPLITTER_EMAIL_RECIPIENTS (primary)
    2. EMAIL_RECIPIENTS (fallback)
    
    Returns:
        List of email addresses to notify.
    """
    # Primary: SPLITTER_EMAIL_RECIPIENTS
    recipients_str = os.environ.get("SPLITTER_EMAIL_RECIPIENTS", "")
    if recipients_str.strip():
        recipients = [r.strip() for r in recipients_str.split(",") if r.strip()]
        logger.info(
            "Email recipients loaded from SPLITTER_EMAIL_RECIPIENTS",
            extra={"count": len(recipients), "recipients": recipients}
        )
        return recipients
    
    # Fallback: EMAIL_RECIPIENTS
    recipients_str = os.environ.get("EMAIL_RECIPIENTS", "")
    if recipients_str.strip():
        recipients = [r.strip() for r in recipients_str.split(",") if r.strip()]
        logger.info(
            "Email recipients loaded from EMAIL_RECIPIENTS (fallback)",
            extra={"count": len(recipients), "recipients": recipients}
        )
        return recipients
    
    logger.warning("No email recipients configured")
    return []


def get_splitter_config() -> Dict[str, Any]:
    """Get Splitter email service configuration from environment variables.
    
    Returns:
        Dictionary with Splitter configuration values.
    """
    config = {
        "api_url": os.environ.get("SPLITTER_API_URL", "https://uatnotificationsplitter.nse.co.in:8060"),
        "api_version": os.environ.get("SPLITTER_API_VERSION", "v3"),
        "auth_token": os.environ.get("SPLITTER_AUTH_TOKEN", ""),
        "app_name": os.environ.get("SPLITTER_APP_NAME", "MF_UAT"),
        "default_from": os.environ.get("SPLITTER_DEFAULT_FROM", ""),
        "verify_ssl": os.environ.get("SPLITTER_VERIFY_SSL", "1").strip().lower() not in ("0", "false", "no"),
    }
    
    logger.info(
        "Splitter configuration loaded",
        extra={
            "api_url": config["api_url"],
            "api_version": config["api_version"],
            "app_name": config["app_name"],
            "default_from_set": bool(config["default_from"]),
            "verify_ssl": config["verify_ssl"]
        }
    )
    
    return config


def validate_email_config() -> Dict[str, Any]:
    """Validate email notification configuration.
    
    Checks that all required configuration is available:
    - SPLITTER_DEFAULT_FROM (sender email)
    - At least one email recipient (SPLITTER_EMAIL_RECIPIENTS or EMAIL_RECIPIENTS)
    
    Returns:
        Dictionary with configuration if valid, empty dict if invalid.
    """
    config = get_splitter_config()
    recipients = get_email_recipients()
    
    validation_errors = []
    
    # Check required configuration
    if not config["default_from"]:
        validation_errors.append("SPLITTER_DEFAULT_FROM is not set")
        logger.error("Email configuration error: SPLITTER_DEFAULT_FROM is not set")
    
    if not recipients:
        validation_errors.append("No email recipients configured (SPLITTER_EMAIL_RECIPIENTS or EMAIL_RECIPIENTS)")
        logger.error("Email configuration error: No email recipients configured")
    
    if validation_errors:
        logger.error(
            "Email configuration validation failed",
            extra={"errors": validation_errors}
        )
        return {}
    
    logger.info(
        "Email configuration validation passed",
        extra={
            "sender": config["default_from"],
            "recipients_count": len(recipients),
            "recipients": recipients
        }
    )
    
    return {
        **config,
        "recipients": recipients,
        "is_valid": True
    }


def get_email_config_summary() -> Dict[str, Any]:
    """Get a summary of email configuration for logging/debugging.
    
    Returns:
        Dictionary with email configuration summary (without sensitive data).
    """
    config = get_splitter_config()
    recipients = get_email_recipients()
    
    return {
        "api_url": config["api_url"],
        "api_version": config["api_version"],
        "app_name": config["app_name"],
        "default_from_set": bool(config["default_from"]),
        "default_from": config["default_from"] if config["default_from"] else "NOT SET",
        "auth_token_set": bool(config["auth_token"]),
        "auth_token_preview": config["auth_token"][:10] + "..." if config["auth_token"] else "NOT SET",
        "recipients_count": len(recipients),
        "recipients": recipients if recipients else "NOT CONFIGURED",
        "verify_ssl": config["verify_ssl"],
        "is_configured": bool(config["default_from"] and recipients)
    }