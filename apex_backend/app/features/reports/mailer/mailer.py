"""
Mailer Module for Token Usage Reports

This module provides functionality to send email notifications with token usage reports.
It can be used as a standalone script or integrated into the main application.

Features:
- Send email notifications with HTML reports
- Support for multiple recipients (To, CC)
- Detailed logging
- Error handling and retries
- Configuration management
"""

import os
import sys
import logging
import requests
import time
from datetime import datetime, timedelta
from typing import Optional, Dict, List, Any
from zoneinfo import ZoneInfo

# ============================================================
# CONFIGURATION
# ============================================================

# Timezone configuration
IST = ZoneInfo("Asia/Kolkata")

# Email API Configuration - Load from environment variables
try:
    from config import get_email_config
    email_config = get_email_config()
    EMAIL_API_URL = email_config["api_url"]
    AUTH_TOKEN = email_config["auth_token"]
    DEFAULT_EMAIL_FROM = email_config["from_email"]
    DEFAULT_EMAIL_TO = email_config["to_emails"]
    DEFAULT_EMAIL_CC = email_config["cc_emails"]
    DEFAULT_APP_NAME = email_config["app_name"]
except ImportError:
    # Fallback to hardcoded values if config.py is not available
    EMAIL_API_URL = "https://uatnotificationsplitter.nse.co.in:8060/v3/email/send"
    AUTH_TOKEN = os.environ.get("EMAIL_AUTH_TOKEN", "")
    DEFAULT_EMAIL_FROM = "donotreply@nse.co.in"
    DEFAULT_EMAIL_TO = os.environ.get("EMAIL_TO", "")
    DEFAULT_EMAIL_CC = os.environ.get("EMAIL_CC", "")
    DEFAULT_APP_NAME = "MF_UAT"

# Logging configuration
LOG_FILE = os.path.abspath("mailer.log")
EMAIL_LOG_FILE = os.path.abspath("mailer_details.log")

# ============================================================
# LOGGER SETUP
# ============================================================

def setup_logging():
    """Setup logging configuration for mailer module"""
    # Main logger for scheduler and general logs
    logger = logging.getLogger("sypha_mailer")
    logger.setLevel(logging.INFO)
    logger.handlers.clear()

    file_handler = logging.FileHandler(LOG_FILE)
    console_handler = logging.StreamHandler(sys.stdout)

    formatter = logging.Formatter(
        "%(asctime)s | %(levelname)s | %(message)s"
    )

    file_handler.setFormatter(formatter)
    console_handler.setFormatter(formatter)

    logger.addHandler(file_handler)
    logger.addHandler(console_handler)

    # Separate logger for email-specific logs
    email_logger = logging.getLogger("sypha_email")
    email_logger.setLevel(logging.INFO)
    email_logger.handlers.clear()

    email_file_handler = logging.FileHandler(EMAIL_LOG_FILE)
    email_formatter = logging.Formatter(
        "%(asctime)s | %(levelname)s | %(message)s"
    )
    email_file_handler.setFormatter(email_formatter)
    email_logger.addHandler(email_file_handler)

    logger.info("LOGGER INITIALIZED")
    email_logger.info("EMAIL LOGGER INITIALIZED")

    return logger, email_logger

# Initialize loggers
logger, email_logger = setup_logging()

# ============================================================
# EMAIL SERVICE
# ============================================================

