-- Stored Procedures for APEX Mailer Report
-- File: mailer_stored_procedures.sql
--
-- Total registered users come from llm.env (TOTAL_REGISTERED_USERS).
-- Active users are every distinct USER_ID in MAIL_APEX. The count grows
-- when a new member is added and is not the daily NSE-GPT count.
-- NSE-GPT, OCR, Help Desk, and Marketplace stay as that day's feature counts.

-- Procedure 1: GET_ACTIVE_USERS
-- All-time distinct USER_ID count from MAIL_APEX.
CREATE OR REPLACE PROCEDURE GET_ACTIVE_USERS(
    p_total OUT NUMBER
)
AS
BEGIN
    SELECT COUNT(DISTINCT USER_ID)
    INTO p_total
    FROM MAIL_APEX;

    IF p_total IS NULL THEN
        p_total := 0;
    END IF;
EXCEPTION
    WHEN NO_DATA_FOUND THEN
        p_total := 0;
END GET_ACTIVE_USERS;
/

-- Procedure 2: GET_FEATURE_COUNTS_BY_DATE
-- Feature counts for one report date. Does not return active users.
CREATE OR REPLACE PROCEDURE GET_FEATURE_COUNTS_BY_DATE(
    p_date IN VARCHAR2,
    p_cursor OUT SYS_REFCURSOR
)
AS
BEGIN
    OPEN p_cursor FOR
    SELECT
        COUNT(DISTINCT CASE WHEN FEATURE_NAME = 'CHATBOT' THEN USER_ID END) AS nse_gpt_users,
        COUNT(DISTINCT CASE WHEN FEATURE_NAME = 'IMAGE_SUMMARY' THEN USER_ID END) AS ocr_users,
        COUNT(DISTINCT CASE WHEN FEATURE_NAME = 'HELPDESK' THEN USER_ID END) AS helpdesk_users,
        COUNT(DISTINCT CASE WHEN FEATURE_NAME = 'MARKETPLACE' THEN USER_ID END) AS marketplace_users
    FROM MAIL_APEX
    WHERE TRUNC(TIMESTAMP) = TO_DATE(p_date, 'YYYY-MM-DD');
END GET_FEATURE_COUNTS_BY_DATE;
/

-- Registered users are no longer read from this procedure.
BEGIN
    EXECUTE IMMEDIATE 'DROP PROCEDURE GET_TOTAL_REGISTERED_USERS';
EXCEPTION
    WHEN OTHERS THEN
        IF SQLCODE != -4043 THEN
            RAISE;
        END IF;
END;
/

GRANT EXECUTE ON GET_ACTIVE_USERS TO dbuser;
GRANT EXECUTE ON GET_FEATURE_COUNTS_BY_DATE TO dbuser;
