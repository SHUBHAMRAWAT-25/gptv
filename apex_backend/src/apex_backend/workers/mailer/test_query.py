"""
Test script to execute the SQL query for getting today's unique users from MAIL_APEX
"""

import sys
import os
from datetime import datetime

# Add the current directory to Python path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from oracle_db import connect_apex_db

def test_todays_unique_users():
    """Test query to get today's unique user_ids from MAIL_APEX"""
    connection = None
    try:
        connection = connect_apex_db()
        cursor = connection.cursor()

        # Query to get distinct user_ids for today
        query = """
            SELECT
                DISTINCT USER_ID
            FROM MAIL_APEX
            WHERE TRUNC(TIMESTAMP) = TRUNC(SYSDATE)
            ORDER BY USER_ID
        """

        print(f"Executing query to get today's unique users...")
        print(f"Query: {query}")
        print("-" * 80)

        cursor.execute(query)
        results = cursor.fetchall()

        if not results:
            print("No unique users found for today.")
            return 0
        else:
            print(f"Found {len(results)} unique user(s) for today:")
            print("-" * 80)
            for i, (user_id,) in enumerate(results, 1):
                print(f"{i}. {user_id}")
            print("-" * 80)
            return len(results)

    except Exception as e:
        print(f"Error executing query: {e}")
        import traceback
        traceback.print_exc()
        return -1
    finally:
        if connection:
            connection.close()

def test_todays_unique_users_by_feature():
    """Test query to get today's unique user_ids grouped by feature"""
    connection = None
    try:
        connection = connect_apex_db()
        cursor = connection.cursor()

        # Query to get distinct user_ids by feature for today
        query = """
            SELECT
                FEATURE_NAME,
                COUNT(DISTINCT USER_ID) as unique_user_count
            FROM MAIL_APEX
            WHERE TRUNC(TIMESTAMP) = TRUNC(SYSDATE)
            GROUP BY FEATURE_NAME
            ORDER BY unique_user_count DESC, FEATURE_NAME
        """

        print(f"\nExecuting query to get today's unique users by feature...")
        print(f"Query: {query}")
        print("-" * 80)

        cursor.execute(query)
        results = cursor.fetchall()

        if not results:
            print("No feature data found for today.")
            return 0
        else:
            total_users = 0
            print(f"Found {len(results)} feature(s) with unique users:")
            print("-" * 80)
            for feature_name, count in results:
                print(f"Feature: {feature_name:20s} | Unique Users: {count:>5}")
                total_users += count
            print("-" * 80)
            print(f"Total unique users across all features: {total_users}")
            return total_users

    except Exception as e:
        print(f"Error executing query: {e}")
        import traceback
        traceback.print_exc()
        return -1
    finally:
        if connection:
            connection.close()

if __name__ == "__main__":
    print("=" * 80)
    print("TEST: Get Today's Unique Users from MAIL_APEX")
    print("=" * 80)
    print(f"Current date: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print("=" * 80)

    # Test 1: Get all unique users today
    count1 = test_todays_unique_users()

    # Test 2: Get unique users by feature
    count2 = test_todays_unique_users_by_feature()

    print("=" * 80)
    print("SUMMARY")
    print("=" * 80)
    print(f"Total unique users today: {count1}")
    print(f"Total unique users by feature: {count2}")
    print("=" * 80)