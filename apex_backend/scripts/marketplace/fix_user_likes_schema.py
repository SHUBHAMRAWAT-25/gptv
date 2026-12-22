#!/usr/bin/env python3
"""
Direct SQL script to fix the user_likes table schema issue.

This script will:
1. Check the actual column type of user_id in user_likes table
2. If it's NUMBER, alter it to VARCHAR2(50)
3. Verify the change was successful
"""

import os
import sys
from pathlib import Path

# Add the parent directory to the path
sys.path.insert(0, str(Path(__file__).parent.parent.parent))  # apex_backend/

from sqlalchemy import create_engine, text
from sqlalchemy.exc import DatabaseError

def get_database_url():
    """Get the database URL from environment variables."""
    return (
        os.environ.get("MARKETPLACE_DATABASE_URL")
        or os.environ.get("DATABASE_URL")
        or "sqlite:///marketplace.db"
    )

def check_user_id_column_type(engine):
    """Check the actual data type of user_id column in user_likes table."""
    print("Checking user_id column type in user_likes table...")

    try:
        with engine.connect() as conn:
            # For Oracle, query the data dictionary
            if "oracle" in get_database_url().lower():
                result = conn.execute(text("""
                    SELECT column_name, data_type, data_length, data_precision, data_scale
                    FROM all_tab_columns
                    WHERE table_name = 'USER_LIKES'
                    AND column_name = 'USER_ID'
                """))
                row = result.fetchone()

                if row:
                    column_name, data_type, data_length, data_precision, data_scale = row
                    print(f"  Column: {column_name}")
                    print(f"  Data Type: {data_type}")
                    print(f"  Data Length: {data_length}")
                    print(f"  Data Precision: {data_precision}")
                    print(f"  Data Scale: {data_scale}")

                    if "NUMBER" in data_type.upper():
                        print("  ❌ user_id is NUMBER - needs to be VARCHAR2")
                        return "NUMBER"
                    elif "VARCHAR2" in data_type.upper():
                        print("  ✓ user_id is VARCHAR2 - correct type")
                        return "VARCHAR2"
                    else:
                        print(f"  ⚠ user_id is {data_type} - unexpected type")
                        return data_type
                else:
                    print("  ✗ user_id column not found")
                    return None
            else:
                # For SQLite and other databases
                result = conn.execute(text("""
                    PRAGMA table_info(user_likes)
                """))
                for row in result:
                    if row[1] == 'user_id':
                        print(f"  Column: {row[1]}")
                        print(f"  Data Type: {row[2]}")
                        return row[2]
                print("  ✗ user_id column not found")
                return None

    except Exception as e:
        print(f"  Error checking column type: {e}")
        return None