class EmailService:
    """
    Email service for sending token usage reports.

    Args:
        api_url (str): Email API endpoint
        auth_token (str): Authorization token
        from_email (str): Sender email address
        app_name (str): Application name for tracking
    """

    def __init__(
        self,
        api_url: str = EMAIL_API_URL,
        auth_token: str = AUTH_TOKEN,
        from_email: str = DEFAULT_EMAIL_FROM,
        app_name: str = DEFAULT_APP_NAME
    ):
        self.api_url = api_url
        self.auth_token = auth_token
        self.from_email = from_email
        self.app_name = app_name

    def send_email(
        self,
        to_emails: str,
        subject: str,
        html_content: str,
        cc_emails: Optional[str] = None,
        bcc_emails: Optional[str] = None,
        retry_count: int = 3,
        retry_delay: int = 5
    ) -> Dict[str, Any]:
        """
        Send email with HTML content.

        Args:
            to_emails (str): Comma-separated list of recipient emails
            subject (str): Email subject
            html_content (str): HTML content for email body
            cc_emails (str, optional): Comma-separated list of CC emails
            bcc_emails (str, optional): Comma-separated list of BCC emails
            retry_count (int): Number of retry attempts
            retry_delay (int): Delay between retries in seconds

        Returns:
            Dict[str, Any]: Response data including status, success flag, and message

        Raises:
            requests.exceptions.RequestException: If all retry attempts fail
        """
        if cc_emails is None:
            cc_emails = ""
        if bcc_emails is None:
            bcc_emails = ""

        email_logger.info("=== EMAIL SEND START ===")
        email_logger.info("Subject: %s", subject)
        email_logger.info("From: %s", self.from_email)
        email_logger.info("To: %s", to_emails)
        email_logger.info("CC: %s", cc_emails)
        email_logger.info("BCC: %s", bcc_emails)
        email_logger.info("HTML Content Length: %d characters", len(html_content))

        headers = {
            "Authorization": self.auth_token
        }

        files = {
            "Authorization": (None, self.auth_token),
            "from": (None, self.from_email),
            "to": (None, to_emails),
            "cc": (None, cc_emails),
            "bcc": (None, bcc_emails),
            "subject": (None, subject),
            "html": (None, html_content),
            "appName": (None, self.app_name)
        }

        last_exception = None

        for attempt in range(1, retry_count + 1):
            try:
                logger.info("Sending email attempt %d/%d", attempt, retry_count)
                response = requests.post(
                    self.api_url,
                    headers=headers,
                    files=files,
                    verify=False,
                    timeout=30
                )

                logger.info("Email API Status: %s", response.status_code)
                logger.info("Email API Response: %s", response.text)
                email_logger.info("API Status Code: %s", response.status_code)
                email_logger.info("API Response: %s", response.text)

                if response.status_code == 200:
                    email_logger.info("=== EMAIL SEND SUCCESS ===")
                    return {
                        "status": "success",
                        "status_code": response.status_code,
                        "message": "Email sent successfully",
                        "response": response.text
                    }
                else:
                    email_logger.info("=== EMAIL SEND FAILED ===")
                    return {
                        "status": "failed",
                        "status_code": response.status_code,
                        "message": f"Email API returned status {response.status_code}",
                        "response": response.text
                    }

            except requests.exceptions.RequestException as e:
                last_exception = e
                logger.warning("Email send attempt %d failed: %s", attempt, str(e))
                if attempt < retry_count:
                    logger.info("Retrying in %d seconds...", retry_delay)
                    time.sleep(retry_delay)
                continue

        email_logger.info("=== EMAIL SEND FAILED AFTER RETRIES ===")
        raise last_exception

# ============================================================
# REPORT MAILER
# ============================================================

