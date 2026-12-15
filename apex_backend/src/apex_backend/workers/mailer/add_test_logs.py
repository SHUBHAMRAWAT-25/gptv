#!/usr/bin/env python3
"""
Script to add test log entries for testing purposes.

This script adds sample log entries to the apex-user-feature.log file
so you can test the ingestion process into the MAIL_APEX table.
"""

import json
import sys
from datetime import datetime

# Path to the log file
LOG_FILE = "apex_backend_131026/apex_backend/apex_backend/logs/apex-user-feature.log"

def add_test_logs(num_entries=5, date_str=None):
    """
    Add test log entries to the log file.

    Args:
        num_entries (int): Number of test entries to add
        date_str (str): Date in YYYY-MM-DD format. If None, uses today's date.
    """
    # Use today's date if not specified
    if date_str is None:
        date_str = datetime.now().strftime('%Y-%m-%d')

    # Sample user IDs and features
    test_users = ["testuser1", "testuser2", "testuser3", "testuser4", "testuser5"]
    test_features = ["chatbot", "image_summary", "helpdesk_qa", "marketplace"]

    print(f"Adding {num_entries} test log entries for {date_str}...")
    print(f"Log file: {LOG_FILE}")

    # Open log file in append mode
    with open(LOG_FILE, 'a', encoding='utf-8') as f:
        for i in range(num_entries):
            # Generate random timestamp for today
            hour = (i * 2) % 24  # Distribute across different hours
            minute = (i * 5) % 60  # Distribute across different minutes
            timestamp = f"{date_str}T{hour:02d}:{minute:02d}:00"

            # Select random user and feature
            user_id = test_users[i % len(test_users)]
            feature = test_features[i % len(test_features)]

            # Create log entry
            log_entry = {
                "timestamp": timestamp,
                "user_id": user_id,
                "feature": feature,
                "path": "/conversations",
                "method": "GET"
            }

            # Write to log file
            f.write(json.dumps(log_entry) + '\n')
            print(f"  Added: {user_id} - {feature} - {timestamp}")

    print(f"\n✓ Successfully added {num_entries} test log entries!")
    print(f"  You can now run: python direct_insert_logs.py {date_str}")
    print(f"  to ingest these test entries into the MAIL_APEX table.")

if __name__ == "__main__":
    # Parse command line arguments
    num_entries = 5
    date_str = None

    if len(sys.argv) > 1:
        try:
            num_entries = int(sys.argv[1])
        except ValueError:
            date_str = sys.argv[1]
            if len(sys.argv) > 2:
                try:
                    num_entries = int(sys.argv[2])
                except ValueError:
                    print("Usage: python add_test_logs.py [date] [num_entries]")
                    print("  date: YYYY-MM-DD format (optional, defaults to today)")
                    print("  num_entries: Number of test entries to add (optional, defaults to 5)")
                    sys.exit(1)

    add_test_logs(num_entries=num_entries, date_str=date_str)