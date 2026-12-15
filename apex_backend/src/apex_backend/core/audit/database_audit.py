"""Database Audit Module for Feature Access Tracking.

This module provides functionality to log feature access events to the
APEX_MAILT table in the Oracle database for reporting purposes.

Features:
- Log feature access events (NSE_GPT, OCR, MARKETPLACE, HELPDESK)
- Store user_id, feature_name, timestamp, and created_at
- Use COUNT(DISTINCT user_id) for daily aggregation
"""

from __future__ import annotations

import logging
import os
import threading
from datetime import datetime
from typing import Optional

import oracledb
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from apex_backend.core.logging.structured_logging import get_logger

# Configure logging
_logger = get_logger("apex.database_audit")

# Database configuration - use Oracle for production
# Try MAIL_TRIGGER_DATABASE_URL first, then construct from individual Oracle config
DATABASE_URL = os.environ.get("MAIL_TRIGGER_DATABASE_URL")

if not DATABASE_URL:
    # Construct Oracle URL from individual environment variables
    oracle_host = os.environ.get("ORACLE_HOST", "172.17.180.88")
    oracle_port = os.environ.get("ORACLE_PORT", "1541")
    oracle_service_name = os.environ.get("ORACLE_SERVICE_NAME", "apexdb2")
    oracle_user = os.environ.get("ORACLE_USER", "apexdb1")
    oracle_password = os.environ.get("ORACLE_PASSWORD", "")
    
    # Construct Oracle connection URL
    DATABASE_URL = f"oracle+oracledb://{oracle_user}:{oracle_password}@{oracle_host}:{oracle_port}/?service_name={oracle_service_name}"
    _logger.info(f"Constructed Oracle URL from environment variables")

_is_oracle = True  # Always use Oracle for feature audit logging
print(DATABASE_URL)
# Initialize oracledb thick mode if using Oracle
if _is_oracle:
    try:
        if not hasattr(oracledb, 'thick_mode_initialized'):
            oracledb.init_oracle_client()
            oracledb.thick_mode_initialized = True
            _logger.info("oracledb initialized in thick mode for national character set support")
    except Exception as e:
        _logger.warning(f"Failed to initialize oracledb thick mode: {e}")

# Create engine and session
_engine = None
_SessionLocal = None
_engine_lock = threading.Lock()
_engine_ready = False


def _create_engine():
    """Create SQLAlchemy engine for Oracle database."""
    global _engine, _SessionLocal
    
    if not DATABASE_URL:
        return None
    
    kwargs = {
        "echo": False,
        "pool_size": 5,
        "max_overflow": 10,
        "pool_timeout": 30,
        "pool_recycle": 1800,
    }
    
    if _is_oracle:
        kwargs.update({
            "pool_size": 5,
            "max_overflow": 10,
            "pool_timeout": 30,
            "pool_recycle": 1800,
        })
    
    try:
        _engine = create_engine(DATABASE_URL, **kwargs)
        _SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=_engine)
        _logger.info("Database engine created successfully")
        return _engine
    except Exception as e:
        _logger.error(f"Failed to create database engine: {e}")
        return None


def _get_engine():
    """Get or create the database engine."""
    global _engine, _engine_ready
    
    if not DATABASE_URL:
        return None
    
    with _engine_lock:
        if _engine_ready and _engine:
            return _engine
        
        if _engine is None:
            _engine = _create_engine()
        
        if _engine:
            _engine_ready = True
        
        return _engine


def _get_session():
    """Get a database session."""
    engine = _get_engine()
    if engine is None:
        return None
    
    try:
        return _SessionLocal()
    except Exception as e:
        _logger.error(f"Failed to create database session: {e}")
        return None


def _probe_connect() -> bool:
    """Probe database connection."""
    engine = _get_engine()
    if engine is None:
        return False
    
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1 FROM DUAL"))
        return True
    except Exception as exc:
        _logger.warning(f"Database connection probe failed: {exc}")
        return False


def ensure_database_ready() -> bool:
    """Ensure database connection is ready."""
    _logger.info(f"ensure_database_ready: DATABASE_URL={DATABASE_URL is not None}")
    if not DATABASE_URL:
        _logger.warning("MAIL_TRIGGER_DATABASE_URL not set - feature audit logging disabled")
        return False
    
    engine = _get_engine()
    if engine is None:
        return False
    
    if not _is_oracle:
        # For non-Oracle databases, just check if engine exists
        return True
    
    # For Oracle, verify connection
    _logger.info("Probing Oracle database connection...")
    if not _probe_connect():
        _logger.error("Mail Trigger Oracle database unreachable")
        return False
    
    _logger.info("Oracle database connection verified")
    return True


_feature_audit_flag: Optional[bool] = None


