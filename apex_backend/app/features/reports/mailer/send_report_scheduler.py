"""
Production Scheduler to send token usage reports daily at 01:00 AM, 07:00 AM, and 07:00 PM.

This script runs the send_real_report.py script daily at 01:00 AM, 07:00 AM, and 07:00 PM server time
to send token usage reports with data from the previous calendar day (00:00:00 to 23:59:59).
"""

import os
import sys
import time
import logging
import atexit
from datetime import datetime, timedelta
import threading
from zoneinfo import ZoneInfo
from dotenv import load_dotenv
from pathlib import Path

# Add the current directory to Python path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# Load environment variables from llm.env file (same as config.py)
env_path = Path(__file__).parent.parent / "llm.env"
if not env_path.exists():
    env_path = Path(__file__).parent / "llm.env"
if env_path.exists():
    load_dotenv(dotenv_path=env_path)

# Timezone configuration - use IST (Asia/Kolkata)
IST = ZoneInfo("Asia/Kolkata")

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('report_scheduler.log'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

# Global flag to control scheduler state
scheduler_running = True

# Lock file to prevent multiple instances
LOCK_FILE = "scheduler.lock"

def create_lock_file():
    """
    Create a lock file to prevent multiple scheduler instances.
    """
    try:
        with open(LOCK_FILE, 'w') as f:
            f.write(f"Scheduler lock file - PID: {os.getpid()} - Started: {datetime.now()}")
        logger.info(f"Created lock file: {LOCK_FILE}")
        return True
    except Exception as e:
        logger.error(f"Failed to create lock file: {e}")
        return False

def remove_lock_file():
    """
    Remove the lock file when scheduler stops.
    """
    try:
        if os.path.exists(LOCK_FILE):
            os.remove(LOCK_FILE)
            logger.info(f"Removed lock file: {LOCK_FILE}")
    except Exception as e:
        logger.error(f"Failed to remove lock file: {e}")

def check_lock_file():
    """
    Check if a lock file exists (another instance is running).
    """
    if os.path.exists(LOCK_FILE):
        try:
            with open(LOCK_FILE, 'r') as f:
                content = f.read()
            logger.error(f"Another scheduler instance is already running: {content}")
            return True
        except Exception as e:
            logger.error(f"Could not read lock file: {e}")
            return True
    return False

def send_report():
    """
    Send the token usage report for the previous calendar day.
    """
    global scheduler_running
    if not scheduler_running:
        logger.info("Scheduler is paused, skipping report")
        return False

    try:
        # Get current time in IST timezone
        now_ist = datetime.now(IST)
        logger.info(f"Scheduler triggered at: {now_ist.strftime('%Y-%m-%d %H:%M:%S %Z')}")

        # Calculate report date (previous calendar day)
        report_date = now_ist.date() - timedelta(days=1)
        report_date_str = report_date.strftime('%Y-%m-%d')
        logger.info(f"Generating report for previous calendar day: {report_date_str} (data from {report_date_str} 00:00:00 to 23:59:59)")

        logger.info("Starting report generation...")
        logger.info(f"Report generation start time: {datetime.now(IST).strftime('%Y-%m-%d %H:%M:%S %Z')}")

        # Import and run the report sender
        from send_real_report import send_real_token_usage_report

        # Send the report
        result, mailer = send_real_token_usage_report(report_date_str)

        # Log detailed information
        if result["status"] == "success":
            logger.info("✓ Report sent successfully")
            if mailer:
                logger.info(f"  Recipients (To): {mailer.default_to}")
                logger.info(f"  Recipients (CC): {mailer.default_cc}")
                logger.info(f"  Email delivery status: SUCCESS")
        elif result["status"] == "no_data":
            logger.warning("⚠ No data found for the report date")
            logger.warning(f"  No token usage records found for {report_date_str}")
        else:
            logger.error(f"✗ Failed to send report: {result.get('message', 'Unknown error')}")
            logger.error(f"  Error details: {result.get('message', 'Unknown error')}")

        logger.info(f"Report generation end time: {datetime.now(IST).strftime('%Y-%m-%d %H:%M:%S %Z')}")
        logger.info(f"Total report generation time: {result.get('elapsed_time', 'N/A')}")

        return result["status"] == "success"

    except Exception as e:
        logger.error(f"✗ Error sending report: {e}")
        import traceback
        traceback.print_exc()
        logger.error("Exception details:")
        logger.error(f"  Exception type: {type(e).__name__}")
        logger.error(f"  Exception message: {str(e)}")
        logger.error(f"  Traceback: {traceback.format_exc()}")

        # Send error notification to admin
        logger.info("Sending error notification to the admin...")
        from send_real_report import send_error_notification
        error_subject = f"Scheduler Error - {datetime.now(IST).strftime('%Y-%m-%d %H:%M:%S')}"
        error_message = f"Failed to send report: {str(e)}"
        error_traceback = traceback.format_exc()

        error_result = send_error_notification(error_subject, error_message, error_traceback)
        if error_result.get("status") == "success":
            logger.info("✓ Error notification sent to the admin")
        else:
            logger.error(f"✗ Failed to send error notification: {error_result.get('message', 'Unknown error')}")

        return False

def scheduler_loop(target_times=None):
    """
    Main scheduler loop that runs at the specified times daily.

    Args:
        target_times (List[Tuple[int, int]]): (hour, minute) pairs to run the report,
        If None, reads from environment variable SCHEDULE_TIMES
    """
    global scheduler_running

    # Load schedule from environment variable if not provided
    if target_times is None:
        schedule_str = os.environ.get("SCHEDULE_TIMES", "1:0,7:0,13:0,21:15")
        target_times = []
        for time_slot in schedule_str.split(","):
            if ":" in time_slot:
                hour, minute = time_slot.split(":")
                target_times.append((int(hour), int(minute)))

    target_times_str = ", ".join([f"{h:02d}:{m:02d}" for h, m in target_times])
    logger.info(f"Starting production scheduler to run at {target_times_str} IST daily...")
    logger.info("Press Ctrl+C to stop the scheduler")

    # Track (date, hour, minute) slots already run today to prevent duplicate runs
    run_slots = set()

    try:
        while scheduler_running:
            # Get current time in IST timezone
            now_ist = datetime.now(IST)
            current_time_str = now_ist.strftime('%Y-%m-%d %H:%M:%S %Z')

            # Check if it's time to run (any of the target times)
            current_slot = (now_ist.date(), now_ist.hour, now_ist.minute)
            # Keep only today's slots to avoid unbounded growth
            run_slots = {s for s in run_slots if s[0] == now_ist.date()}
            should_run = (
                (now_ist.hour, now_ist.minute) in target_times and
                current_slot not in run_slots
            )

            if should_run:
                logger.info(f"=== SCHEDULED REPORT TRIGGER ===")
                logger.info(f"Current server time: {current_time_str}")
                logger.info(f"Target time reached: {now_ist.hour:02d}:{now_ist.minute:02d} IST")

                # Send the report
                success = send_report()

                if success:
                    run_slots.add(current_slot)
                    logger.info(f"Next scheduled run: {now_ist.date() + timedelta(days=1)} at {target_times_str}")
                else:
                    logger.info("Report failed, will retry next day at the same time")

                logger.info("=== END OF SCHEDULED RUN ===")
            else:
                # Log current status periodically (every hour)
                if now_ist.minute == 0 and now_ist.second < 5:
                    logger.info(f"Waiting for next scheduled run at {target_times_str}")
                    logger.info(f"Current time: {current_time_str}")

            # Sleep for 1 minute to check again
            time.sleep(60)

    except KeyboardInterrupt:
        logger.info("Scheduler stopped by user")
    except Exception as e:
        logger.error(f"Scheduler error: {e}")
        import traceback
        traceback.print_exc()
        logger.error("Exception details:")
        logger.error(f"  Exception type: {type(e).__name__}")
        logger.error(f"  Exception message: {str(e)}")
        logger.error(f"  Traceback: {traceback.format_exc()}")

def run_scheduler():
    """
    Run the production scheduler to send reports daily at configured times.
    """
    print("\n" + "=" * 80)
    print("TOKEN USAGE REPORT SCHEDULER - PRODUCTION MODE")
    print("=" * 80)

    # Get schedule from environment variable
    schedule_str = os.environ.get("SCHEDULE_TIMES", "1:0")
    schedule_times = []
    for time_slot in schedule_str.split(","):
        if ":" in time_slot:
            hour, minute = time_slot.split(":")
            schedule_times.append(f"{hour}:{int(minute):02d}")

    print(f"Sending reports daily at {', '.join(schedule_times)} IST")
    print(f"Timezone: {IST}")
    print("Press Ctrl+C to stop")
    print("=" * 80 + "\n")

    # Check for existing lock file
    if check_lock_file():
        print("✗ Another scheduler instance is already running!")
        print("Please stop the existing scheduler before starting a new one.")
        sys.exit(1)

    # Create lock file
    if not create_lock_file():
        print("✗ Failed to create lock file!")
        sys.exit(1)

    # Register cleanup function
    atexit.register(remove_lock_file)

    # Start the scheduler in a separate thread
    scheduler_thread = threading.Thread(
        target=scheduler_loop,
        kwargs={'target_times': None},  # Will read from SCHEDULE_TIMES env var
        daemon=True
    )
    scheduler_thread.start()

    # Keep the main thread alive
    try:
        global scheduler_running
        while scheduler_thread.is_alive() and scheduler_running:
            time.sleep(1)
    except KeyboardInterrupt:
        scheduler_running = False
        print("\nStopping scheduler...")
        sys.exit(0)

if __name__ == "__main__":
    run_scheduler()