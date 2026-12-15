"""
Registered Users Tracking Module

This module provides functions to fetch the total count of unique registered users
from the MAIL_APEX table. This tracks all users who have ever registered and used
the system, regardless of when they last visited.
"""

import logging
from datetime import datetime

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

def get_active_users() -> int:
    """
    Fetch active users by calling GET_ACTIVE_USERS.

    The procedure counts every distinct USER_ID in MAIL_APEX. The count
    grows when a new member is added and is not the daily NSE-GPT count.

    Returns:
        int: Total number of distinct users
    """
    connection = None
    cursor = None
    try:
        connection = connect_apex_db()
        cursor = connection.cursor()
        total = cursor.var(int)
        cursor.callproc("GET_ACTIVE_USERS", [total])
        value = total.getvalue()
        active_users = int(value) if value is not None else 0

        logger.info(f"Active users: {active_users}")
        return active_users

    except Exception as e:
        logger.error(f"Error fetching active users: {e}")
        raise
    finally:
        if cursor:
            cursor.close()
        if connection:
            connection.close()


def get_total_registered_users() -> int:
    """
    Backward-compatible name for the all-time distinct user count.

    The mailer reads registered users from llm.env. This still calls
    GET_ACTIVE_USERS so callers do not run the count query directly.
    """
    return get_active_users()

def get_registered_users_by_date(report_date: str) -> int:
    """
    Fetch the count of unique registered users who were active on a specific date.

    This function counts distinct USER_IDs who had activity on the specified date.
    This represents users who visited on that particular day.

    Args:
        report_date (str): Date in 'YYYY-MM-DD' format

    Returns:
        int: Count of unique users active on the specified date
    """
    connection = None
    try:
        connection = connect_apex_db()
        cursor = connection.cursor()

        # Query to get count of distinct user_ids for the specified date
        query = """
            SELECT
                COUNT(DISTINCT USER_ID) as active_users
            FROM MAIL_APEX
            WHERE TRUNC(TIMESTAMP) = TO_DATE(:report_date, 'YYYY-MM-DD')
        """

        cursor.execute(query, {'report_date': report_date})
        result = cursor.fetchone()

        active_users = result[0] if result and result[0] is not None else 0

        logger.info(f"Active users on {report_date}: {active_users}")
        return active_users

    except Exception as e:
        logger.error(f"Error fetching active users for {report_date}: {e}")
        # Re-raise the exception so it can be caught by the caller
        raise
    finally:
        if connection:
            connection.close()

if __name__ == "__main__":
    # Test the functions
    print("=" * 60)
    print("REGISTERED USERS TRACKING TEST")
    print("=" * 60)

    # Test total registered users (all time)
    try:
        total_users = get_total_registered_users()
        print(f"\nTotal Registered Users (All Time): {total_users:,}")
    except Exception as e:
        print(f"\nError fetching total registered users: {e}")

    # Test active users for yesterday
    try:
        yesterday = (datetime.now() - datetime.timedelta(days=1)).strftime('%Y-%m-%d')
        active_users = get_registered_users_by_date(yesterday)
        print(f"Active Users (Yesterday): {active_users:,}")
    except Exception as e:
        print(f"Error fetching active users: {e}")

    print("=" * 60 + "\n")