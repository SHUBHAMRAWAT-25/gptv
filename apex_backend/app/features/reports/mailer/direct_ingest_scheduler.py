"""
Scheduler to run direct_insert_logs every 6 hours at 00:30, 06:30, 12:30, and 18:30 IST.

This scheduler runs the direct_insert_logs.py script to sync user-feature logs
into the MAIL_APEX table at the following times daily:
  - 00:30 IST (midnight + 30 minutes)
  - 06:30 IST (6:30 AM)
  - 12:30 IST (noon + 30 minutes)
  - 18:30 IST (6:30 PM)

The pattern repeats every 6 hours: 00:30 -> 06:30 -> 12:30 -> 18:30 -> 00:30 (next day)

Usage:
    python3 direct_ingest_scheduler.py              # foreground
    nohup python3 direct_ingest_scheduler.py &      # background

Environment:
    DIRECT_INGEST_INTERVAL  seconds between checks (default: 60)
    CONDA_ENV               conda environment name (default: ApexAI)
    LOG_FILE_PATH           path to the log file (default: logs/apex-user-feature.log)
"""

import os
import sys
import time
import logging
import atexit
from datetime import datetime, timedelta
import threading
from zoneinfo import ZoneInfo

# Add the current directory to Python path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# Timezone configuration - use IST (Asia/Kolkata)
IST = ZoneInfo("Asia/Kolkata")

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('direct_ingest_scheduler.log'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

# Global flag to control scheduler state
scheduler_running = True

# Lock file to prevent multiple instances
LOCK_FILE = "direct_ingest_scheduler.lock"

# Directory containing direct_insert_logs.py (the APEX backend package dir).
# Override with the DIRECT_INSERT_LOGS_DIR env var if the server layout differs.
# Default path: /aimlappdev1/user/apex_be/apex_backend/mailer/direct_insert_logs.py
DIRECT_INSERT_LOGS_DIR = os.environ.get(
    "DIRECT_INSERT_LOGS_DIR",
    "/aimlappdev1/user/apex_be/apex_backend/mailer",
)

# Conda environment name for running direct_insert_logs.py
# Override with the CONDA_ENV env var if the environment name differs
CONDA_ENV = os.environ.get("CONDA_ENV", "ApexAI")

# Daily schedule (IST) - every 6 hours at 00:30, 06:30, 12:30, and 18:30
# 00:30 -> first run of the day (midnight + 30 min)
# 06:30 -> second run (6:30 AM)
# 12:30 -> third run (noon + 30 min)
# 18:30 -> fourth run (6:30 PM)
INGEST_HOUR_1, INGEST_MINUTE_1 = 0, 30
INGEST_HOUR_2, INGEST_MINUTE_2 = 6, 30
INGEST_HOUR_3, INGEST_MINUTE_3 = 12, 50
INGEST_HOUR_4, INGEST_MINUTE_4 = 18, 30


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


def next_occurrence(now_ist, hour, minute):
    """
    Return the next datetime (IST) at which hour:minute occurs
    (later today, or tomorrow if it has already passed).
    """
    candidate = now_ist.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if candidate <= now_ist:
        candidate += timedelta(days=1)
    return candidate


def run_direct_ingest():
    """
    Run direct_insert_logs.py to sync user-feature logs into MAIL_APEX.
    
    Runs as a subprocess (not an in-process import) because
    direct_insert_logs.py sets its own ORACLE_* env vars at import time,
    which would otherwise pollute this process.
    
    The target_date is the previous day's date to ensure logs from the previous
    day are ingested (since logs are written during the day and may not be
    complete for the current day).
    """
    now_ist = datetime.now(IST)
    # Use previous day's date to ensure logs are complete
    target_date = (now_ist.date() - timedelta(days=1)).strftime('%Y-%m-%d')
    
    logger.info("=== SCHEDULED DIRECT INGEST TRIGGER ===")
    logger.info(f"Syncing user-feature logs for {target_date} (previous day) into MAIL_APEX...")
    
    try:
        script_dir = os.path.abspath(DIRECT_INSERT_LOGS_DIR)
        script_path = os.path.join(script_dir, "direct_insert_logs.py")
        if not os.path.exists(script_path):
            logger.error(f"✗ direct_insert_logs.py not found at {script_path}")
            logger.error(f"  Set DIRECT_INSERT_LOGS_DIR to the directory containing it (currently: {script_dir})")
            return False
        
        # Use conda run to execute the script within the ApexAI environment
        # This ensures the conda environment is properly activated
        conda_bin = os.environ.get("CONDA_BIN", "conda")
        
        # Build the conda run command
        # conda run -n ApexAI python /path/to/direct_insert_logs.py <date>
        cmd = [conda_bin, "run", "-n", CONDA_ENV, "python", script_path, target_date]
        logger.info(f"Running: {' '.join(cmd)}")
        logger.info(f"Using conda environment: {CONDA_ENV}")
        
        # Set environment variables for the subprocess
        env = os.environ.copy()
        # Set LOG_FILE_PATH if not already set
        if "LOG_FILE_PATH" not in env:
            # Default log file path in the script's directory
            env["LOG_FILE_PATH"] = os.path.join(script_dir, "..", "logs", "apex-user-feature.log")
        logger.info(f"Log file path: {env.get('LOG_FILE_PATH')}")
        
        import subprocess
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=900,
            cwd=script_dir,
            env=env,
        )
        
        if proc.stdout:
            for line in proc.stdout.strip().splitlines():
                logger.info(f"  [direct-ingest] {line}")
        if proc.stderr:
            for line in proc.stderr.strip().splitlines():
                logger.error(f"  [direct-ingest] {line}")
        
        if proc.returncode == 0:
            logger.info(f"✓ Direct ingest completed for {target_date}")
            return True
        
        logger.error(f"✗ Direct ingest exited with code {proc.returncode}")
        return False
        
    except Exception as e:
        logger.error(f"✗ Direct ingest failed: {e}")
        import traceback
        logger.error(f"  Traceback: {traceback.format_exc()}")
        return False