def alter_user_id_to_varchar2(engine):
    """Alter the user_id column from NUMBER to VARCHAR2(50)."""
    print("\nAltering user_id column to VARCHAR2(50)...")

    try:
        with engine.connect() as conn:
            # For Oracle, we need to use ALTER TABLE MODIFY
            if "oracle" in get_database_url().lower():
                # First, check if there's data
                result = conn.execute(text("SELECT COUNT(*) FROM user_likes"))
                count = result.scalar()
                print(f"  Found {count} records in user_likes table")

                if count > 0:
                    print("  Creating backup table with VARCHAR2 user_id...")
                    # Create backup with user_id as VARCHAR2
                    conn.execute(text("""
                        CREATE TABLE user_likes_backup AS
                        SELECT id, TO_CHAR(user_id) as user_id, agent_id, reaction_type, liked_at
                        FROM user_likes
                    """))
                    conn.commit()
                    print("  ✓ Backup table created")

                    print("  Dropping original table...")
                    conn.execute(text("DROP TABLE user_likes"))
                    conn.commit()
                    print("  ✓ Original table dropped")

                    print("  Renaming backup to original...")
                    conn.execute(text("ALTER TABLE user_likes_backup RENAME TO user_likes"))
                    conn.commit()
                    print("  ✓ Table renamed")

                    print("  ✓ Migration completed successfully!")
                else:
                    print("  No data in table, altering column type directly...")
                    conn.execute(text("""
                        ALTER TABLE user_likes
                        MODIFY (user_id VARCHAR2(50))
                    """))
                    conn.commit()
                    print("  ✓ Column type altered")

            else:
                # For SQLite and other databases
                print("  Altering column type for non-Oracle database...")
                conn.execute(text("""
                    ALTER TABLE user_likes
                    RENAME TO user_likes_old
                """))
                conn.execute(text("""
                    CREATE TABLE user_likes (
                        id VARCHAR2(50) PRIMARY KEY,
                        user_id VARCHAR2(50) NOT NULL,
                        agent_id INTEGER NOT NULL,
                        reaction_type VARCHAR2(10) NOT NULL,
                        liked_at TIMESTAMP NOT NULL,
                        CONSTRAINT ul_unique UNIQUE (user_id, agent_id)
                    )
                """))
                conn.execute(text("""
                    INSERT INTO user_likes
                    SELECT id, CAST(user_id AS TEXT), agent_id, reaction_type, liked_at
                    FROM user_likes_old
                """))
                conn.execute(text("DROP TABLE user_likes_old"))
                conn.commit()
                print("  ✓ Column type altered")

    except DatabaseError as e:
        print(f"  ✗ Database error: {e}")
        print("  Attempting to restore from backup if it exists...")

        try:
            with engine.connect() as conn:
                # Try to restore from backup
                conn.execute(text("DROP TABLE user_likes"))
                conn.execute(text("ALTER TABLE user_likes_backup RENAME TO user_likes"))
                conn.commit()
                print("  ✓ Restored from backup")
        except Exception as restore_e:
            print(f"  ✗ Failed to restore: {restore_e}")
        raise
    except Exception as e:
        print(f"  ✗ Error altering column: {e}")
        raise

def verify_fix(engine):
    """Verify that the fix was successful."""
    print("\nVerifying the fix...")

    try:
        with engine.connect() as conn:
            # Try to insert a test record with a string user_id
            test_user_id = "testuser_verify"
            test_agent_id = 99999  # Non-existent agent

            try:
                conn.execute(text("""
                    INSERT INTO user_likes (id, user_id, agent_id, reaction_type, liked_at)
                    VALUES (:id, :user_id, :agent_id, :reaction_type, SYSTIMESTAMP)
                """), {
                    'id': 'verify-test-uuid',
                    'user_id': test_user_id,
                    'agent_id': test_agent_id,
                    'reaction_type': 'like'
                })
                conn.commit()
                print("  ✓ Successfully inserted test record with string user_id")

                # Clean up
                conn.execute(text("""
                    DELETE FROM user_likes
                    WHERE id = 'verify-test-uuid'
                """))
                conn.commit()
                print("  ✓ Cleaned up test record")

            except Exception as e:
                print(f"  ✗ Failed to insert test record: {e}")
                return False

        print("  ✓ Fix verified successfully!")
        return True

    except Exception as e:
        print(f"  ✗ Verification failed: {e}")
        return False

def main():
    """Main entry point."""
    print("=" * 70)
    print("APEX Marketplace - Fix user_likes Schema")
    print("=" * 70)

    db_url = get_database_url()
    print(f"\nDatabase URL: {db_url}")

    # Create engine
    print("\nCreating database engine...")
    engine = create_engine(
        db_url,
        pool_size=5,
        max_overflow=10,
        pool_timeout=30,
        pool_recycle=1800,
        echo=False
    )
    print("  ✓ Engine created")

    # Check current column type
    current_type = check_user_id_column_type(engine)

    if current_type == "NUMBER":
        print("\n⚠ user_id column is NUMBER - needs to be fixed")
        alter_user_id_to_varchar2(engine)
        verify_fix(engine)
    elif current_type == "VARCHAR2":
        print("\n✓ user_id column is already VARCHAR2")
        if verify_fix(engine):
            print("\n✓ Schema is correct and working!")
        else:
            print("\n⚠ Schema type is correct but there's still an issue")
    else:
        print(f"\n⚠ Unexpected column type: {current_type}")

    print("\n" + "=" * 70)
    print("Script completed.")
    print("=" * 70)

if __name__ == "__main__":
    main()
