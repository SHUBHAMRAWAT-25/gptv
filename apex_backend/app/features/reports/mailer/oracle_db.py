"""
Oracle Database Operations Module

This module provides functions to connect to Oracle database and execute queries.
It handles connection errors gracefully and returns results in a structured format.

Usage:
    from oracle_db import connect_db, fetch_token_usage

    try:
        conn = connect_db()
        records, columns = fetch_token_usage(conn, '2026-09-02')
        print(f"Found {len(records)} records")
    except Exception as e:
        print(f"Error: {e}")
"""

"""
Model mapping dictionary for LLM models.
Maps model_name values to their corresponding model_used values.
"""
# Import from config.py to use environment variable
try:
    from config import get_model_mapping
    MODEL_MAPPING = get_model_mapping()
except ImportError:
    # Fallback if config.py is not available
    MODEL_MAPPING = {
        #'apex-coder-core': 'qwen 3 coder next',
        #'apex-coder-max': 'qwen 3 coder next',
        'apex-vision': 'Devstral-small-24B'
    }

# Try to import oracledb first (thin mode - no client required), fall back to cx_Oracle
try:
    import oracledb as db_driver
    # oracledb 3.x uses thin mode by default, no initialization needed
    USE_ORACLEDB = True
except ImportError:
    import cx_Oracle as db_driver
    USE_ORACLEDB = False

from db_config import get_db_config, get_dsn, get_apex_db_config, get_apex_dsn

def connect_db():
    """
    Establish a connection to the Oracle database.

    Returns:
        db_driver.Connection: Database connection object (cx_Oracle or oracledb)

    Raises:
        db_driver.Error: If connection fails
    """
    config = get_db_config()

    try:
        if USE_ORACLEDB:
            # oracledb thin mode connection (default in 3.x, no client required)
            connection = db_driver.connect(
                user=config['user'],
                password=config['password'],
                dsn=get_dsn()
            )
        else:
            # cx_Oracle connection
            connection = db_driver.connect(
                user=config['user'],
                password=config['password'],
                dsn=get_dsn()
            )
        print(f"? Successfully connected to Oracle database using {'oracledb (thin mode)' if USE_ORACLEDB else 'cx_Oracle'}")
        return connection

    except db_driver.Error as error:
        print(f"? Database connection failed!")
        print(f"  Error: {error}")
        raise

def fetch_token_usage(connection, selected_date):
    """
    Fetch token usage data for a specific date.

    This function executes a parameterized SQL query to retrieve token usage
    information from the LLM_DAILY_USAGE table.

    Args:
        connection: Active Oracle database connection
        selected_date (str): Date in 'YYYY-MM-DD' format to filter records

    Returns:
        tuple: (records, columns) where:
            - records (list): List of tuples containing the query results
            - columns (list): List of column names from the result set

    Query Fields:
        - PROMPT_TOKENS: Number of input tokens
        - COMPLETION_TOKENS: Number of output tokens
        - total_tokens: Total token count
        - model_name: Name of the LLM model
        - model_used: Display name of the model
        - timestamp: When the usage occurred

    Example:
        >>> conn = connect_db()
        >>> records, columns = fetch_token_usage(conn, '2026-09-02')
        >>> for row in records:
        ...     print(row)
    """
    # SQL query to fetch token usage data for apex-prod team
    # Using TO_DATE to convert the string to Oracle DATE type
    # Using CASE statement to map model_name to model_used
    # Team name is configurable via environment variable
    try:
        from config import get_app_config
        app_config = get_app_config()
        team_name = app_config.get("team_name", "APEX-PROD")
    except ImportError:
        team_name = "APEX-PROD"

    query = f"""
        SELECT
            PROMPT_TOKENS,
            COMPLETION_TOKENS,
            total_tokens,
            model_name,
            CASE
               -- WHEN UPPER(model_name) IN ('APEX-CODER-CORE', 'APEX-CODER-MAX') THEN CAST('qwen 3 coder next' AS VARCHAR2(100))
                -- WHEN UPPER(model_name) = 'APEX-VISION' THEN CAST('Devstral-small-24B' AS VARCHAR2(100))
                WHEN UPPER(model_name) = 'QWEN' THEN CAST('qwen 3.6' AS VARCHAR2(100))
                ELSE CAST(model_name AS VARCHAR2(100))
            END AS model_used,
            updated_at
        FROM LLM_DAILY_USAGE
        WHERE TRUNC(USAGE_DATE) = TO_DATE(:selected_date, 'YYYY-MM-DD')
          AND UPPER(Team_name) = '{team_name.upper()}'
          -- AND UPPER(model_name) in ('QWEN ','APEX-VISION ')
        ORDER BY updated_at DESC
    """

    try:
        # Create a cursor
        cursor = connection.cursor()

        # Execute the parameterized query
        # The date is converted to Oracle DATE type
        cursor.execute(query, selected_date=selected_date)

        # Fetch all records
        records = cursor.fetchall()

        # Get column names from cursor description
        columns = [desc[0] for desc in cursor.description]

        # Close the cursor
        cursor.close()

        return records, columns

    except db_driver.Error as error:
        print(f"? Query execution failed!")
        print(f"  Error: {error}")
        raise

