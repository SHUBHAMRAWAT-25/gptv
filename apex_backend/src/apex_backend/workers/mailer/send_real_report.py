"""
Send Real Token Usage Report via Email

This script fetches actual token usage data from the Oracle database
and sends it via email using the mailer module.
"""

import sys
import os
import traceback
from datetime import datetime
from mailer import TokenUsageMailer, EmailService

# Add the current directory to Python path to import modules
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from oracle_db import connect_db, fetch_token_usage, close_db
from db_config import get_db_config
from email_template_new import create_email_template
from config import get_email_config, get_app_config

# Import the correct function to get feature counts from MAIL_APEX by date
from get_feature_counts_by_date import get_feature_counts_by_date

# All-time distinct USER_ID count via GET_ACTIVE_USERS
from get_registered_users import get_active_users

def send_error_notification(error_subject, error_message, error_traceback):
    """
    Send error notification email to admin (ERROR_NOTIFICATION_EMAIL)

    Args:
        error_subject (str): Subject of the error email
        error_message (str): Error message
        error_traceback (str): Full traceback

    Returns:
        dict: Result of the error notification
    """
    try:
        # Create error notification email
        error_html = f"""
        <!DOCTYPE html>
        <html>
        <head>
            <meta charset="UTF-8">
            <title>Error Notification - {error_subject}</title>
            <style>
                body {{ font-family: Arial, sans-serif; line-height: 1.6; margin: 0; padding: 20px; color: #000; background-color: #fff; }}
                .container {{ max-width: 800px; margin: 0 auto; padding: 20px; }}
                .header {{ background-color: #ffebee; color: #c62828; padding: 20px; border-radius: 8px 8px 0 0; }}
                .header h1 {{ margin: 0; font-size: 20px; font-weight: bold; }}
                .error-section {{ background-color: #fff; padding: 20px; border: 1px solid #ffcdd2; border-radius: 0 0 8px 8px; }}
                .error-message {{ color: #c62828; font-weight: bold; }}
                .traceback {{ background-color: #f5f5f5; padding: 15px; border-radius: 4px; font-family: monospace; font-size: 12px; overflow-x: auto; }}
                .footer {{ margin-top: 20px; padding: 15px; text-align: center; color: #666; font-size: 12px; }}
            </style>
        </head>
        <body>
            <div class="container">
                <div class="header">
                    <h1>⚠️ ERROR NOTIFICATION</h1>
                    <p>Reporting Date (IST): {datetime.now().strftime('%d %B %Y %H:%M:%S')}</p>
                </div>
                <div class="error-section">
                    <div class="error-message">
                        <strong>Error:</strong> {error_message}
                    </div>
                    <div style="margin-top: 15px;">
                        <strong>Traceback:</strong>
                        <div class="traceback">{error_traceback}</div>
                    </div>
                </div>
                <div class="footer">
                    This is an automated error notification from APEX-DEV™r © 2026
                </div>
            </div>
        </body>
        </html>
        """

        # Get email config
        email_config = get_email_config()

        # Create email service for error notification
        # Use a clean email service instance to avoid any default CC/BCC
        error_email_service = EmailService(
            api_url=email_config["api_url"],
            auth_token=email_config["auth_token"],
            from_email=email_config["from_email"],
            app_name=email_config["app_name"]
        )

        # Create mailer for error notification
        # Get error notification email from config (ERROR_NOTIFICATION_EMAIL)
        error_notification_email = email_config.get("error_notification_email", "")
        mailer = TokenUsageMailer(
            email_service=error_email_service,
            default_to=error_notification_email,
            default_cc="",  # No CC for error notifications
            default_bcc=""  # No BCC for error notifications
        )

        # Send error notification
        result = mailer.send_token_usage_report(
            html_report=error_html,
            report_date=datetime.now(),
            subject_suffix=f" - ERROR: {error_subject}",
            cc_emails="",  # Explicitly set no CC
            bcc_emails=""  # Explicitly set no BCC
        )

        return result

    except Exception as e:
        print(f"Failed to send error notification: {e}")
        return {
            "status": "error",
            "message": f"Failed to send error notification: {str(e)}"
        }

