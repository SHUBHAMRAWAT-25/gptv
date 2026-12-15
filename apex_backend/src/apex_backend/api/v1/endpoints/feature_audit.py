"""Feature Audit Report API Routes.

Provides endpoints for retrieving daily feature access reports
based on feature access events logged to APEX_MAILT table.

Features tracked:
- NSE_GPT (Chatbot screen)
- OCR (Image Summary screen)
- MARKETPLACE
- HELPDESK
"""

import logging
from datetime import datetime
from typing import Dict, Any, List, Optional

from fastapi import APIRouter

from apex_backend.core.audit.database_audit import get_daily_feature_counts, get_feature_access_summary

logger = logging.getLogger("apex.feature_audit")
router = APIRouter(tags=["feature-audit"])


@router.get("/feature-audit/daily-summary")
async def get_daily_feature_audit_summary(
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
) -> Dict[str, Any]:
    """Get daily feature access summary using COUNT(DISTINCT user_id).

    This endpoint returns the daily count of unique users who accessed
    each feature (NSE_GPT, OCR, MARKETPLACE, HELPDESK).

    Query Parameters:
        start_date: Start date in YYYY-MM-DD format (default: 7 days ago)
        end_date: End date in YYYY-MM-DD format (default: today)

    Returns:
        Dictionary with:
        - date: Today's date
        - total_nsegpt_users: Count of distinct users who accessed NSE_GPT
        - total_ocr_users: Count of distinct users who accessed OCR
        - total_marketplace_users: Count of distinct users who accessed Marketplace
        - total_helpdesk_users: Count of distinct users who accessed Helpdesk

    Example:
        If nats_ppandey opens Marketplace 10 times in a day, count = 1
        If nats_ppandey opens Marketplace and OCR on same day, count = 1 for each
    """
    try:
        # If start_date is provided, parse it; otherwise use 7 days ago
        start_dt = None
        if start_date:
            try:
                start_dt = datetime.strptime(start_date, "%Y-%m-%d")
            except ValueError:
                logger.warning(f"Invalid start_date format: {start_date}. Using default.")

        # Get daily feature counts
        result = get_daily_feature_counts()

        return {
            "success": True,
            "data": result,
            "timestamp": datetime.utcnow().isoformat()
        }
    except Exception as e:
        logger.error(f"Failed to get daily feature audit summary: {e}")
        return {
            "success": False,
            "error_code": "INTERNAL_SERVER_ERROR",
            "message": f"Failed to retrieve feature audit summary: {str(e)}",
            "timestamp": datetime.utcnow().isoformat()
        }


@router.get("/feature-audit/summary")
async def get_feature_audit_summary(
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
) -> Dict[str, Any]:
    """Get feature access summary for a date range.

    This endpoint returns the daily count of unique users who accessed
    each feature (NSE_GPT, OCR, MARKETPLACE, HELPDESK) for a specified
    date range.

    Query Parameters:
        start_date: Start date in YYYY-MM-DD format (default: 7 days ago)
        end_date: End date in YYYY-MM-DD format (default: today)

    Returns:
        Dictionary with:
        - summary: List of daily summaries with feature counts
        - total_days: Number of days in the summary
        - timestamp: Current timestamp

    Example Response:
        {
            "success": true,
            "data": {
                "summary": [
                    {
                        "date": "2026-09-08",
                        "total_nsegpt_users": 150,
                        "total_ocr_users": 45,
                        "total_marketplace_users": 89,
                        "total_helpdesk_users": 32
                    }
                ],
                "total_days": 1
            },
            "timestamp": "2026-09-08T02:20:00.000000"
        }
    """
    try:
        from datetime import timedelta

        # Parse dates if provided
        start_dt = None
        end_dt = None

        if start_date:
            try:
                start_dt = datetime.strptime(start_date, "%Y-%m-%d")
            except ValueError:
                logger.warning(f"Invalid start_date format: {start_date}. Using default.")

        if end_date:
            try:
                end_dt = datetime.strptime(end_date, "%Y-%m-%d")
            except ValueError:
                logger.warning(f"Invalid end_date format: {end_date}. Using default.")

        # Get feature access summary
        summary = get_feature_access_summary(start_date=start_dt, end_date=end_dt)

        return {
            "success": True,
            "data": {
                "summary": summary,
                "total_days": len(summary),
                "start_date": start_date or (datetime.utcnow().date() - timedelta(days=7)).strftime("%Y-%m-%d"),
                "end_date": end_date or datetime.utcnow().strftime("%Y-%m-%d")
            },
            "timestamp": datetime.utcnow().isoformat()
        }
    except Exception as e:
        logger.error(f"Failed to get feature audit summary: {e}")
        return {
            "success": False,
            "error_code": "INTERNAL_SERVER_ERROR",
            "message": f"Failed to retrieve feature audit summary: {str(e)}",
            "timestamp": datetime.utcnow().isoformat()
        }