def connect_apex_db():
    """
    Establish a connection to the Apex Oracle database (apexdb2).

    Returns:
        db_driver.Connection: Database connection object (cx_Oracle or oracledb)

    Raises:
        db_driver.Error: If connection fails
    """
    apex_config = get_apex_db_config()

    try:
        if USE_ORACLEDB:
            # oracledb thin mode connection
            connection = db_driver.connect(
                user=apex_config['user'],
                password=apex_config['password'],
                dsn=get_apex_dsn()
            )
        else:
            # cx_Oracle connection
            connection = db_driver.connect(
                user=apex_config['user'],
                password=apex_config['password'],
                dsn=get_apex_dsn()
            )
        print(f"? Successfully connected to Apex Oracle database using {'oracledb (thin mode)' if USE_ORACLEDB else 'cx_Oracle'}")
        return connection

    except db_driver.Error as error:
        print(f"? Apex database connection failed!")
        print(f"  Error: {error}")
        raise

def fetch_active_users(selected_date):
    """
    Fetch the total number of active users for a specific date.

    This function counts unique USER_IDs from the MAIL_APEX table
    in the apexdb2 database to determine the number of active users for the selected date.
    MAIL_APEX is the same source used for the per-feature usage counts.

    Args:
        selected_date (str): Date in 'YYYY-MM-DD' format to filter records

    Returns:
        int: Total number of active users (unique USER_IDs)

    Example:
        >>> active_users = fetch_active_users('2026-09-02')
        >>> print(f"Active users: {active_users}")
    """
    # SQL query to count unique USER_IDs for the selected date
    query = """
        SELECT COUNT(DISTINCT USER_ID) AS active_users
        FROM MAIL_APEX
        WHERE TRUNC(TIMESTAMP) = TO_DATE(:selected_date, 'YYYY-MM-DD')
    """

    connection = None
    try:
        # Create a cursor
        connection = connect_apex_db()
        cursor = connection.cursor()

        # Execute the parameterized query
        cursor.execute(query, selected_date=selected_date)

        # Fetch the result
        result = cursor.fetchone()

        # Close the cursor
        cursor.close()

        # Return the count or 0 if no results
        return result[0] if result and result[0] is not None else 0

    except db_driver.Error as error:
        print(f"? Query execution failed!")
        print(f"  Error: {error}")
        raise  # Re-raise the exception so it can be caught by the caller

    finally:
        if connection:
            try:
                connection.close()
            except:
                pass