def send_real_token_usage_report(report_date_str, to_emails=None, cc_emails=None, bcc_emails=None):
    """
    Fetch real token usage data and send it via email.

    Args:
        report_date_str (str): Date in 'YYYY-MM-DD' format or 'today'
        to_emails (str, optional): Custom recipient emails
        cc_emails (str, optional): Custom CC emails
        bcc_emails (str, optional): Custom BCC emails

    Returns:
        tuple: (result dict, mailer instance or None)
    """
    mailer = None
    try:
        # Determine the date
        if report_date_str.lower() == "today":
            report_date = datetime.now().strftime('%Y-%m-%d')
        else:
            report_date = report_date_str

        print(f"Fetching real token usage data for {report_date}...")

        # Connect to database and fetch real data
        connection = None
        try:
            print("Connecting to Oracle database...")
            connection = connect_db()

            print("Executing query...")
            records, columns = fetch_token_usage(connection, report_date)

            if not records:
                print("No data found for the specified date.")
                return ({
                    "status": "no_data",
                    "message": f"No token usage records found for {report_date}"
                }, None)

            print(f"Found {len(records)} records.")

            # Initialize variables with default values
            total_registered_users = 0
            total_active_users = 0
            total_nse_gpt_users = 0
            total_ocr_users = 0
            total_helpdesk_users = 0
            total_marketplace_users = 0

            # Total registered users come from llm.env (TOTAL_REGISTERED_USERS)
            try:
                app_config = get_app_config()
                total_registered_users = int(app_config["total_registered_users"])
                print(f"Total registered users count: {total_registered_users}")
            except Exception as e:
                error_subject = f"Database/Ingestion Failure - {report_date}"
                error_message = f"Failed to read total registered users from llm.env: {str(e)}"
                error_traceback = traceback.format_exc()

                print(f"Error reading total registered users: {e}")
                print("Sending error notification to the admin...")

                # Send error notification to admin
                error_result = send_error_notification(error_subject, error_message, error_traceback)

                return ({
                    "status": "error",
                    "message": str(e),
                    "error_notification_sent": error_result.get("status") == "success"
                }, None)

            # GET_ACTIVE_USERS: all distinct USER_IDs. Grows when a new member is added.
            try:
                total_active_users = get_active_users()
                print(f"Active users count: {total_active_users}")
            except Exception as e:
                error_subject = f"Database/Ingestion Failure - {report_date}"
                error_message = f"Failed to fetch active users: {str(e)}"
                error_traceback = traceback.format_exc()

                print(f"Error fetching active users: {e}")
                print("Sending error notification to the admin...")

                # Send error notification to admin
                error_result = send_error_notification(error_subject, error_message, error_traceback)

                return ({
                    "status": "error",
                    "message": str(e),
                    "error_notification_sent": error_result.get("status") == "success"
                }, None)

            # Fetch user counts from MAIL_APEX table - this can fail, so wrap in try-except
            try:
                mail_apex_counts = get_feature_counts_by_date(report_date)
                total_nse_gpt_users = mail_apex_counts['chatbot']
                print(f"NSE-GPT users count: {total_nse_gpt_users}")

                total_ocr_users = mail_apex_counts['image_summary']
                print(f"OCR users count: {total_ocr_users}")

                total_helpdesk_users = mail_apex_counts['helpdesk']
                print(f"Help Desk users count: {total_helpdesk_users}")

                total_marketplace_users = mail_apex_counts['marketplace']
                print(f"Marketplace users count: {total_marketplace_users}")
            except Exception as e:
                error_subject = f"Database/Ingestion Failure - {report_date}"
                error_message = f"Failed to fetch feature counts for {report_date}: {str(e)}"
                error_traceback = traceback.format_exc()

                print(f"Error fetching feature counts: {e}")
                print("Sending error notification to the admin...")

                # Send error notification to admin
                error_result = send_error_notification(error_subject, error_message, error_traceback)

                return ({
                    "status": "error",
                    "message": str(e),
                    "error_notification_sent": error_result.get("status") == "success"
                }, None)

            # Generate HTML report using custom email template
            app_config = get_app_config()
            html_content = create_email_template(
                records, columns, report_date,
                total_registered_users=total_registered_users,
                total_active_users=total_active_users,
                total_nse_gpt_users=total_nse_gpt_users,
                total_helpdesk_users=total_helpdesk_users,
                total_ocr_users=total_ocr_users,
                total_marketplace_users=total_marketplace_users
            )

            # Create mailer instance with configuration from config.py
            email_config = get_email_config()
            email_service = EmailService(
                api_url=email_config["api_url"],
                auth_token=email_config["auth_token"],
                from_email=email_config["from_email"],
                app_name=email_config["app_name"]
            )

            mailer = TokenUsageMailer(
                email_service=email_service,
                default_to=to_emails or email_config["to_emails"],
                default_cc=cc_emails or email_config["cc_emails"],
                default_bcc=bcc_emails or email_config["bcc_emails"]
            )

            # Send the email
            print("Sending email...")
            result = mailer.send_token_usage_report(
                html_report=html_content,
                report_date=datetime.strptime(report_date, '%Y-%m-%d'),
                subject_suffix=" - Real Data Report"
            )

            return (result, mailer)

        except Exception as e:
            error_subject = f"Database/Ingestion Failure - {report_date}"
            error_message = f"Failed to fetch or process data for {report_date}: {str(e)}"
            error_traceback = traceback.format_exc()

            print(f"Error: {e}")
            print("Sending error notification to the admin...")

            # Send error notification to admin
            error_result = send_error_notification(error_subject, error_message, error_traceback)

            return ({
                "status": "error",
                "message": str(e),
                "error_notification_sent": error_result.get("status") == "success"
            }, None)

        finally:
            # Always close the database connection
            if connection:
                close_db(connection)

    except Exception as e:
        error_subject = f"Unexpected Error - {report_date}"
        error_message = f"Unexpected error occurred while processing report for {report_date}: {str(e)}"
        error_traceback = traceback.format_exc()

        print(f"Error: {e}")
        print("Sending error notification to the admin...")

        # Send error notification to admin
        error_result = send_error_notification(error_subject, error_message, error_traceback)

        return ({
            "status": "error",
            "message": str(e),
            "error_notification_sent": error_result.get("status") == "success"
        }, None)

