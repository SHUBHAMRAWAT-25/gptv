"""Direct log inserter that writes logs to database without manual SQL execution

This script:
1. Reads the log file
2. Connects to Oracle database
3. Inserts logs directly using Python
4. Handles all data type conversions automatically
"""

import os
import sys
import json
import oracledb
from datetime import datetime

# Set up environment variables
os.environ["ORACLE_HOST"] = "172.17.178.136"
os.environ["ORACLE_PORT"] = "1541"
os.environ["ORACLE_SERVICE_NAME"] = "APEXDB"
os.environ["ORACLE_USER"] = "dbuser"
os.environ.setdefault("ORACLE_PASSWORD", "")  # set it in the environment

# Log file lives in the project-root logs/ dir â€" the same location the middleware
# writes to: apex_backend_01sep26/apex_backend/logs/apex-user-feature.log
LOG_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "logs", "apex-user-feature.log")


def connect_to_oracle():
    """Connect to Oracle database"""
    try:
        # Try thick mode first
        try:
            oracledb.init_oracle_client()
        except:
            pass

        connection = oracledb.connect(
            user=os.environ["ORACLE_USER"],
            password=os.environ["ORACLE_PASSWORD"],
            dsn=f"{os.environ['ORACLE_HOST']}:{os.environ['ORACLE_PORT']}/{os.environ['ORACLE_SERVICE_NAME']}"
        )
        print("Oracle connection successful!")
        return connection
    except Exception as e:
        print(f"Oracle connection failed: {e}")
        return None


def insert_log_entry(connection, user_id, feature_name, timestamp_str):
    """Insert a single log entry into Mail_Apex table.

    Returns:
        "inserted" - row was written
        "skipped"  - identical row already exists (safe re-run)
        False      - error occurred
    """
    try:
        cursor = connection.cursor()

        # Parse timestamp
        try:
            timestamp = datetime.fromisoformat(timestamp_str.replace('Z', '+00:00'))
        except ValueError:
            timestamp = datetime.strptime(timestamp_str, "%Y-%m-%dT%H:%M:%S")

        # Map feature name
        feature_mapping = {
            "chatbot": "CHATBOT",
            "image_summary": "IMAGE_SUMMARY",
            "helpdesk_qa": "HELPDESK",
            "marketplace": "MARKETPLACE"
        }
        mapped_feature = feature_mapping.get(feature_name, feature_name.upper())

        # Idempotency: skip if this exact entry (user + feature + timestamp) already exists
        cursor.execute(
            """
            SELECT COUNT(*) FROM Mail_Apex
            WHERE user_id = :1 AND feature_name = :2 AND timestamp = :3
            """,
            (user_id, mapped_feature, timestamp),
        )
        if cursor.fetchone()[0] > 0:
            return "skipped"

        # Insert into database
        cursor.execute("""
            INSERT INTO Mail_Apex (user_id, feature_name, timestamp, created_at)
            VALUES (:1, :2, :3, SYSTIMESTAMP)
        """, (user_id, mapped_feature, timestamp))

        connection.commit()
        return "inserted"

    except Exception as e:
        print(f"Error inserting {user_id} - {feature_name}: {e}")
        connection.rollback()
        return False


def _log_files_for_date(target_date):
    """Return the log file(s) that may contain entries for target_date.

    The middleware rotates apex-user-feature.log at midnight, so after the
    first post-midnight entry the previous day's data lives in the rotated
    file 'apex-user-feature.log.<date>'. Until that rotation happens the
    data is still in the current file. Read both to be safe.

    This function looks for:
    1. The rotated file for target_date (apex-user-feature.log.<target_date>)
    2. The current log file (apex-user-feature.log)

    Both files are ingested if they exist, ensuring no logs are missed.
    """
    files = []
    # Check rotated file for target_date first
    rotated_path = f"{LOG_FILE}.{target_date}"
    if os.path.exists(rotated_path) and rotated_path not in files:
        files.append(rotated_path)
    # Check current log file (may contain entries from target_date if rotation hasn't happened yet)
    if os.path.exists(LOG_FILE) and LOG_FILE not in files:
        files.append(LOG_FILE)
    return files