def _feature_audit_enabled() -> bool:
    """True when FEATURE_AUDIT_ENABLED is on (1/true/yes). Default off for local dev."""
    global _feature_audit_flag
    if _feature_audit_flag is not None:
        return _feature_audit_flag
    raw = (os.environ.get("FEATURE_AUDIT_ENABLED") or "0").strip().lower()
    _feature_audit_flag = raw in ("1", "true", "yes", "on")
    if not _feature_audit_flag:
        _logger.info("Feature audit disabled (FEATURE_AUDIT_ENABLED=%s)", raw or "0")
    return _feature_audit_flag


def _decode_jwt_user_id(token: str) -> Optional[str]:
    """
    Decode a JWT token to extract the user ID (sub claim).

    Args:
        token: JWT token string

    Returns:
        User ID from token's 'sub' claim, or None if invalid
    """
    try:
        from apex_backend.addons.auth.jwt_auth import base64_url_decode
        import json

        parts = token.split(".")
        _logger.info(f"JWT parts: {len(parts)} parts, lengths: {[len(p) for p in parts]}")
        if len(parts) != 3:
            _logger.warning(f"JWT token does not have 3 parts, has {len(parts)} parts")
            return None

        # Decode the payload (second part) without signature verification
        # This allows us to extract the user_id even if the token is invalid
        try:
            payload_json = base64_url_decode(parts[1])
            _logger.info(f"Decoded payload JSON: {payload_json[:200]}...")
            payload = json.loads(payload_json)
            _logger.info(f"JWT payload decoded: {payload}")
        except (ValueError, UnicodeDecodeError, json.JSONDecodeError) as e:
            _logger.warning(f"JWT payload decoding failed: {e}, token parts: {parts}")
            return None

        # Try to get user_id from various claims
        user_id = payload.get("sub") or payload.get("user_id") or payload.get("login_id")
        if user_id:
            _logger.info(f"Found user_id in JWT: {user_id}")
            return str(user_id)

        _logger.warning(f"No user_id found in JWT payload: {payload}")

    except Exception as e:
        _logger.warning(f"JWT decoding failed for token: {str(e)}", exc_info=True)
    return None

def log_feature_access(user_id: str, feature_name: str) -> bool:
    """Log a feature access event to the APEX_MAILT table.
    
    Args:
        user_id: The user identifier (can be a JWT token or plain user ID)
        feature_name: The feature name (NSE_GPT, OCR, MARKETPLACE, HELPDESK)
    
    Returns:
        True if successful, False otherwise
    """
    if not _feature_audit_enabled():
        return True

    # Decode JWT token if user_id looks like a JWT
    original_user_id = user_id
    # JWT detection: check for JWT-like pattern (starts with eyJ, has 3 parts separated by dots)
    # Removed length check as JWT tokens can vary in length
    _logger.info(f"Checking user_id for JWT: length={len(str(user_id))}, starts_with_eyJ={str(user_id).startswith('eyJ')}, dots={str(user_id).count('.')}, value={str(user_id)[:80]}...")
    if (user_id and
        str(user_id).startswith('eyJ') and
        str(user_id).count('.') == 2):
        _logger.info(f"Attempting to decode JWT user_id: {str(user_id)[:50]}...")
        decoded_user_id = _decode_jwt_user_id(str(user_id))
        if decoded_user_id:
            _logger.info(f"Decoded JWT user_id: {str(user_id)[:30]}... -> {decoded_user_id}")
            user_id = decoded_user_id
        else:
            _logger.warning(f"JWT decoding failed for user_id: {str(user_id)[:50]}... - will use original user_id")
    else:
        _logger.info(f"user_id does not match JWT pattern, using as-is: {str(user_id)[:100]}...")
    
    _logger.info(f"log_feature_access called: user_id={user_id}, feature_name={feature_name} (original: {str(original_user_id)[:50]}...)")
    if not ensure_database_ready():
        _logger.error("Database not ready - feature access not logged")
        return False
    
    # Database is ready, proceed with validation
    
    # Validate inputs
    if not user_id or not feature_name:
        _logger.warning("user_id and feature_name are required")
        return False
    
    # Normalize feature name
    feature_upper = feature_name.upper().strip()
    valid_features = {"NSE_GPT", "OCR", "MARKETPLACE", "HELPDESK"}
    
    if feature_upper not in valid_features:
        _logger.warning(f"Invalid feature_name: {feature_name}. Must be one of: {valid_features}")
        return False
    
    session = None
    try:
        session = _get_session()
        if session is None:
            _logger.error("Failed to get database session")
            return False
        
        _logger.info(f"Inserting into apex_mailt: user_id={user_id}, feature_name={feature_upper}")
        
        # Insert the feature access event into APEX_MAILT table
        # Using raw SQL for Oracle compatibility
        session.execute(text("""
            INSERT INTO apex_mailt (user_id, feature_name, timestamp, created_at)
            VALUES (:user_id, :feature_name, :timestamp, :created_at)
        """), {
            "user_id": user_id,
            "feature_name": feature_upper,
            "timestamp": datetime.utcnow(),
            "created_at": datetime.utcnow()
        })
        
        session.commit()
        _logger.info(f"Feature access logged: user_id={user_id}, feature={feature_upper}")
        return True
        
    except Exception as e:
        _logger.error(f"Failed to log feature access: {e}", exc_info=True)
        if session:
            try:
                session.rollback()
            except Exception:
                pass
        return False
        
    finally:
        if session:
            try:
                session.close()
            except Exception:
                pass