@router.get("/feature-audit/users-by-feature")
async def get_users_by_feature(
    feature_name: Optional[str] = None,
    date: Optional[str] = None,
) -> Dict[str, Any]:
    """Get list of unique users who accessed a specific feature on a specific date.

    Query Parameters:
        feature_name: Feature name (NSE_GPT, OCR, MARKETPLACE, HELPDESK)
        date: Date in YYYY-MM-DD format (default: today)

    Returns:
        Dictionary with:
        - feature_name: The feature name
        - date: The date
        - users: List of unique user IDs
        - total_users: Count of unique users
    """
    try:
        from apex_backend.core.audit.database_audit import _get_session, ensure_database_ready
        from sqlalchemy import text

        if not ensure_database_ready():
            return {
                "success": False,
                "error_code": "DATABASE_UNAVAILABLE",
                "message": "Database connection is not available",
                "timestamp": datetime.utcnow().isoformat()
            }

        # Validate feature name
        valid_features = {"NSE_GPT", "OCR", "MARKETPLACE", "HELPDESK"}
        feature = feature_name.upper().strip() if feature_name else None

        if feature and feature not in valid_features:
            return {
                "success": False,
                "error_code": "INVALID_FEATURE_NAME",
                "message": f"Invalid feature_name. Must be one of: {valid_features}",
                "timestamp": datetime.utcnow().isoformat()
            }

        # Parse date
        target_date = datetime.utcnow().date()
        if date:
            try:
                target_date = datetime.strptime(date, "%Y-%m-%d").date()
            except ValueError:
                return {
                    "success": False,
                    "error_code": "INVALID_DATE_FORMAT",
                    "message": "Invalid date format. Use YYYY-MM-DD",
                    "timestamp": datetime.utcnow().isoformat()
                }

        session = None
        try:
            session = _get_session()
            if session is None:
                return {
                    "success": False,
                    "error_code": "DATABASE_ERROR",
                    "message": "Failed to create database session",
                    "timestamp": datetime.utcnow().isoformat()
                }

            # Build query
            query = """
                SELECT DISTINCT user_id
                FROM apex_mailt
                WHERE TRUNC(timestamp) = :target_date
            """
            params = {"target_date": target_date}

            if feature:
                query += " AND feature_name = :feature_name"
                params["feature_name"] = feature

            query += " ORDER BY user_id"

            result = session.execute(text(query), params)
            users = [row[0] for row in result.fetchall()]

            return {
                "success": True,
                "data": {
                    "feature_name": feature or "ALL",
                    "date": date or target_date.strftime("%Y-%m-%d"),
                    "users": users,
                    "total_users": len(users)
                },
                "timestamp": datetime.utcnow().isoformat()
            }
        finally:
            if session:
                try:
                    session.close()
                except Exception:
                    pass

    except Exception as e:
        logger.error(f"Failed to get users by feature: {e}")
        return {
            "success": False,
            "error_code": "INTERNAL_SERVER_ERROR",
            "message": f"Failed to retrieve users by feature: {str(e)}",
            "timestamp": datetime.utcnow().isoformat()
        }