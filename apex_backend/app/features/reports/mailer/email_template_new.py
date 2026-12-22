"""
Email Template Module for Token Usage Reports

This module provides HTML email template generation functions.
"""

from datetime import datetime
from typing import List, Tuple, Dict, Any

def format_number(num: int) -> str:
    """
    Format a number with commas for thousands separators.

    Args:
        num (int): Number to format

    Returns:
        str: Formatted number string
    """
    return f"{num:,}"

def create_email_template(
    records: List,
    columns: List[str],
    report_date: str,
    total_registered_users: int = 0,
    total_active_users: int = 0,
    total_nse_gpt_users: int = 0,
    total_helpdesk_users: int = 0,
    total_ocr_users: int = 0,
    total_marketplace_users: int = 0
) -> str:
    """
    Create HTML email template for token usage report.

    Args:
        records (List): List of data records
        columns (List[str]): Column names
        report_date (str): Report date in 'YYYY-MM-DD' format
        total_registered_users (int): Total registered users count
        total_active_users (int): Total active users count
        total_nse_gpt_users (int): Total NSE-GPT users count
        total_helpdesk_users (int): Total Helpdesk users count
        total_ocr_users (int): Total OCR users count
        total_marketplace_users (int): Total Marketplace users count

    Returns:
        str: HTML email content
    """
    # Parse report date
    try:
        report_dt = datetime.strptime(report_date, '%Y-%m-%d')
        report_date_str = report_dt.strftime('%d %B %Y')
    except ValueError:
        report_date_str = report_date

    # Calculate totals from records
    total_input = 0
    total_output = 0
    total_tokens = 0

    for record in records:
        try:
            total_input += record[0] if len(record) > 0 else 0
            total_output += record[1] if len(record) > 1 else 0
            total_tokens += record[2] if len(record) > 2 else 0
        except (IndexError, TypeError):
            continue

    # Model grouping
    model_data = {}
    for record in records:
        try:
            model_name = record[4] if len(record) > 4 else 'Unknown'
            input_tokens = record[0] if len(record) > 0 else 0
            output_tokens = record[1] if len(record) > 1 else 0
            total = record[2] if len(record) > 2 else 0

            if model_name not in model_data:
                model_data[model_name] = {'input': 0, 'output': 0, 'total': 0}
            model_data[model_name]['input'] += input_tokens
            model_data[model_name]['output'] += output_tokens
            model_data[model_name]['total'] += total
        except (IndexError, TypeError):
            continue

    # Build the HTML string
    html_parts = []

    # Add CSS
    css = """
        body { font-family: Arial, sans-serif; line-height: 1.6; margin: 0; padding: 0; color: #000; background-color: #fff; }
        .container { max-width: 800px; margin: 0 auto; padding: 20px; }
        .header { background-color: #f3f4f6; color: #333; padding: 30px; text-align: left; border-radius: 8px 8px 0 0; }
        .header h1 { margin: 0; font-size: 24px; font-weight: bold; color: #333; }
        .header p { margin: 10px 0 0 0; font-size: 14px; color: #666; }
        .summary-section { margin: 20px 0; }
        .summary-section h2 { font-size: 18px; font-weight: bold; color: #666; }
        table { width: 100%; border-collapse: collapse; margin: 10px 0; font-size: 14px; }
        th, td { border: 1px solid #ddd; padding: 10px; text-align: left; }
        th { background-color: #f3f4f6; color: #333; font-weight: bold; }
        .footer { margin-top: 30px; padding: 15px; text-align: center; color: #666; font-size: 12px; border-top: 1px solid #ddd; }
        @media (max-width: 600px) {
            .container { padding: 10px; }
            .header { padding: 20px; }
            .header h1 { font-size: 20px; }
            td, th { padding: 8px 6px; font-size: 12px; }
        }
    """

    html_parts.append(f"""<!DOCTYPE html>
<html>
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Token Usage Report - {report_date}</title>
    <style>
{css}
    </style>
</head>
<body>
    <div class="container">
        <div class="header">
            <h1>Apex Daily Token Usage</h1>
            <p>Reporting Date (IST): {report_date_str}</p>
        </div>

        <div class="summary-section">
            <h2>Daily Summary</h2>
            <table>
                <tr style="background-color: #f3f4f6; color: #333;">
                    <th style="border:1px solid #ddd;padding:10px;text-align:left;width:50%;">Metrics</th>
                    <th style="border:1px solid #ddd;padding:10px;text-align:right;">Values</th>
                </tr>
""")

    # Add rows only if values are greater than 0
    if total_registered_users > 0:
         html_parts.append(f"""                <tr>
                      <td style="border:1px solid #ddd;padding:10px;text-align:left;background-color:#ffffff;">Total Registered WFA Users</td>
                      <td style="border:1px solid #ddd;padding:10px;text-align:right;background-color:#ffffff;">{format_number(total_registered_users)}</td>
                 </tr>
""")
    if total_active_users > 0:
         html_parts.append(f"""                <tr>
                      <td style="border:1px solid #ddd;padding:10px;text-align:left;background-color:#ffffff;">Cumulative NSEGPT Users (Ever Accessed)</td>
                      <td style="border:1px solid #ddd;padding:10px;text-align:right;background-color:#ffffff;">{format_number(total_active_users)}</td>
                   
                </tr>
 """)
    if total_nse_gpt_users > 0:
        html_parts.append(f"""                <tr>
                    <td style="border:1px solid #ddd;padding:10px;text-align:left;background-color:#ffffff;">Daily Active NSEGPT Users (Previous Day)</td>
                    <td style="border:1px solid #ddd;padding:10px;text-align:right;background-color:#ffffff;">{format_number(total_nse_gpt_users)}</td>
                </tr>
""")
    if total_helpdesk_users > 0:
        html_parts.append(f"""                <tr>
                    <td style="border:1px solid #ddd;padding:10px;text-align:left;background-color:#ffffff;">Total Helpdesk Users</td>
                    <td style="border:1px solid #ddd;padding:10px;text-align:right;background-color:#ffffff;">{format_number(total_helpdesk_users)}</td>
                </tr>
""")
#     if total_ocr_users > 0:
#         html_parts.append(f"""                <tr>
#                     <td style="border:1px solid #ddd;padding:10px;text-align:left;background-color:#ffffff;">Total OCR Users</td>
#                     <td style="border:1px solid #ddd;padding:10px;text-align:right;background-color:#ffffff;">{format_number(total_ocr_users)}</td>
#                 </tr>
# """)
#     if total_marketplace_users > 0:
#         html_parts.append(f"""                <tr>
#                     <td style="border:1px solid #ddd;padding:10px;text-align:left;background-color:#ffffff;">Total Marketplace Users</td>
#                     <td style="border:1px solid #ddd;padding:10px;text-align:right;background-color:#ffffff;">{format_number(total_marketplace_users)}</td>
#                 </tr>
# """)

    html_parts.append(f"""            </table>
        </div>

        <div class="summary-section">
            <h2>Model-wise Breakdown</h2>
            <table>
                <tr style="background-color: #f3f4f6; color: #333;">
                    <th style="border:1px solid #ddd;padding:10px;text-align:left;">Model Name</th>
                    <th style="border:1px solid #ddd;padding:10px;text-align:left;">Input Tokens</th>
                    <th style="border:1px solid #ddd;padding:10px;text-align:left;">Output Tokens</th>
                    <th style="border:1px solid #ddd;padding:10px;text-align:left;">Total Tokens</th>
                </tr>
""")

    # Add model rows
    for model_name, data in model_data.items():
        html_parts.append(f"""                <tr>
                    <td style="border:1px solid #ddd;padding:10px;text-align:left;background-color:#ffffff;font-weight:bold;color:#333;">{model_name}</td>
                    <td style="border:1px solid #ddd;padding:10px;text-align:left;background-color:#ffffff;">{format_number(data['input'])}</td>
                    <td style="border:1px solid #ddd;padding:10px;text-align:left;background-color:#ffffff;">{format_number(data['output'])}</td>
                    <td style="border:1px solid #ddd;padding:10px;text-align:left;background-color:#ffffff;">{format_number(data['total'])}</td>
                </tr>
""")

    # Add total row
    html_parts.append(f"""                <tr style="background-color: #f7f7f7; color: #333; font-weight: bold;">
                    <td style="border:1px solid #ddd;padding:10px;text-align:left;">Total</td>
                    <td style="border:1px solid #ddd;padding:10px;text-align:left;">{format_number(total_input)}</td>
                    <td style="border:1px solid #ddd;padding:10px;text-align:left;">{format_number(total_output)}</td>
                    <td style="border:1px solid #ddd;padding:10px;text-align:left;">{format_number(total_tokens)}</td>
                </tr>
            </table>
        </div>

        <div class="footer">
            This is an automated system-generated report of APEX-DEV™r © 2026
        </div>
    </div>
</body>
</html>""")

    return "".join(html_parts)