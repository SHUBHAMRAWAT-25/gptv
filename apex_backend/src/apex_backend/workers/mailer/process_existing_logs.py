"""Script to process existing apex-user-feature.log entries into the Mail_Apex database

This script:
1. Processes the existing log file
2. Verifies database records match log entries
3. Provides statistics on the processing
"""

import os
import sys

# Set up environment variables for Oracle connection
os.environ["ORACLE_HOST"] = "172.17.180.88"
os.environ["ORACLE_PORT"] = "1541"
os.environ["ORACLE_SERVICE_NAME"] = "apexdb2"
os.environ["ORACLE_USER"] = "apexdb1"
os.environ.setdefault("ORACLE_PASSWORD", "")  # set it in the environment

def main():
    print("🚀 Processing existing user-feature logs to Mail_Apex database")
    print("=" * 70)

    try:
        from apex_backend.log_to_db import (
            process_log_file,
            verify_database_logs,
            get_last_processed_timestamp,
            setup_log_persistence
        )

        # Setup
        print("🔧 Setting up log persistence...")
        if not setup_log_persistence():
            print("❌ Setup failed - database connection issues")
            print("   Please check Oracle database credentials and connectivity")
            return False

        # Process existing logs
        print("\n📝 Processing existing log file...")
        stats = process_log_file()

        if not stats.get("success"):
            print("❌ Log processing failed")
            print(f"   Error: {stats.get('error', 'Unknown error')}")
            return False

        print(f"✅ Log processing completed successfully!")
        print(f"   Total entries found: {stats['total_entries']}")
        print(f"   Entries processed: {stats['processed_entries']}")
        print(f"   Entries failed: {stats['failed_entries']}")
        print(f"   Processing time: {stats['end_time']}")

        # Verify results
        print("\n🔍 Verifying database records...")
        verification = verify_database_logs()

        if not verification.get("success"):
            print("❌ Verification failed")
            return False

        print(f"✅ Verification completed!")
        print(f"   Log entries: {verification['log_entries']}")
        print(f"   Database entries: {verification['db_entries']}")
        print(f"   Matched entries: {verification['matched_entries']}")
        print(f"   Unmatched logs: {verification['unmatched_logs']}")
        print(f"   Unmatched database: {verification['unmatched_db']}")

        # Get last processed timestamp
        last_timestamp = get_last_processed_timestamp()
        if last_timestamp:
            print(f"\n📅 Last processed timestamp: {last_timestamp}")
        else:
            print(f"\n⚠️  No entries found in database")

        # Summary
        print("\n" + "=" * 70)
        print("📊 SUMMARY")
        print("=" * 70)
        print(f"✅ Log processing: {'SUCCESS' if stats['success'] else 'FAILED'}")
        print(f"✅ Database verification: {'SUCCESS' if verification['success'] else 'FAILED'}")
        print(f"📝 Total log entries: {verification['log_entries']}")
        print(f"🗃️  Database entries: {verification['db_entries']}")
        print(f"🔄 Processing efficiency: {stats['processed_entries']}/{stats['total_entries']} entries")

        if verification['unmatched_logs'] > 0:
            print(f"⚠️  {verification['unmatched_logs']} log entries not in database")

        return True

    except Exception as e:
        print(f"❌ Error: {e}")
        import traceback
        traceback.print_exc()
        return False

if __name__ == "__main__":
    success = main()
    sys.exit(0 if success else 1)