def fetch_nse_gpt_users(selected_date):
    """
    Fetch the total number of NSE-GPT users for a specific date.

    This function counts unique USER_IDs from the AUDIT_LOGS table
    where FEATURE is any of the NSE-GPT features (chat, upload_chat, meeting_notes, research, ppt, pdf_summary, code_debugger, email_assistant).

    Args:
        selected_date (str): Date in 'YYYY-MM-DD' format to filter records

    Returns:
        int: Total number of NSE-GPT users (unique USER_IDs)

    Example:
        >>> nse_gpt_users = fetch_nse_gpt_users('2026-09-02')
        >>> print(f"NSE-GPT users: {nse_gpt_users}")
    """
    # SQL query to count unique USER_IDs for NSE-GPT features
    query = """
        SELECT COUNT(DISTINCT USER_ID) AS nse_gpt_users
        FROM AUDIT_LOGS
        WHERE TRUNC(created_at) = TO_DATE(:selected_date, 'YYYY-MM-DD')
          AND UPPER(FEATURE) IN (
            'CHAT', 'UPLOAD_CHAT', 'MEETING_NOTES', 'RESEARCH',
            'PPT', 'PDF_SUMMARY', 'CODE_DEBUGGER', 'EMAIL_ASSISTANT'
          )
    """

    connection = None
    try:
        # Create a cursor
        connection = connect_apex_db()
        cursor = connection.cursor()

        # Execute the parameterized query
        cursor.execute(query, selected_date=selected_date)

        # Fetch the result
        result = cursor.fetchone()

        # Close the cursor
        cursor.close()

        # Return the count or 0 if no results
        return result[0] if result and result[0] is not None else 0

    except db_driver.Error as error:
        print(f"? Query execution failed!")
        print(f"  Error: {error}")
        raise  # Re-raise the exception so it can be caught by the caller

    finally:
        if connection:
            try:
                connection.close()
            except:
                pass

def fetch_ocr_users(selected_date):
    """
    Fetch the total number of OCR users for a specific date.

    This function counts unique USER_IDs from the AUDIT_LOGS table
    where FEATURE is any of the OCR features (upload_image_ocr, image_summary, page_image_summary).

    Args:
        selected_date (str): Date in 'YYYY-MM-DD' format to filter records

    Returns:
        int: Total number of OCR users (unique USER_IDs)

    Example:
        >>> ocr_users = fetch_ocr_users('2026-09-02')
        >>> print(f"OCR users: {ocr_users}")
    """
    # SQL query to count unique USER_IDs for OCR features
    # Updated to include more OCR-related features for comprehensive counting
    query = """
        SELECT COUNT(DISTINCT USER_ID) AS ocr_users
        FROM AUDIT_LOGS
        WHERE TRUNC(created_at) = TO_DATE(:selected_date, 'YYYY-MM-DD')
          AND UPPER(FEATURE) IN (
            'UPLOAD_IMAGE_OCR', 'IMAGE_SUMMARY', 'PAGE_IMAGE_SUMMARY',
            'OCR', 'IMAGE_OCR', 'DOCUMENT_OCR', 'PDF_OCR'
          )
    """

    connection = None
    try:
        # Create a cursor
        connection = connect_apex_db()
        cursor = connection.cursor()

        # Execute the parameterized query
        cursor.execute(query, selected_date=selected_date)

        # Fetch the result
        result = cursor.fetchone()

        # Close the cursor
        cursor.close()

        # Return the count or 0 if no results
        return result[0] if result and result[0] is not None else 0

    except db_driver.Error as error:
        print(f"? Query execution failed!")
        print(f"  Error: {error}")
        raise  # Re-raise the exception so it can be caught by the caller

    finally:
        if connection:
            try:
                connection.close()
            except:
                pass

