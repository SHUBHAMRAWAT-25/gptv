"""Ticker Messages API Endpoint

This module provides FastAPI endpoints for fetching ticker messages from Oracle database.
"""

from fastapi import APIRouter, HTTPException, Depends
from fastapi.responses import JSONResponse
import oracledb
import os
import logging
from typing import Optional

router = APIRouter()
logger = logging.getLogger(__name__)


def _ticker_oracle_enabled() -> bool:
    flag = (os.environ.get("TICKER_ORACLE_ENABLED") or "1").strip().lower()
    return flag not in ("0", "false", "no", "off")


# Skip authentication for ticker messages endpoint
@router.get("/ticker-messages", include_in_schema=False)
async def get_ticker_messages() -> JSONResponse:
    """
    Fetch active ticker messages from Oracle database.

    Returns:
        JSONResponse with ticker messages or error
    """
    if not _ticker_oracle_enabled():
        return JSONResponse(
            status_code=200,
            content={"success": True, "data": {"messages": []}},
        )

    connection = None
    try:
        oracle_user = os.environ.get("ORACLE_USER", "").strip()
        oracle_password = os.environ.get("ORACLE_PASSWORD", "").strip()
        oracle_dsn = os.environ.get("ORACLE_DSN", "").strip()
        if not oracle_user or not oracle_dsn:
            return JSONResponse(
                status_code=200,
                content={"success": True, "data": {"messages": []}},
            )

        logger.info(f"Oracle connection params - User: {oracle_user}, DSN: {oracle_dsn}")

        # Initialize Oracle client if needed
        try:
            oracledb.init_oracle_client()
            logger.info("Oracle client initialized successfully")
        except Exception as e:
            logger.warning(f"Oracle client initialization skipped: {e}")

        # Connect to Oracle database
        try:
            connection = oracledb.connect(
                user=oracle_user,
                password=oracle_password,
                dsn=oracle_dsn,
                tcp_connect_timeout=float(
                    os.environ.get("ORACLE_TCP_CONNECT_TIMEOUT", "3")
                ),
            )
            logger.info("Oracle database connection established successfully")
        except Exception as e:
            logger.error(f"Failed to connect to Oracle database: {e}", exc_info=True)
            return JSONResponse(
                status_code=500,
                content={
                    "success": False,
                    "message": "Failed to connect to database",
                    "error": str(e)
                }
            )

        # Query active ticker messages
        query = """
            SELECT message
            FROM ticker_messages
            WHERE is_active = 1
            ORDER BY display_order ASC
        """

        logger.info(f"Executing query: {query}")

        cursor = connection.cursor()
        cursor.execute(query)

        # Fetch all messages
        rows = cursor.fetchall()
        messages = [row[0] for row in rows]

        # Log the messages being returned
        logger.info(f"Fetched {len(messages)} ticker messages: {messages}")
        logger.info(f"All ticker messages from database: {rows}")

        # Return all messages from database (no longer limited to 4)
        # Return empty array if database is empty (no fallback)
        if len(messages) == 0:
            logger.warning("No ticker messages found in database")

        logger.info(f"Returning {len(messages)} ticker messages to frontend")

        return JSONResponse(
            content={
                "success": True,
                "data": {
                    "messages": messages
                }
            },
            media_type="application/json"
        )

    except Exception as e:
        logger.error(f"Error fetching ticker messages: {e}", exc_info=True)
        return JSONResponse(
            status_code=500,
            content={
                "success": False,
                "message": "Failed to fetch ticker messages",
                "error": str(e)
            }
        )
