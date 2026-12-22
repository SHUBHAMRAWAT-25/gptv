#!/usr/bin/env python3
"""
Migration script to fix the user_id column type in user_likes table.

The user_likes table was created with user_id as NUMBER, but the SQLAlchemy
model defines it as VARCHAR2(50). This causes ORA-01722 errors when trying
to insert username strings.

This script migrates existing numeric user IDs to strings and alters the
column type to VARCHAR2(50).
"""

import os
import sys
from pathlib import Path

# Add the parent directory to the path so we can import database module
sys.path.insert(0, str(Path(__file__).parent.parent.parent))  # apex_backend/

from app.features.marketplace.database import engine, _is_oracle, _is_sqlite, SessionLocal, UserLike
from sqlalchemy import text

def migrate_user_likes_user_id():
    """Migrate user_id column from NUMBER to VARCHAR2(50) in user_likes table."""

    print("Starting user_likes user_id migration...")

    if _is_oracle:
        print("Oracle database detected. Migrating user_id column...")

        db = SessionLocal()
        try:
            # First, check if the table exists and has data
            result = db.execute(text("SELECT COUNT(*) FROM user_likes"))
            count = result.scalar()
            print(f"Found {count} records in user_likes table")

            if count > 0:
                print("Migrating existing numeric user IDs to strings...")

                # For Oracle, we need to:
                # 1. Create a backup table
                # 2. Copy data with user_id cast to VARCHAR2
                # 3. Drop the original table
                # 4. Rename backup to original
                # 5. Recreate with correct schema

                # Create backup table
                db.execute(text("""
                    CREATE TABLE user_likes_backup AS
                    SELECT id, TO_CHAR(user_id) as user_id, agent_id, reaction_type, liked_at
                    FROM user_likes
                """))
                db.commit()
                print("Created backup table with user_id as VARCHAR2")

                # Drop original table
                db.execute(text("DROP TABLE user_likes"))
                db.commit()
                print("Dropped original user_likes table")

                # Rename backup to original
                db.execute(text("ALTER TABLE user_likes_backup RENAME TO user_likes"))
                db.commit()
                print("Renamed backup table to user_likes")

                # Recreate the table with proper constraints
                # (SQLAlchemy will handle this when create_all is called)
                print("Migration completed successfully!")
            else:
                print("No data in user_likes table. Altering column type directly...")

                # Alter the column type directly
                db.execute(text("""
                    ALTER TABLE user_likes
                    MODIFY (user_id VARCHAR2(50))
                """))
                db.commit()
                print("Altered user_id column to VARCHAR2(50)")

        except Exception as e:
            print(f"Error during migration: {e}")
            print("Attempting to restore from backup...")
            try:
                if _is_oracle:
                    db.execute(text("DROP TABLE user_likes"))
                    db.execute(text("ALTER TABLE user_likes_backup RENAME TO user_likes"))
                    db.commit()
                    print("Restored from backup")
            except Exception as restore_e:
                print(f"Failed to restore: {restore_e}")
            raise
        finally:
            db.close()

    elif _is_sqlite:
        print("SQLite database detected. Migrating user_id column...")

        db = SessionLocal()
        try:
            # For SQLite, we can use simpler approach
            result = db.execute(text("SELECT COUNT(*) FROM user_likes"))
            count = result.scalar()
            print(f"Found {count} records in user_likes table")

            if count > 0:
                print("Migrating existing numeric user IDs to strings...")

                # Create backup
                db.execute(text("""
                    CREATE TABLE user_likes_backup AS
                    SELECT id, CAST(user_id AS TEXT) as user_id, agent_id, reaction_type, liked_at
                    FROM user_likes
                """))
                db.commit()

                # Drop original
                db.execute(text("DROP TABLE user_likes"))
                db.commit()

                # Rename backup
                db.execute(text("ALTER TABLE user_likes_backup RENAME TO user_likes"))
                db.commit()

                print("Migration completed successfully!")
            else:
                print("No data in user_likes table. No migration needed.")

        except Exception as e:
            print(f"Error during migration: {e}")
            raise
        finally:
            db.close()

    else:
        print("PostgreSQL or other database detected. Migrating user_id column...")

        db = SessionLocal()
        try:
            # For PostgreSQL, use ALTER TABLE
            result = db.execute(text("SELECT COUNT(*) FROM user_likes"))
            count = result.scalar()
            print(f"Found {count} records in user_likes table")

            if count > 0:
                print("Migrating existing numeric user IDs to strings...")

                # First alter the column type
                db.execute(text("""
                    ALTER TABLE user_likes
                    ALTER COLUMN user_id TYPE VARCHAR(50)
                    USING user_id::VARCHAR(50)
                """))
                db.commit()
                print("Altered user_id column to VARCHAR(50)")

            else:
                print("No data in user_likes table. No migration needed.")

        except Exception as e:
            print(f"Error during migration: {e}")
            raise
        finally:
            db.close()

    print("Migration script completed!")

if __name__ == "__main__":
    migrate_user_likes_user_id()