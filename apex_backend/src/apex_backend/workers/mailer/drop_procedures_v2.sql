-- =============================================================================
-- DROP STORED PROCEDURES FROM ORACLE DATABASE - VERSION 2
-- =============================================================================
-- File: drop_procedures_v2.sql
-- Description: SQL script to drop the stored procedures from Oracle database
--              Updated with correct procedure names from your screenshot
-- =============================================================================

-- Step 1: Disable any dependent jobs or schedules
BEGIN
    -- Disable the scheduled job if it exists
    DBMS_SCHEDULER.DISABLE(
        name => 'APEX_TOKEN_USAGE_REPORT'
    );
    COMMIT;
EXCEPTION
    WHEN OTHERS THEN
        DBMS_OUTPUT.PUT_LINE('No scheduled job found or already disabled: ' || SQLERRM);
END;
/

-- Step 2: Drop the stored procedures with correct names from your screenshot
-- =============================================================================

-- Drop GET_ACTIVE_USERS_COUNT procedure
BEGIN
    EXECUTE IMMEDIATE 'DROP PROCEDURE GET_ACTIVE_USERS_COUNT';
    COMMIT;
    DBMS_OUTPUT.PUT_LINE('Successfully dropped GET_ACTIVE_USERS_COUNT');
EXCEPTION
    WHEN OTHERS THEN
        DBMS_OUTPUT.PUT_LINE('Procedure GET_ACTIVE_USERS_COUNT does not exist or error: ' || SQLERRM);
END;
/

-- Drop GET_FEATURE_COUNTS_BY_DATE procedure
BEGIN
    EXECUTE IMMEDIATE 'DROP PROCEDURE GET_FEATURE_COUNTS_BY_DATE';
    COMMIT;
    DBMS_OUTPUT.PUT_LINE('Successfully dropped GET_FEATURE_COUNTS_BY_DATE');
EXCEPTION
    WHEN OTHERS THEN
        DBMS_OUTPUT.PUT_LINE('Procedure GET_FEATURE_COUNTS_BY_DATE does not exist or error: ' || SQLERRM);
END;
/

-- Drop GET_TOTAL_REGISTERED_USERS procedure
BEGIN
    EXECUTE IMMEDIATE 'DROP PROCEDURE GET_TOTAL_REGISTERED_USERS';
    COMMIT;
    DBMS_OUTPUT.PUT_LINE('Successfully dropped GET_TOTAL_REGISTERED_USERS');
EXCEPTION
    WHEN OTHERS THEN
        DBMS_OUTPUT.PUT_LINE('Procedure GET_TOTAL_REGISTERED_USERS does not exist or error: ' || SQLERRM);
END;
/

-- Drop USP_APEX_UPDATE_USER_MANAGEMENT procedure
BEGIN
    EXECUTE IMMEDIATE 'DROP PROCEDURE USP_APEX_UPDATE_USER_MANAGEMENT';
    COMMIT;
    DBMS_OUTPUT.PUT_LINE('Successfully dropped USP_APEX_UPDATE_USER_MANAGEMENT');
EXCEPTION
    WHEN OTHERS THEN
        DBMS_OUTPUT.PUT_LINE('Procedure USP_APEX_UPDATE_USER_MANAGEMENT does not exist or error: ' || SQLERRM);
END;
/

-- Step 3: Alternative method - Drop with schema prefix if needed
-- =============================================================================

-- Try dropping with schema prefix (replace SCHEMA_NAME with actual schema)
BEGIN
    EXECUTE IMMEDIATE 'DROP PROCEDURE SCHEMA_NAME.GET_ACTIVE_USERS_COUNT';
    COMMIT;
    DBMS_OUTPUT.PUT_LINE('Successfully dropped SCHEMA_NAME.GET_ACTIVE_USERS_COUNT');
EXCEPTION
    WHEN OTHERS THEN
        DBMS_OUTPUT.PUT_LINE('Procedure SCHEMA_NAME.GET_ACTIVE_USERS_COUNT does not exist or error: ' || SQLERRM);
