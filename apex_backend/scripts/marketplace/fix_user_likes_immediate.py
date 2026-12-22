#!/usr/bin/env python3
"""
Immediate fix for user_likes table schema issue.

This script will alter the user_id column from NUMBER to VARCHAR2(50)
in the user_likes table to match the SQLAlchemy model.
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

def fix_user_likes_schema():
    """Fix the user_likes schema by altering user_id to VARCHAR2."""
    print("=" * 70)
    print("APEX Marketplace - Fix user_likes Schema (Immediate)")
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

    try:
        with engine.connect() as conn:
            print("\nChecking if user_likes table exists...")

            # Check if table exists
            if "oracle" in db_url.lower():
                result = conn.execute(text("""
                    SELECT table_name FROM all_tables
                    WHERE table_name = 'USER_LIKES'
                """))
                table_exists = result.fetchone() is not None
            else:
                # For SQLite
                result = conn.execute(text("""
                    SELECT name FROM sqlite_master
                    WHERE type='table' AND name='user_likes'
                """))
                table_exists = result.fetchone() is not None

            if not table_exists:
                print("  ✗ user_likes table does not exist")
                print("\n" + "=" * 70)
                print("Script completed - table doesn't exist")
                print("=" * 70)
                return

            print("  ✓ user_likes table exists")

            # Check current column type
            print("\nChecking user_id column type...")
            if "oracle" in db_url.lower():
                result = conn.execute(text("""
                    SELECT data_type
                    FROM all_tab_columns
                    WHERE table_name = 'USER_LIKES'
                    AND column_name = 'USER_ID'
                """))
                row = result.fetchone()
                if row:
                    data_type = row[0]
                    print(f"  Current type: {data_type}")

                    if "NUMBER" in data_type.upper():
                        print("  ⚠ user_id is NUMBER - needs to be VARCHAR2(50)")

                        # Check if there's data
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

                        print("\nVerifying the fix...")
                        # Try to insert a test record
                        try:
                            conn.execute(text("""
                                INSERT INTO user_likes (id, user_id, agent_id, reaction_type, liked_at)
                                VALUES ('verify-test', 'testuser', 99999, 'like', SYSTIMESTAMP)
                            """))
                            conn.commit()
                            print("  ✓ Successfully inserted test record with string user_id")

                            # Clean up
                            conn.execute(text("""
                                DELETE FROM user_likes
                                WHERE id = 'verify-test'
                            """))
                            conn.commit()
                            print("  ✓ Cleaned up test record")

                            print("\n✓ Fix verified successfully!")
                        except Exception as e:
                            print(f"  ✗ Verification failed: {e}")
                            print("\n⚠ Schema type changed but verification failed")

                    elif "VARCHAR2" in data_type.upper():
                        print("  ✓ user_id is already VARCHAR2 - no action needed")
                    else:
                        print(f"  ⚠ Unexpected type: {data_type}")
            else:
                print("  This script is designed for Oracle databases")
                print("  For SQLite, use the migrate_user_likes_user_id.py script")

    except DatabaseError as e:
        print(f"\n✗ Database error: {e}")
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
        print(f"\n✗ Error: {e}")
        raise
    finally:
        engine.dispose()

    print("\n" + "=" * 70)
    print("Script completed successfully!")
    print("=" * 70)

if __name__ == "__main__":
    fix_user_likes_schema()