# Solution for ORA-01400 Error in user_likes Table

## Problem Description

When trying to add a reaction (like/dislike) to a marketplace agent, the following error occurs:

```
ORA-01400: cannot insert NULL into ("USER_LIKES"."USER_ID")
[SQL: INSERT INTO user_likes (user_id, agent_id, reaction_type, liked_at) VALUES (:user_id, :agent_id, :reaction_type, :liked_at) RETURNING user_likes.id INTO :ret_0]
[parameters: {'user_id': 'testuser', 'agent_id': 1783523211461, 'reaction_type': 'like', 'liked_at': datetime.datetime(2026, 7, 9, 4, 39, 40, 463702), 'ret_0': <oracledb.Var of type DB_TYPE_VARCHAR with value []>}]
```

## Root Cause Analysis

The issue is a **schema mismatch** between the SQLAlchemy model and the actual Oracle database:

1. **SQLAlchemy Model** (`database.py` line 266):
   ```python
   user_id = Column(String(50), nullable=False, index=True)
   ```
   The model defines `user_id` as `String(50)` to store usernames.

2. **Oracle Database Schema** (as shown in the screenshot):
   ```
   COLUMN_NAME | DATA_TYPE
   ------------|-----------
   USER_ID     | NUMBER(38,0)
   ```
   The actual database has `user_id` as `NUMBER(38,0)`.

3. **The Problem**:
   - The code tries to insert a string username `'testuser'` into a numeric column
   - Oracle rejects this with ORA-01400 (cannot insert NULL) because it can't convert the string to a number
   - The error message is misleading - it's not that the value is NULL, but that Oracle can't convert the string to a number

## Solution Options

### Option 1: Fix the Database Schema (Recommended)

The database schema should be altered to match the SQLAlchemy model:

```sql
ALTER TABLE user_likes
MODIFY (user_id VARCHAR2(50));
```

**Migration Script Available**:
- `migrate_user_likes_user_id.py` - Full migration script that handles data conversion
- `fix_user_likes_schema.py` - Direct schema fix script
- `fix_user_likes_immediate.py` - Immediate fix script (newly created)

### Option 2: Fix the Code (Temporary Workaround)

If you cannot alter the database schema immediately, you can modify the code to convert usernames to numeric user IDs. However, this requires:

1. Access to `TBL_APEX_USER_MANAGEMENT` table to map usernames to user IDs
2. Changes to multiple endpoints that use `user_id`

## Recommended Fix

**Run the migration script to alter the database schema**:

```bash
cd apex-backend-new/apex-backend/apex_backend/addons/marketplace
python migrate_user_likes_user_id.py
```

This script will:
1. Check if the table has data
2. If data exists, create a backup table with the correct schema
3. Copy data with `user_id` converted to VARCHAR2
4. Replace the original table
5. Verify the fix works

## Code Changes Made

The following code changes have been made to ensure compatibility:

1. **Removed manual ID generation** for `UserLike` objects (line 858-866 in routes.py):
   - Removed the conditional logic that manually set `id` for Oracle
   - Now lets the database auto-generate IDs using IDENTITY column

2. **Fixed user_id handling** (line 861 in routes.py):
   - Changed from `user_id=str(user_id)` to `user_id=user_id`
   - Since `login_id` is already a string, no conversion needed

3. **Updated filter query** (line 824 in routes.py):
   - Changed from `UserLike.user_id == str(user_id)` to `UserLike.user_id == user_id`
   - Removed unnecessary string conversion

## Verification

After running the migration script, you can verify the fix by:

1. Checking the column type:
   ```sql
   SELECT data_type FROM all_tab_columns
   WHERE table_name = 'USER_LIKES' AND column_name = 'USER_ID';
   ```

2. Testing the reaction endpoint:
   ```bash
   curl -X POST "http://localhost:8000/marketplace/agents/1783523211461/reaction?reaction_type=like&login_id=testuser&session_id=test"
   ```

3. The response should be:
   ```json
   {
     "message": "Reaction recorded",
     "reaction": "like",
     "like_count": 1,
     "dislike_count": 0
   }
   ```

## Additional Notes

- The `user_likes` table should have an IDENTITY column for the `id` field
- The `user_id` column should be `VARCHAR2(50)` to store usernames
- The `agent_id` column is correctly defined as `NUMBER(38,0)` and should remain so
- All other columns (`reaction_type`, `liked_at`) are correctly defined

## Files Modified

1. `routes.py` - Fixed user_id handling in `add_reaction()` function
2. `database.py` - Model already correctly defines `user_id` as String(50)

## Files Created

1. `fix_user_likes_immediate.py` - New immediate fix script
2. `SOLUTION_USER_LIKES_ERROR.md` - This solution document

## Next Steps

1. Run the migration script to fix the database schema
2. Restart the application
3. Test the reaction endpoint with various users
4. Monitor for any additional errors