def main():
    """Main function to send real token usage reports."""
    print("=" * 80)
    print("REAL TOKEN USAGE REPORT EMAIL SENDER")
    print("=" * 80)

    # Get the date to query
    if len(sys.argv) > 1:
        report_date = sys.argv[1]
    else:
        report_date = "today"

    print(f"\nSending real report for: {report_date}")

    # Send the email with real data
    result, mailer = send_real_token_usage_report(report_date)

    # Display results
    print("\n" + "=" * 80)
    print("EMAIL SENDING RESULT")
    print("=" * 80)

    if result["status"] == "success":
        print("✓ Email sent successfully!")
        print(f"  Status Code: {result.get('status_code', 'N/A')}")
        print(f"  Message: {result.get('message', 'N/A')}")
        if mailer:
            print(f"  To: {mailer.default_to}")
            print(f"  CC: {mailer.default_cc}")
            print(f"  BCC: {mailer.default_bcc}")
    elif result["status"] == "no_data":
        print("⚠ No data found!")
        print(f"  Message: {result.get('message', 'N/A')}")
    elif result["status"] == "failed":
        print("✗ Email sending failed!")
        print(f"  Status Code: {result.get('status_code', 'N/A')}")
        print(f"  Message: {result.get('message', 'N/A')}")
    else:
        print("✗ Error occurred!")
        print(f"  Error: {result.get('message', 'Unknown error')}")
        if result.get("error_notification_sent"):
            print("  ✓ Error notification sent to the admin")

    print("=" * 80 + "\n")

if __name__ == "__main__":
    main()