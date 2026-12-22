# Complete Fix for ORA-01400 Error in user_likes Table

## Current Error
```
ORA-01400: cannot insert NULL into ("APEXDB1"."USER_LIKES"."ID")
[SQL: INSERT INTO user_likes (user_id, agent_id, reaction_type, liked_at) VALUES (:user_id, :agent_id, :reaction_type, :liked_at) RETURNING user_likes.id INTO :ret_0]
```

## Root Causes Identified

### Issue 1: ID Column is NULL
- The `id` column in the Oracle `user_likes` table has no default value
- The table doesn't have an IDENTITY column to auto-generate IDs
- The code must manually set the `id` value when inserting

### Issue 2: user_id Column Type Mismatch
- SQLAlchemy model defines `user_id` as `String(50)` (for usernames)
- Oracle database has `user_id` as `NUMBER(38,0)` (expecting numeric user ID)
- This causes conversion errors when inserting string usernames

## Complete Solution

### Step 1: Fix the Code (Already Applied)

The code in `routes.py` has been updated to:
1. Manually generate `id` for Oracle using timestamp: `like_id = int(time.time() * 1000)`
2. Pass the `id` when creating `UserLike` objects
3. Use `user_id` directly (already a string) without unnecessary conversions

### Step 2: Fix the Database Schema

You need to alter the Oracle database schema to match the SQLAlchemy model:

```sql
-- Option A: If table is empty (recommended for new deployments)
ALTER TABLE user_likes
MODIFY (user_id VARCHAR2(50));

-- Option B: If table has data (requires migration)
-- 1. Create backup table with correct schema
CREATE TABLE user_likes_backup AS
SELECT id, TO_CHAR(user_id) as user_id, agent_id, reaction_type, liked_at
FROM user_likes;

-- 2. Drop original table
DROP TABLE user_likes;

-- 3. Rename backup to original
ALTER TABLE user_likes_backup RENAME TO user_likes;
```

### Step 3: Verify the Fix

After applying the schema fix, test with:

```bash
curl -X POST "http://localhost:8000/marketplace/agents/1783523211461/reaction?reaction_type=like&login_id=testuser&session_id=test"
```

Expected response:
```json
{
  "message": "Reaction recorded",
  "reaction": "like",
  "like_count": 1,
  "dislike_count": 0
}
```

## Files Modified

1. **routes.py** - Fixed ID generation and user_id handling in `add_reaction()` function
   - Lines 858-866: Added manual ID generation for Oracle
   - Line 861: Use `user_id` directly (already a string)
   - Line 824: Removed unnecessary `str()` conversion

## Migration Scripts Available

1. **migrate_user_likes_user_id.py** - Full migration script
2. **fix_user_likes_schema.py** - Direct schema fix
3. **fix_user_likes_immediate.py** - Immediate fix script

## How to Apply the Fix

### Option 1: Manual SQL (Recommended for Production)
```sql
-- Connect to Oracle as a DBA or schema owner
ALTER TABLE user_likes MODIFY (user_id VARCHAR2(50));
```

### Option 2: Using Python Script
```bash
cd apex-backend-new/apex-backend/apex_backend/addons/marketplace
python fix_user_likes_immediate.py
```

### Option 3: Using SQL*Plus
```bash
sqlplus username/password@database
SQL> ALTER TABLE user_likes MODIFY (user_id VARCHAR2(50));
```

## Verification Queries

After the fix, verify with:

```sql
-- Check column type
SELECT column_name, data_type
FROM all_tab_columns
WHERE table_name = 'USER_LIKES';

-- Check if you can insert a test record
INSERT INTO user_likes (id, user_id, agent_id, reaction_type, liked_at)
VALUES (12345, 'testuser', 99999, 'like', SYSTIMESTAMP);
```

## Troubleshooting

### If you get ORA-01400 for ID:
- The table doesn't have an IDENTITY column
- Solution: Manually set `id` in code (already done in routes.py)

### If you get ORA-01722 for user_id:
- The `user_id` column is still NUMBER type
- Solution: Alter column to VARCHAR2(50) as shown above

### If you get ORA-00001 (duplicate value):
- The `id` value already exists
- Solution: Use a unique ID generation method (timestamp-based is already implemented)

## Final Notes

1. The code now properly handles Oracle's lack of IDENTITY columns
2. The database schema needs to be updated to match the model
3. Both issues must be fixed for the reaction endpoint to work
4. Test thoroughly after applying the schema changes