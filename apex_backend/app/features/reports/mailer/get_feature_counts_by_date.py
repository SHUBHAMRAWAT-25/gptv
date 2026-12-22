"""
Feature Counts by Date Module

This module provides functions to fetch feature-specific user counts from the MAIL_APEX table.
"""

import logging
from datetime import datetime
from typing import Dict, Any

# Add the current directory to Python path
import sys
import os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from oracle_db import connect_apex_db

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

def get_feature_counts_by_date(report_date: str) -> Dict[str, int]:
    """
    Fetch feature-specific user counts for a specific date by calling GET_FEATURE_COUNTS_BY_DATE.

    Args:
        report_date (str): Date in 'YYYY-MM-DD' format

    Returns:
        Dict[str, int]: Dictionary with feature names as keys and user counts as values
    """
    connection = None
    cursor = None
    ref_cursor = None
    try:
        connection = connect_apex_db()
        cursor = connection.cursor()
        ref_cursor = connection.cursor()

        # nse_gpt_users, ocr_users, helpdesk_users, marketplace_users
        cursor.callproc("GET_FEATURE_COUNTS_BY_DATE", [report_date, ref_cursor])
        row = ref_cursor.fetchone()

        counts = {
            'chatbot': int(row[0] or 0) if row else 0,
            'image_summary': int(row[1] or 0) if row else 0,
            'helpdesk': int(row[2] or 0) if row else 0,
            'marketplace': int(row[3] or 0) if row else 0,
        }

        logger.info(f"Feature counts for {report_date}: {counts}")
        return counts

    except Exception as e:
        logger.error(f"Error fetching feature counts: {e}")
        # Re-raise the exception so it can be caught by the caller
        raise
    finally:
        if ref_cursor:
            ref_cursor.close()
        if cursor:
            cursor.close()
        if connection:
            connection.close()

def print_counts_summary(counts: Dict[str, int]) -> None:
    """
    Print a summary of feature counts.

    Args:
        counts (Dict[str, int]): Feature counts dictionary
    """
    print("\n" + "=" * 60)
    print("FEATURE USER COUNTS SUMMARY")
    print("=" * 60)
    print(f"  Chatbot Users:      {counts.get('chatbot', 0):,}")
    print(f"  Helpdesk Users:     {counts.get('helpdesk', 0):,}")
    print(f"  Image Summary Users: {counts.get('image_summary', 0):,}")
    print(f"  Marketplace Users:  {counts.get('marketplace', 0):,}")
    print("=" * 60 + "\n")

if __name__ == "__main__":
    # Default to yesterday's date
    today = datetime.now()
    report_date = (today - datetime.timedelta(days=1)).strftime('%Y-%m-%d')
    
    print(f"Fetching feature counts for {report_date}...")
    counts = get_feature_counts_by_date(report_date)
    print_counts_summary(counts)