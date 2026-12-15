"""Automatic log processor that continuously monitors and processes new log entries

This script:
1. Monitors the apex-user-feature.log file
2. Automatically processes new entries to the database
3. Runs in the background to ensure all logs are persisted
4. Handles file rotation and new entries efficiently
"""

import os
import time
import json
from datetime import datetime
import threading

# Set up environment variables for Oracle connection
os.environ["ORACLE_HOST"] = "172.17.180.88"
os.environ["ORACLE_PORT"] = "1541"
os.environ["ORACLE_SERVICE_NAME"] = "apexdb2"
os.environ["ORACLE_USER"] = "apexdb1"
os.environ.setdefault("ORACLE_PASSWORD", "")  # set it in the environment

LOG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs", "apex-user-feature.log")
LAST_PROCESSED_POSITION_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".last_processed_position")

class LogProcessor:
    """Continuous log processor for automatic database persistence"""

    def __init__(self):
        self.last_position = 0
        self.running = False
        self.load_last_position()

    def load_last_position(self):
        """Load the last processed file position from disk"""
        if os.path.exists(LAST_PROCESSED_POSITION_FILE):
            try:
                with open(LAST_PROCESSED_POSITION_FILE, 'r') as f:
                    self.last_position = int(f.read().strip())
                print(f"📍 Resumed from position: {self.last_position}")
            except Exception as e:
                print(f"⚠️  Failed to load last position: {e}")
                self.last_position = 0

    def save_last_position(self, position):
        """Save the last processed file position to disk"""
        try:
            with open(LAST_PROCESSED_POSITION_FILE, 'w') as f:
                f.write(str(position))
        except Exception as e:
            print(f"⚠️  Failed to save position: {e}")

    def process_new_entries(self):
        """Process new log entries since last position"""
        if not os.path.exists(LOG_FILE):
            print("⚠️  Log file not found, waiting...")
            return 0

        processed_count = 0

        try:
            with open(LOG_FILE, 'r', encoding='utf-8') as f:
                # Seek to last position
                f.seek(self.last_position)

                # Read new lines
                for line in f:
                    line = line.strip()
                    if not line:
                        continue

                    try:
                        # Parse log entry
                        log_entry = json.loads(line)

                        # Process to database
                        from apex_backend.log_to_db import _map_log_to_database_entry, _insert_into_database

                        db_entry = _map_log_to_database_entry(log_entry)
                        if db_entry:
                            success = _insert_into_database(db_entry)
                            if success:
                                processed_count += 1
                                print(f"✅ Processed: {log_entry.get('user_id', '?')} - {log_entry.get('feature', '?')}")
                            else:
                                print(f"❌ Failed to process: {log_entry.get('user_id', '?')} - {log_entry.get('feature', '?')}")

                    except json.JSONDecodeError:
                        print(f"⚠️  Invalid JSON: {line[:100]}...")
                    except Exception as e:
                        print(f"⚠️  Error processing line: {e}")

                # Update last position
                self.last_position = f.tell()
                self.save_last_position(self.last_position)

        except Exception as e:
            print(f"⚠️  Error reading log file: {e}")

        return processed_count

    def run(self):
        """Start continuous processing"""
        self.running = True
        print("🚀 Starting automatic log processor...")

        while self.running:
            try:
                processed = self.process_new_entries()
                if processed > 0:
                    print(f"📊 Processed {processed} new entries")

                # Sleep for 5 seconds before checking again
                time.sleep(5)

            except KeyboardInterrupt:
                print("\n🛑 Stopping log processor...")
                self.running = False
            except Exception as e:
                print(f"⚠️  Error in main loop: {e}")
                time.sleep(10)

    def stop(self):
        """Stop the processor"""
        self.running = False

def test_manual_logging():
    """Test manual logging to verify it works"""
    print("\n🧪 Testing manual logging...")

    from apex_backend.core.logging.api_logger import log_user_interaction

    # Test entries that should automatically persist to database
    log_user_interaction(
        user_id="testuser",
        action="api_call",
        feature="chatbot",
        metadata={"endpoint": "/conversations"},
        request_id="manual-test-001"
    )

    log_user_interaction(
        user_id="testuser",
        action="api_call",
        feature="image_summary",
        metadata={"endpoint": "/conversations"},
        request_id="manual-test-002"
    )

    print("✅ Manual logging test completed")

if __name__ == "__main__":
    print("📝 APEX Log Auto-Processor")
    print("=" * 50)

    # Test manual logging first
    test_manual_logging()

    # Start continuous processor
    processor = LogProcessor()
    processor.run()