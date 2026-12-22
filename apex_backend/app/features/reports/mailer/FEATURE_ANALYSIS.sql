-- SQL Queries for Feature Analysis
-- File: FEATURE_ANALYSIS.sql
-- Description: Queries to analyze FEATURE_NAME values in MAIL_APEX table

-- Query 1: Get all unique feature names
SELECT DISTINCT FEATURE_NAME
FROM MAIL_APEX
ORDER BY FEATURE_NAME;

-- Query 2: Count users per feature
SELECT
    FEATURE_NAME,
    COUNT(DISTINCT USER_ID) AS unique_users,
    COUNT(*) AS total_records
FROM MAIL_APEX
GROUP BY FEATURE_NAME
ORDER BY unique_users DESC;

-- Query 3: Get sample data to understand feature patterns
SELECT
    USER_ID,
    FEATURE_NAME,
    TIMESTAMP
FROM MAIL_APEX
WHERE ROWNUM <= 10
ORDER BY TIMESTAMP DESC;

-- Query 4: Find all unique feature names with their counts
SELECT
    FEATURE_NAME,
    COUNT(DISTINCT USER_ID) AS user_count,
    COUNT(*) AS usage_count,
    MIN(TIMESTAMP) AS first_usage,
    MAX(TIMESTAMP) AS last_usage
FROM MAIL_APEX
GROUP BY FEATURE_NAME
ORDER BY user_count DESC;

-- Query 5: Check for different variations of feature names
SELECT
    DISTINCT FEATURE_NAME,
    LENGTH(FEATURE_NAME) AS length,
    UPPER(FEATURE_NAME) AS upper_case
FROM MAIL_APEX
ORDER BY FEATURE_NAME;