def _get_previous_day_date():
    """Get the previous day's date in YYYY-MM-DD format."""
    from datetime import datetime, timedelta
    return (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d")


def process_logs_directly(target_date=None, log_file_path=None):
    """Process log file(s) and insert directly into database.

    When target_date is None and log_file_path is None, automatically looks for:
    1. The rotated file for the previous day (apex-user-feature.log.<prev_date>)
    2. The current log file (apex-user-feature.log)
    
    When log_file_path is provided, reads from that specific file only.
    
    This ensures logs are ingested even if the scheduler runs before log rotation.
    """
    print("Direct Log Inserter")
    print("=" * 60)

    # Resolve which log file(s) to read
    if log_file_path:
        # Custom file path provided - use it directly
        log_files = [log_file_path]
        print(f"Custom log file: {log_file_path}")
        if not os.path.exists(log_file_path):
            print(f"Log file not found: {log_file_path}")
            return False
    elif target_date:
        print(f"Target date: {target_date}")
        log_files = _log_files_for_date(target_date)
        if not log_files:
            print(f"No log files found for {target_date}")
            print(f"   Looked for: {LOG_FILE}.{target_date}")
            print(f"   Looked for: {LOG_FILE}")
            return False
    else:
        # Auto-detect: look for previous day's rotated file AND current file
        prev_date = _get_previous_day_date()
        print(f"Auto-detecting logs for previous day: {prev_date}")
        log_files = _log_files_for_date(prev_date)
        if not log_files:
            print(f"No log files found")
            print(f"   Looked for: {LOG_FILE}.{prev_date}")
            print(f"   Looked for: {LOG_FILE}")
            return False

    for path in log_files:
        print(f"Reading: {path}")

    # Connect to database
    connection = connect_to_oracle()
    if not connection:
        print("Cannot continue without database connection")
        return False

    processed_count = 0
    skipped_count = 0
    failed_count = 0

    try:
        for log_path in log_files:
            with open(log_path, 'r', encoding='utf-8') as f:
                for line_num, line in enumerate(f, 1):
                    line = line.strip()
                    if not line:
                        continue

                    try:
                        # Parse log entry
                        log_entry = json.loads(line)

                        # Extract fields
                        user_id = log_entry.get("user_id")
                        feature = log_entry.get("feature")
                        timestamp_str = log_entry.get("timestamp")

                        if not user_id or not feature or not timestamp_str:
                            continue

                        # Date-scoped mode: only process entries for the target date
                        if target_date and not timestamp_str.startswith(target_date):
                            continue

                        # Insert directly
                        result = insert_log_entry(connection, user_id, feature, timestamp_str)
                        if result == "inserted":
                            processed_count += 1
                            if processed_count <= 5:  # Show first 5
                                print(f"Inserted: {user_id} - {feature} - {timestamp_str}")
                        elif result == "skipped":
                            skipped_count += 1
                        else:
                            failed_count += 1

                    except json.JSONDecodeError:
                        print(f"Invalid JSON at {os.path.basename(log_path)} line {line_num}")
                    except Exception as e:
                        print(f"Error at {os.path.basename(log_path)} line {line_num}: {e}")

        print(f"\nResults:")
        print(f"   Inserted: {processed_count}")
        print(f"   Skipped (already in DB): {skipped_count}")
        print(f"   Failed: {failed_count}")
        print(f"   Total: {processed_count + skipped_count + failed_count}")

        if processed_count > 0 or skipped_count > 0:
            print("\nSUCCESS! Logs are in the database")
            return True
        else:
            print("\nNo logs were inserted")
            return False

    except Exception as e:
        print(f"Error processing log file: {e}")
        return False
    finally:
        if connection:
            connection.close()
            print("\nDatabase connection closed")


if __name__ == "__main__":
    target_date = None
    log_file_path = None

    # Parse command line arguments
    args = sys.argv[1:]
    
    # Check for --file argument
    if "--file" in args:
        file_index = args.index("--file")
        if file_index + 1 < len(args):
            log_file_path = args[file_index + 1]
            args = args[:file_index] + args[file_index + 2:]
        else:
            print("Error: --file requires a file path argument")
            sys.exit(1)

    # Check for date argument (remaining argument after --file parsing)
    if args:
        target_date = args[0]
        try:
            datetime.strptime(target_date, "%Y-%m-%d")
        except ValueError:
            print(f"Invalid date format: {target_date} (use YYYY-MM-DD)")
            sys.exit(1)

    success = process_logs_directly(target_date=target_date, log_file_path=log_file_path)

    if success:
        print("\nAll logs have been inserted into the Mail_Apex table!")
        print("Verify with: SELECT COUNT(*) FROM Mail_Apex;")
    else:
        print("\nLog insertion failed")
        sys.exit(1)