END;
/

BEGIN
    EXECUTE IMMEDIATE 'DROP PROCEDURE SCHEMA_NAME.GET_FEATURE_COUNTS_BY_DATE';
    COMMIT;
    DBMS_OUTPUT.PUT_LINE('Successfully dropped SCHEMA_NAME.GET_FEATURE_COUNTS_BY_DATE');
EXCEPTION
    WHEN OTHERS THEN
        DBMS_OUTPUT.PUT_LINE('Procedure SCHEMA_NAME.GET_FEATURE_COUNTS_BY_DATE does not exist or error: ' || SQLERRM);
END;
/

BEGIN
    EXECUTE IMMEDIATE 'DROP PROCEDURE SCHEMA_NAME.GET_TOTAL_REGISTERED_USERS';
    COMMIT;
    DBMS_OUTPUT.PUT_LINE('Successfully dropped SCHEMA_NAME.GET_TOTAL_REGISTERED_USERS');
EXCEPTION
    WHEN OTHERS THEN
        DBMS_OUTPUT.PUT_LINE('Procedure SCHEMA_NAME.GET_TOTAL_REGISTERED_USERS does not exist or error: ' || SQLERRM);
END;
/

BEGIN
    EXECUTE IMMEDIATE 'DROP PROCEDURE SCHEMA_NAME.USP_APEX_UPDATE_USER_MANAGEMENT';
    COMMIT;
    DBMS_OUTPUT.PUT_LINE('Successfully dropped SCHEMA_NAME.USP_APEX_UPDATE_USER_MANAGEMENT');
EXCEPTION
    WHEN OTHERS THEN
        DBMS_OUTPUT.PUT_LINE('Procedure SCHEMA_NAME.USP_APEX_UPDATE_USER_MANAGEMENT does not exist or error: ' || SQLERRM);
END;
/

-- Step 4: Check if procedures still exist
-- =============================================================================

-- Query to check remaining procedures
BEGIN
    DBMS_OUTPUT.PUT_LINE('Checking for remaining procedures...');
    FOR proc_rec IN (
        SELECT object_name, object_type, owner
        FROM all_objects
        WHERE object_type = 'PROCEDURE'
        AND object_name IN ('GET_ACTIVE_USERS_COUNT', 'GET_FEATURE_COUNTS_BY_DATE', 'GET_TOTAL_REGISTERED_USERS', 'USP_APEX_UPDATE_USER_MANAGEMENT')
        ORDER BY object_name
    ) LOOP
        DBMS_OUTPUT.PUT_LINE('Procedure still exists: ' || proc_rec.owner || '.' || proc_rec.object_name);
    END LOOP;
    DBMS_OUTPUT.PUT_LINE('Check complete.');
EXCEPTION
    WHEN OTHERS THEN
        DBMS_OUTPUT.PUT_LINE('Error checking procedures: ' || SQLERRM);
END;
/

-- =============================================================================
-- INSTRUCTIONS FOR USING THIS SCRIPT IN SQL DEVELOPER
-- =============================================================================

/*
1. Open SQL Developer
2. Connect to your Oracle database with admin privileges
3. Open this script file: drop_procedures_v2.sql
4. Before executing, replace all instances of "SCHEMA_NAME" with the actual schema name
   (e.g., if your procedures are in schema "APEX", replace SCHEMA_NAME with APEX)
5. Execute the script (F5 or click Run button)
6. Check the output in the DBMS_OUTPUT view
7. All procedures should be dropped successfully
*/

-- =============================================================================
-- NOTES
-- =============================================================================

/*
- This script uses EXECUTE IMMEDIATE with exception handling to avoid errors
  if procedures don't exist
- All DROP statements include COMMIT to ensure changes are permanent
- The script first disables any scheduled jobs that might depend on these procedures
- After execution, check DBMS_OUTPUT for confirmation messages
- If procedures still exist, you may need to connect as the procedure owner or use DBA privileges
*/