class TokenUsageMailer:
    """
    Token Usage Report Mailer

    Handles sending token usage reports via email with proper formatting and logging.
    """

    def __init__(
        self,
        email_service: Optional[EmailService] = None,
        default_to: Optional[str] = None,
        default_cc: Optional[str] = None,
        default_bcc: Optional[str] = None
    ):
        """
        Initialize the TokenUsageMailer.

        Args:
            email_service (EmailService, optional): Custom email service instance
            default_to (str, optional): Default recipient emails
            default_cc (str, optional): Default CC emails
            default_bcc (str, optional): Default BCC emails
        """
        self.email_service = email_service or EmailService()
        self.default_to = default_to or DEFAULT_EMAIL_TO
        self.default_cc = default_cc or DEFAULT_EMAIL_CC
        self.default_bcc = default_bcc or ""

    def send_token_usage_report(
        self,
        html_report: str,
        report_date: datetime,
        to_emails: Optional[str] = None,
        cc_emails: Optional[str] = None,
        bcc_emails: Optional[str] = None,
        subject_suffix: str = ""
    ) -> Dict[str, Any]:
        """
        Send token usage report via email.

        Args:
            html_report (str): HTML content of the token usage report
            report_date (datetime): Date of the report
            to_emails (str, optional): Custom recipient emails
            cc_emails (str, optional): Custom CC emails
            bcc_emails (str, optional): Custom BCC emails
            subject_suffix (str, optional): Additional text for email subject

        Returns:
            Dict[str, Any]: Result of email sending operation
        """
        to_email = to_emails or self.default_to
        cc_email = cc_emails if cc_emails is not None else self.default_cc
        bcc_email = bcc_emails if bcc_emails is not None else self.default_bcc

        subject = f"Token Usage Report{subject_suffix} - {report_date.strftime('%Y-%m-%d')}"

        logger.info("Sending token usage report for %s", report_date)
        email_logger.info("=== TOKEN USAGE REPORT EMAIL START ===")
        email_logger.info("Report Date: %s", report_date)
        email_logger.info("Subject: %s", subject)
        email_logger.info("To: %s", to_email)
        email_logger.info("CC: %s", cc_email)
        email_logger.info("BCC: %s", bcc_email)

        try:
            result = self.email_service.send_email(
                to_emails=to_email,
                subject=subject,
                html_content=html_report,
                cc_emails=cc_email,
                bcc_emails=bcc_email
            )

            if result["status"] == "success":
                email_logger.info("=== TOKEN USAGE REPORT EMAIL SUCCESS ===")
                logger.info("Token usage report sent successfully")
            else:
                email_logger.info("=== TOKEN USAGE REPORT EMAIL FAILED ===")
                logger.error("Failed to send token usage report: %s", result["message"])

            return result

        except Exception as e:
            email_logger.info("=== TOKEN USAGE REPORT EMAIL ERROR ===")
            logger.exception("Error sending token usage report: %s", str(e))
            return {
                "status": "error",
                "message": str(e),
                "exception": type(e).__name__
            }

    def send_confirmation_email(
        self,
        html_report: str,
        report_date: datetime,
        to_emails: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Send confirmation copy of token usage report.

        Args:
            html_report (str): HTML content of the token usage report
            report_date (datetime): Date of the report
            to_emails (str, optional): Custom recipient emails for confirmation

        Returns:
            Dict[str, Any]: Result of email sending operation
        """
        to_email = to_emails or DEFAULT_EMAIL_TO

        subject = f"Token Usage Report - {report_date.strftime('%Y-%m-%d')} (Confirmation Copy)"

        logger.info("Sending confirmation email for %s", report_date)
        email_logger.info("=== CONFIRMATION EMAIL SEND START ===")
        email_logger.info("Report Date: %s", report_date)
        email_logger.info("Subject: %s", subject)
        email_logger.info("To: %s", to_email)
        email_logger.info("CC: (none)")

        try:
            result = self.email_service.send_email(
                to_emails=to_email,
                subject=subject,
                html_content=html_report,
                cc_emails=""
            )

            if result["status"] == "success":
                email_logger.info("=== CONFIRMATION EMAIL SEND SUCCESS ===")
                logger.info("Confirmation email sent successfully")
            else:
                email_logger.info("=== CONFIRMATION EMAIL SEND FAILED ===")
                logger.error("Failed to send confirmation email: %s", result["message"])

            return result

        except Exception as e:
            email_logger.info("=== CONFIRMATION EMAIL SEND ERROR ===")
            logger.exception("Error sending confirmation email: %s", str(e))
            return {
                "status": "error",
                "message": str(e),
                "exception": type(e).__name__
            }

# ============================================================
# SCHEDULER UTILITIES
# ============================================================

class ReportScheduler:
    """
    Report Scheduler for automated token usage reporting.

    Handles scheduling and sending reports at specific times.
    """

    def __init__(
        self,
        mailer: TokenUsageMailer,
        target_hours: Optional[List[int]] = None,
        target_minutes: Optional[List[int]] = None,
        allowed_run_days: Optional[List[int]] = None,
        check_interval: int = 30
    ):
        """
        Initialize the ReportScheduler.

        Args:
            mailer (TokenUsageMailer): Mailer instance to use for sending reports
            target_hours (List[int], optional): Hours to run reports (0-23, default: [1, 13, 19] for 1 AM, 1 PM, 7 PM)
            target_minutes (List[int], optional): Minutes to run reports (0-59, default: [0])
            allowed_run_days (List[int], optional): List of weekdays (0=Monday, 6=Sunday)
            check_interval (int): Interval in seconds between checks
        """
        self.mailer = mailer
        self.target_hours = target_hours or [1, 13, 19]  # 1 AM, 1 PM, 7 PM
        self.target_minutes = target_minutes or [0]
        self.allowed_run_days = allowed_run_days or [1, 2, 3, 4, 5]  # Monday-Friday
        self.check_interval = check_interval
        self.last_run_date = None

    def should_run_now(self) -> bool:
        """
        Check if reports should be sent now.

        Returns:
            bool: True if reports should be sent, False otherwise
        """
        now = datetime.now(IST)
        return (
            now.hour in self.target_hours and
            now.minute in self.target_minutes and
            now.weekday() in self.allowed_run_days and
            self.last_run_date != now.date()
        )

    def run_scheduler(self):
        """
        Run the scheduler loop indefinitely.

        This method will continuously check if it's time to send reports
        and send them when appropriate.
        """
        logger.info("Starting scheduler...")

        while True:
            try:
                if self.should_run_now():
                    now = datetime.now(IST)
                    report_date = now.date() - timedelta(days=1)  # Yesterday's data

                    logger.info("Sending scheduled report for %s", report_date)

                    # In a real implementation, you would fetch the HTML report here
                    # For now, we'll simulate it with a placeholder
                    html_report = f"""
                    <html>
                    <body>
                        <h1>Token Usage Report for {report_date}</h1>
                        <p>This is a scheduled report sent automatically.</p>
                    </body>
                    </html>
                    """

                    # Send the report
                    result = self.mailer.send_token_usage_report(
                        html_report=html_report,
                        report_date=report_date
                    )

                    # Send confirmation
                    confirmation_result = self.mailer.send_confirmation_email(
                        html_report=html_report,
                        report_date=report_date
                    )

                    if result["status"] == "success" and confirmation_result["status"] == "success":
                        self.last_run_date = now.date()
                        logger.info("Scheduled report sent successfully")
                        email_logger.info("=== SCHEDULED REPORT SENT SUCCESSFULLY ===")
                        email_logger.info("Report Date: %s", report_date)
                    else:
                        logger.error("Failed to send scheduled report")

                time.sleep(self.check_interval)

            except Exception as e:
                logger.exception("Scheduler error: %s", str(e))
                time.sleep(60)  # Wait longer after an error

# ============================================================
# UTILITY FUNCTIONS
# ============================================================

def create_test_report():
    """
    Create a test HTML report for demonstration purposes.

    Returns:
        str: HTML content of a test report
    """
    # Create test data records
    test_records = [
        [532976, 603606, 593371, 1, '2026-09-03 10:00:00', '2026-09-03', 'apex-coder-core'],
        [0, 0, 0, 1, '2026-09-03 11:00:00', '2026-09-03', 'apex-coder-max']
    ]
    test_columns = ['INPUT_TOKENS', 'OUTPUT_TOKENS', 'TOTAL_TOKENS', 'RECORD_COUNT', 'MODEL_USED', 'REPORT_DATE', 'MODEL_NAME']

    # Import the new template function
    try:
        from email_template_new import create_email_template
        return create_email_template(
            test_records,
            test_columns,
            '2026-09-03',
            #total_registered_users=8819,
            total_active_users=4,
            total_nse_gpt_users=0,
            total_helpdesk_users=0,
            total_ocr_users=0
        )
    except ImportError:
        # Fallback to simple HTML if new template not available
        return f"""
        <!DOCTYPE html>
        <html>
        <head>
            <meta charset="UTF-8">
            <meta name="viewport" content="width=device-width, initial-scale=1.0">
            <title>Token Usage Report - Test</title>
            <style>
                body {{ font-family: Arial, sans-serif; line-height: 1.6; margin: 0; padding: 0; color: #000; background-color: #fff; }}
                .container {{ max-width: 800px; margin: 0 auto; padding: 20px; }}
                .header {{ background-color: #f3f4f6; color: #333; padding: 30px; text-align: left; border-radius: 8px 8px 0 0; }}
                .header h1 {{ margin: 0; font-size: 24px; font-weight: bold; color: #333; }}
                .header p {{ margin: 10px 0 0 0; font-size: 14px; color: #666; }}
                table {{ width: 100%; border-collapse: collapse; margin: 10px 0; font-size: 14px; }}
                th, td {{ border: 1px solid #ddd; padding: 10px; text-align: left; }}
                th {{ background-color: #f3f4f6; color: #333; font-weight: bold; }}
                .footer {{ margin-top: 30px; padding: 15px; text-align: center; color: #666; font-size: 12px; border-top: 1px solid #ddd; }}
                @media (max-width: 600px) {{ .container {{ padding: 10px; }} .header {{ padding: 20px; }} .header h1 {{ font-size: 20px; }} td, th {{ padding: 8px 6px; font-size: 12px; }} }}
            </style>
        </head>
        <body>
            <div class="container">
                <div class="header">
                    <h1>Apex Daily Token Usage</h1>
                    <p>Reporting Date (IST): 03 September 2026</p>
                </div>

                <h2 style="font-size: 18px; font-weight: bold; margin: 20px 0 10px 0; color: #666;">Daily Summary</h2>
                <table style="width: 100%; border-collapse: collapse; margin: 10px 0; font-size: 14px; border: 1px solid #ddd;">
                    <tr style="background-color: #f3f4f6; color: #333;">
                        <th style="border:1px solid #ddd;padding:10px;text-align:left;width:50%;">Metrics</th>
                        <th style="border:1px solid #ddd;padding:10px;text-align:right;">Values</th>
                    </tr>
                    <tr>
                        <td style="border:1px solid #ddd;padding:10px;text-align:left;background-color:#ffffff;">Total Registered Users</td>
                        <td style="border:1px solid #ddd;padding:10px;text-align:right;background-color:#ffffff;">8,819</td>
                    </tr>
                    <tr>
                        <td style="border:1px solid #ddd;padding:10px;text-align:left;background-color:#ffffff;">Total Active Users</td>
                        <td style="border:1px solid #ddd;padding:10px;text-align:right;background-color:#ffffff;">4</td>
                    </tr>
                    <tr>
                        <td style="border:1px solid #ddd;padding:10px;text-align:left;background-color:#ffffff;">Total NSE-GPT Users</td>
                        <td style="border:1px solid #ddd;padding:10px;text-align:right;background-color:#ffffff;">0</td>
                    </tr>
                    <tr>
                        <td style="border:1px solid #ddd;padding:10px;text-align:left;background-color:#ffffff;">Total Helpdesk Users</td>
                        <td style="border:1px solid #ddd;padding:10px;text-align:right;background-color:#ffffff;">0</td>
                    </tr>
                    <tr>
                        <td style="border:1px solid #ddd;padding:10px;text-align:left;background-color:#ffffff;">Total OCR Users</td>
                        <td style="border:1px solid #ddd;padding:10px;text-align:right;background-color:#ffffff;">0</td>
                    </tr>
                </table>

                <h2 style="font-size: 18px; font-weight: bold; margin: 30px 0 10px 0; color: #666;">Model-wise Breakdown</h2>
                <table style="width: 100%; border-collapse: collapse; margin: 10px 0; font-size: 14px; border: 1px solid #ddd;">
                    <tr style="background-color: #f3f4f6; color: #333;">
                        <th style="border:1px solid #ddd;padding:10px;text-align:left;">Model Name</th>
                        <th style="border:1px solid #ddd;padding:10px;text-align:left;">Input Tokens</th>
                        <th style="border:1px solid #ddd;padding:10px;text-align:left;">Output Tokens</th>
                        <th style="border:1px solid #ddd;padding:10px;text-align:left;">Total Tokens</th>
                    </tr>
                    <tr>
                        <td style="border:1px solid #ddd;padding:10px;text-align:left;background-color:#ffffff;font-weight:bold;color:#333;">Qwen 3 Coder Next</td>
                        <td style="border:1px solid #ddd;padding:10px;text-align:left;background-color:#ffffff;">532,976</td>
                        <td style="border:1px solid #ddd;padding:10px;text-align:left;background-color:#ffffff;">603,606</td>
                        <td style="border:1px solid #ddd;padding:10px;text-align:left;background-color:#ffffff;">593,371</td>
                    </tr>
                    <tr style="background-color: #f7f7f7; color: #333; font-weight: bold;">
                        <td style="border:1px solid #ddd;padding:10px;text-align:left;">Total</td>
                        <td style="border:1px solid #ddd;padding:10px;text-align:left;">532,976</td>
                        <td style="border:1px solid #ddd;padding:10px;text-align:left;">603,606</td>
                        <td style="border:1px solid #ddd;padding:10px;text-align:left;">593,371</td>
                    </tr>
                </table>

                <div class="footer">
                    This is an automated system-generated report of APEX-DEV™r © 2026
                </div>
            </div>
        </body>
        </html>
        """

def send_test_email():
    """
    Send a test email to verify the mailer configuration.

    This function can be used to test the email service before using it in production.
    """
    logger.info("Sending test email...")

    # Create test report
    html_report = create_test_report()
    report_date = datetime.now(IST)

    # Create mailer instance
    mailer = TokenUsageMailer()

    # Send test email
    result = mailer.send_token_usage_report(
        html_report=html_report,
        report_date=report_date,
        subject_suffix=" [TEST]"
    )

    if result["status"] == "success":
        logger.info("Test email sent successfully!")
        print("\n✓ Test email sent successfully!")
        print(f"  Status Code: {result.get('status_code', 'N/A')}")
        print(f"  Message: {result.get('message', 'N/A')}")
    else:
        logger.error("Test email failed: %s", result.get("message", "Unknown error"))
        print(f"\n✗ Test email failed: {result.get('message', 'Unknown error')}")

    return result

def send_report_for_date(date_str, to_emails=None, cc_emails=None):
    """
    Send token usage report for a specific date.

    Args:
        date_str (str): Date in 'YYYY-MM-DD' format or 'today'
        to_emails (str, optional): Custom recipient emails
        cc_emails (str, optional): Custom CC emails

    Returns:
        dict: Result of the email sending operation
    """
    try:
        # Determine the date
        if date_str.lower() == "today":
            report_date = datetime.now(IST).date()
        else:
            report_date = datetime.strptime(date_str, '%Y-%m-%d').date()

        logger.info(f"Preparing to send report for {report_date}")

        # Create test HTML report (in production, replace with actual data)
        html_report = create_test_report()
        # Replace the date in the test report
        html_report = html_report.replace("Test", str(report_date))

        # Create mailer instance
        mailer = TokenUsageMailer(
            default_to=to_emails or DEFAULT_EMAIL_TO,
            default_cc=cc_emails or DEFAULT_EMAIL_CC
        )

        # Send the report
        result = mailer.send_token_usage_report(
            html_report=html_report,
            report_date=report_date,
            subject_suffix=" - Automated Report"
        )

        return result

    except Exception as e:
        logger.exception(f"Error sending report for {date_str}: {e}")
        return {
            "status": "error",
            "message": str(e)
        }

# ============================================================
# MAIN ENTRY POINT
# ============================================================

def parse_command_line_args():
    """
    Parse command line arguments.

    Returns:
        tuple: (command, args_dict)
    """
    if len(sys.argv) < 2:
        return "help", {}

    command = sys.argv[1].lower()
    args = {}

    # Parse additional arguments
    i = 2
    while i < len(sys.argv):
        arg = sys.argv[i]
        if arg.startswith("--"):
            # Handle flag arguments
            if "=" in arg:
                key, value = arg[2:].split("=", 1)
                args[key.lower()] = value
            else:
                key = arg[2:]
                args[key.lower()] = True
            i += 1
        else:
            # Positional argument (date)
            if command == "send" and i == 2:
                args["date"] = sys.argv[i]
            i += 1

    return command, args

def main():
    """
    Main entry point for the mailer module.

    Usage:
        python mailer.py [command] [options]

    Commands:
        test        - Send a test email
        send [date] - Send report for specific date or today
        scheduler   - Run the scheduler (for production use)
        help        - Show this help message

    Options:
        --to EMAILS    - Custom recipient emails (comma-separated)
        --cc EMAILS    - Custom CC emails (comma-separated)
    """
    command, args = parse_command_line_args()

    if command == "test":
        result = send_test_email()
        if result["status"] == "success":
            print("\n✓ Test email sent successfully!")
        else:
            print(f"\n✗ Test email failed: {result.get('message', 'Unknown error')}")

    elif command == "send":
        if "date" not in args:
            print("Error: Please specify a date. Use 'today' or 'YYYY-MM-DD' format.")
            print("Example: python mailer.py send today")
            print("Example: python mailer.py send 2026-09-02")
            sys.exit(1)

        date_str = args["date"]
        to_emails = args.get("to")
        cc_emails = args.get("cc")

        result = send_report_for_date(date_str, to_emails, cc_emails)

        print("\n" + "=" * 80)
        print("EMAIL SENDING RESULT")
        print("=" * 80)

        if result["status"] == "success":
            print("✓ Email sent successfully!")
            print(f"  Status Code: {result.get('status_code', 'N/A')}")
            print(f"  Message: {result.get('message', 'N/A')}")
        elif result["status"] == "failed":
            print("✗ Email sending failed!")
            print(f"  Status Code: {result.get('status_code', 'N/A')}")
            print(f"  Message: {result.get('message', 'N/A')}")
        else:
            print("✗ Error occurred!")
            print(f"  Error: {result.get('message', 'Unknown error')}")

        print("=" * 80 + "\n")

    elif command == "scheduler":
        mailer = TokenUsageMailer()
        # Run at 1 AM, 1 PM, and 7 PM
        scheduler = ReportScheduler(
            mailer,
            target_hours=18,  # 1 AM, 1 PM, 7 PM
            target_minutes=30  # At the start of each hour
        )
        scheduler.run_scheduler()

    elif command == "help":
        print("Token Usage Mailer")
        print("=" * 50)
        print("Usage: python mailer.py [command] [options]")
        print()
        print("Commands:")
        print("  test        - Send a test email")
        print("  send [date] - Send report for specific date or 'today'")
        print("  scheduler   - Run the scheduler (for production use)")
        print("  help        - Show this help message")
        print()
        print("Options:")
        print("  --to EMAILS    - Custom recipient emails (comma-separated)")
        print("  --cc EMAILS    - Custom CC emails (comma-separated)")
        print()
        print("Examples:")
        print("  python mailer.py test")
        print("  python mailer.py send today")
        print("  python mailer.py send 2026-09-02")
        print("  python mailer.py send today --to 'user1@nse.co.in' --cc 'user2@nse.co.in'")

    else:
        print(f"Unknown command: {command}")
        print("Use 'python mailer.py help' for available commands")
        sys.exit(1)

if __name__ == "__main__":
    main()