def get_daily_feature_counts() -> dict:
    """Get daily feature user counts using COUNT(DISTINCT user_id).
    
    Returns:
        Dictionary with feature counts for today
    """
    if not ensure_database_ready():
        return {
            "date": datetime.utcnow().strftime("%Y-%m-%d"),
            "total_nsegpt_users": 0,
            "total_ocr_users": 0,
            "total_marketplace_users": 0,
            "total_helpdesk_users": 0
        }
    
    session = None
    try:
        session = _get_session()
        if session is None:
            return {
                "date": datetime.utcnow().strftime("%Y-%m-%d"),
                "total_nsegpt_users": 0,
                "total_ocr_users": 0,
                "total_marketplace_users": 0,
                "total_helpdesk_users": 0
            }
        
        # Query for daily feature counts using COUNT(DISTINCT user_id) from APEX_MAILT
        result = session.execute(text("""
            SELECT
                TRUNC(timestamp) as access_date,
                COUNT(DISTINCT CASE WHEN feature_name = 'NSE_GPT' THEN user_id END) as nsegpt_users,
                COUNT(DISTINCT CASE WHEN feature_name = 'OCR' THEN user_id END) as ocr_users,
                COUNT(DISTINCT CASE WHEN feature_name = 'MARKETPLACE' THEN user_id END) as marketplace_users,
                COUNT(DISTINCT CASE WHEN feature_name = 'HELPDESK' THEN user_id END) as helpdesk_users
            FROM apex_mailt
            WHERE TRUNC(timestamp) = TRUNC(SYSDATE)
            GROUP BY TRUNC(timestamp)
        """))
        
        row = result.fetchone()
        if row:
            return {
                "date": row.access_date.strftime("%Y-%m-%d") if row.access_date else datetime.utcnow().strftime("%Y-%m-%d"),
                "total_nsegpt_users": row.nsegpt_users or 0,
                "total_ocr_users": row.ocr_users or 0,
                "total_marketplace_users": row.marketplace_users or 0,
                "total_helpdesk_users": row.helpdesk_users or 0
            }
        
        return {
            "date": datetime.utcnow().strftime("%Y-%m-%d"),
            "total_nsegpt_users": 0,
            "total_ocr_users": 0,
            "total_marketplace_users": 0,
            "total_helpdesk_users": 0
        }
        
    except Exception as e:
        _logger.error(f"Failed to get daily feature counts: {e}")
        return {
            "date": datetime.utcnow().strftime("%Y-%m-%d"),
            "total_nsegpt_users": 0,
            "total_ocr_users": 0,
            "total_marketplace_users": 0,
            "total_helpdesk_users": 0
        }
        
    finally:
        if session:
            try:
                session.close()
            except Exception:
                pass


def get_feature_access_summary(start_date: Optional[datetime] = None, end_date: Optional[datetime] = None) -> list:
    """Get feature access summary for a date range.
    
    Args:
        start_date: Start date for the summary (default: 7 days ago)
        end_date: End date for the summary (default: today)
    
    Returns:
        List of daily summaries with feature counts
    """
    if not ensure_database_ready():
        return []
    
    if start_date is None:
        start_date = datetime.utcnow().date()
    
    session = None
    try:
        session = _get_session()
        if session is None:
            return []
        
        # Query for daily feature counts from APEX_MAILT
        result = session.execute(text("""
            SELECT
                TRUNC(timestamp) as access_date,
                COUNT(DISTINCT CASE WHEN feature_name = 'NSE_GPT' THEN user_id END) as nsegpt_users,
                COUNT(DISTINCT CASE WHEN feature_name = 'OCR' THEN user_id END) as ocr_users,
                COUNT(DISTINCT CASE WHEN feature_name = 'MARKETPLACE' THEN user_id END) as marketplace_users,
                COUNT(DISTINCT CASE WHEN feature_name = 'HELPDESK' THEN user_id END) as helpdesk_users
            FROM apex_mailt
            WHERE TRUNC(timestamp) >= :start_date
            GROUP BY TRUNC(timestamp)
            ORDER BY access_date DESC
        """), {"start_date": start_date})
        
        return [
            {
                "date": row.access_date.strftime("%Y-%m-%d") if row.access_date else None,
                "total_nsegpt_users": row.nsegpt_users or 0,
                "total_ocr_users": row.ocr_users or 0,
                "total_marketplace_users": row.marketplace_users or 0,
                "total_helpdesk_users": row.helpdesk_users or 0
            }
            for row in result.fetchall()
        ]
        
    except Exception as e:
        _logger.error(f"Failed to get feature access summary: {e}")
        return []
        
    finally:
        if session:
            try:
                session.close()
            except Exception:
                pass