def scheduler_loop():
    """
    Main scheduler loop. Runs direct_insert_logs at 00:30, 06:30, 12:30, and 18:30 IST daily.
    
    Uses absolute next-occurrence times instead of an "is it the target
    minute?" check, so a job can never be skipped due to sleep drift.
    """
    global scheduler_running
    logger.info(
        f"Starting production scheduler: direct ingest at {INGEST_HOUR_1:02d}:{INGEST_MINUTE_1:02d} IST, "
        f"{INGEST_HOUR_2:02d}:{INGEST_MINUTE_2:02d} IST, {INGEST_HOUR_3:02d}:{INGEST_MINUTE_3:02d} IST, "
        f"and {INGEST_HOUR_4:02d}:{INGEST_MINUTE_4:02d} IST daily..."
    )
    logger.info("Press Ctrl+C to stop the scheduler")
    
    next_ingest_1 = None
    next_ingest_2 = None
    next_ingest_3 = None
    next_ingest_4 = None
    
    try:
        while scheduler_running:
            now_ist = datetime.now(IST)
            
            if next_ingest_1 is None:
                next_ingest_1 = next_occurrence(now_ist, INGEST_HOUR_1, INGEST_MINUTE_1)
            if next_ingest_2 is None:
                next_ingest_2 = next_occurrence(now_ist, INGEST_HOUR_2, INGEST_MINUTE_2)
            if next_ingest_3 is None:
                next_ingest_3 = next_occurrence(now_ist, INGEST_HOUR_3, INGEST_MINUTE_3)
            if next_ingest_4 is None:
                next_ingest_4 = next_occurrence(now_ist, INGEST_HOUR_4, INGEST_MINUTE_4)
            
            # Job 1: direct ingest at 00:30
            if now_ist >= next_ingest_1:
                logger.info(f"Current server time: {now_ist.strftime('%Y-%m-%d %H:%M:%S %Z')}")
                success = run_direct_ingest()
                if success:
                    logger.info("Direct ingest completed — next run in 6 hours")
                else:
                    logger.info("Direct ingest failed, will retry next scheduled time")
                next_ingest_1 = next_occurrence(datetime.now(IST), INGEST_HOUR_1, INGEST_MINUTE_1)
                logger.info(f"Next scheduled ingest (00:30): {next_ingest_1.strftime('%Y-%m-%d %H:%M:%S %Z')}")
            
            # Job 2: direct ingest at 06:30
            if now_ist >= next_ingest_2:
                logger.info(f"Current server time: {now_ist.strftime('%Y-%m-%d %H:%M:%S %Z')}")
                success = run_direct_ingest()
                if success:
                    logger.info("Direct ingest completed — next run in 6 hours")
                else:
                    logger.info("Direct ingest failed, will retry next scheduled time")
                next_ingest_2 = next_occurrence(datetime.now(IST), INGEST_HOUR_2, INGEST_MINUTE_2)
                logger.info(f"Next scheduled ingest (06:30): {next_ingest_2.strftime('%Y-%m-%d %H:%M:%S %Z')}")
            
            # Job 3: direct ingest at 12:30
            if now_ist >= next_ingest_3:
                logger.info(f"Current server time: {now_ist.strftime('%Y-%m-%d %H:%M:%S %Z')}")
                success = run_direct_ingest()
                if success:
                    logger.info("Direct ingest completed — next run in 6 hours")
                else:
                    logger.info("Direct ingest failed, will retry next scheduled time")
                next_ingest_3 = next_occurrence(datetime.now(IST), INGEST_HOUR_3, INGEST_MINUTE_3)
                logger.info(f"Next scheduled ingest (12:30): {next_ingest_3.strftime('%Y-%m-%d %H:%M:%S %Z')}")
            
            # Job 4: direct ingest at 18:30
            if now_ist >= next_ingest_4:
                logger.info(f"Current server time: {now_ist.strftime('%Y-%m-%d %H:%M:%S %Z')}")
                success = run_direct_ingest()
                if success:
                    logger.info("Direct ingest completed — next run in 6 hours")
                else:
                    logger.info("Direct ingest failed, will retry next scheduled time")
                next_ingest_4 = next_occurrence(datetime.now(IST), INGEST_HOUR_4, INGEST_MINUTE_4)
                logger.info(f"Next scheduled ingest (18:30): {next_ingest_4.strftime('%Y-%m-%d %H:%M:%S %Z')}")
            
            # Hourly heartbeat
            if now_ist.minute == 0 and now_ist.second < 10:
                logger.info(
                    f"Waiting — next ingest (00:30): {next_ingest_1.strftime('%Y-%m-%d %H:%M:%S')}, "
                    f"(06:30): {next_ingest_2.strftime('%Y-%m-%d %H:%M:%S')}, "
                    f"(12:30): {next_ingest_3.strftime('%Y-%m-%d %H:%M:%S')}, "
                    f"(18:30): {next_ingest_4.strftime('%Y-%m-%d %H:%M:%S')} IST"
                )
            
            # Sleep until the next event, capped at 30s for responsiveness
            next_event = min(min(next_ingest_1, next_ingest_2), min(next_ingest_3, next_ingest_4))
            sleep_s = (next_event - datetime.now(IST)).total_seconds()
            time.sleep(max(1, min(30, sleep_s)))
            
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
    Run the production scheduler:
      - 00:30 IST: run direct_insert_logs to sync user-feature logs
      - 06:30 IST: run direct_insert_logs to sync user-feature logs
      - 12:30 IST: run direct_insert_logs to sync user-feature logs
      - 18:30 IST: run direct_insert_logs to sync user-feature logs
    """
    print("\n" + "=" * 80)
    print("DIRECT INGEST SCHEDULER - PRODUCTION MODE")
    print("=" * 80)
    print(f"Direct ingest daily at {INGEST_HOUR_1:02d}:{INGEST_MINUTE_1:02d} IST, "
          f"{INGEST_HOUR_2:02d}:{INGEST_MINUTE_2:02d} IST, "
          f"{INGEST_HOUR_3:02d}:{INGEST_MINUTE_3:02d} IST, "
          f"and {INGEST_HOUR_4:02d}:{INGEST_MINUTE_4:02d} IST")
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