def fetch_helpdesk_users(selected_date):
    """
    Fetch the total number of Help Desk users for a specific date.

    This function counts unique USER_IDs from the AUDIT_LOGS table
    where FEATURE is 'page_helpdesk'.

    Args:
        selected_date (str): Date in 'YYYY-MM-DD' format to filter records

    Returns:
        int: Total number of Help Desk users (unique USER_IDs)

    Example:
        >>> helpdesk_users = fetch_helpdesk_users('2026-09-02')
        >>> print(f"Help Desk users: {helpdesk_users}")
    """
    # SQL query to count unique USER_IDs for Help Desk feature
    query = """
        SELECT COUNT(DISTINCT USER_ID) AS helpdesk_users
        FROM AUDIT_LOGS
        WHERE TRUNC(created_at) = TO_DATE(:selected_date, 'YYYY-MM-DD')
          AND UPPER(FEATURE) = 'PAGE_HELPDESK'
    """

    connection = None
    try:
        # Create a cursor
        connection = connect_apex_db()
        cursor = connection.cursor()

        # Execute the parameterized query
        cursor.execute(query, selected_date=selected_date)

        # Fetch the result
        result = cursor.fetchone()

        # Close the cursor
        cursor.close()

        # Return the count or 0 if no results
        return result[0] if result and result[0] is not None else 0

    except db_driver.Error as error:
        print(f"? Query execution failed!")
        print(f"  Error: {error}")
        raise  # Re-raise the exception so it can be caught by the caller

    finally:
        if connection:
            try:
                connection.close()
            except:
                pass

def fetch_marketplace_users(selected_date):
    """
    Fetch the total number of Marketplace users for a specific date.

    This function counts unique USER_IDs from the AUDIT_LOGS table
    where FEATURE is any of the Marketplace features (marketplace_user_role, agents_marketplace, conversations).

    Args:
        selected_date (str): Date in 'YYYY-MM-DD' format to filter records

    Returns:
        int: Total number of Marketplace users (unique USER_IDs)

    Example:
        >>> marketplace_users = fetch_marketplace_users('2026-09-02')
        >>> print(f"Marketplace users: {marketplace_users}")
    """
    # SQL query to count unique USER_IDs for Marketplace features
    query = """
        SELECT COUNT(DISTINCT USER_ID) AS marketplace_users
        FROM AUDIT_LOGS
        WHERE TRUNC(created_at) = TO_DATE(:selected_date, 'YYYY-MM-DD')
          AND UPPER(FEATURE) IN (
            'MARKETPLACE_USER_ROLE', 'AGENTS_MARKETPLACE', 'CONVERSATIONS'
          )
    """

    connection = None
    try:
        # Create a cursor
        connection = connect_apex_db()
        cursor = connection.cursor()

        # Execute the parameterized query
        cursor.execute(query, selected_date=selected_date)

        # Fetch the result
        result = cursor.fetchone()

        # Close the cursor
        cursor.close()

        # Return the count or 0 if no results
        return result[0] if result and result[0] is not None else 0

    except db_driver.Error as error:
        print(f"? Query execution failed!")
        print(f"  Error: {error}")
        raise  # Re-raise the exception so it can be caught by the caller

    finally:
        if connection:
            try:
                connection.close()
            except:
                pass

def close_db(connection):
    """
    Close the database connection.

    Args:
        connection: Oracle database connection to close
    """
    if connection:
        try:
            connection.close()
            print("? Database connection closed")
        except db_driver.Error as error:
            print(f"? Error closing connection: {error}")

if __name__ == "__main__":
    # Test the database functions
    driver_name = 'oracledb (thin mode)' if USE_ORACLEDB else 'cx_Oracle'
    print("\n" + "=" * 50)
    print(f"ORACLE DATABASE TEST ({driver_name})")
    print("=" * 50)

    try:
        # Connect to database
        conn = connect_db()

        # Fetch data for today
        from datetime import datetime
        today = datetime.now().strftime('%Y-%m-%d')
        print(f"\nFetching data for: {today}\n")

        records, columns = fetch_token_usage(conn, today)

        # Display results
        print(f"Records found: {len(records)}")
        print(f"Columns: {columns}")

        if records:
            print("\nSample data:")
            for row in records[:5]:
                print(f"  {row}")

        # Close connection
        close_db(conn)

    except Exception as e:
        print(f"\n? Test failed: {e}")

    print("=" * 50 + "\n")