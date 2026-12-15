"""Migration script to fix the ID column in user_likes table for Oracle database."""

import logging
from sqlalchemy import text
from .database import engine, _is_oracle, _logger

def migrate_user_likes_id():
    """Migrate user_likes table to use proper ID sequence in Oracle."""
    if not _is_oracle:
        _logger.info("Skipping user_likes ID migration - not using Oracle database")
        return

    try:
        with engine.connect() as conn:
            # Check if user_likes table exists
            result = conn.execute(text("""
                SELECT table_name
                FROM user_tables
                WHERE table_name = 'USER_LIKES'
            """))
            table_exists = result.fetchone() is not None

            if not table_exists:
                _logger.info("user_likes table does not exist - nothing to migrate")
                return

            # Check if sequence exists
            result = conn.execute(text("""
                SELECT sequence_name
                FROM user_sequences
                WHERE sequence_name = 'SEQ_USER_LIKES'
            """))
            sequence_exists = result.fetchone() is not None

            if not sequence_exists:
                _logger.info("Creating SEQ_USER_LIKES sequence")
                conn.execute(text("""
                    CREATE SEQUENCE SEQ_USER_LIKES
                    START WITH 1
                    INCREMENT BY 1
                    NOCACHE
                    NOCYCLE
                """))
                conn.commit()

            # Check if ID column has a default value
            result = conn.execute(text("""
                SELECT data_default
                FROM user_tab_columns
                WHERE table_name = 'USER_LIKES'
                AND column_name = 'ID'
            """))
            column_info = result.fetchone()

            if column_info and column_info[0] and 'SEQ_USER_LIKES' in column_info[0]:
                _logger.info("user_likes table already has proper ID sequence configuration")
                return

            # Check if there's existing data
            result = conn.execute(text("SELECT COUNT(*) FROM user_likes"))
            row_count = result.scalar()

            if row_count > 0:
                _logger.info(f"Migrating existing {row_count} rows in user_likes table")

                # Create backup table
                conn.execute(text("""
                    CREATE TABLE user_likes_backup AS
                    SELECT * FROM user_likes
                """))
                conn.commit()

                # Drop the original table
                conn.execute(text("DROP TABLE user_likes"))
                conn.commit()

                # Recreate the table with proper sequence
                conn.execute(text("""
                    CREATE TABLE user_likes (
                        id NUMBER NOT NULL,
                        user_id VARCHAR2(50 BYTE) NOT NULL,
                        agent_id NUMBER NOT NULL,
                        reaction_type VARCHAR2(10) NOT NULL,
                        liked_at TIMESTAMP NOT NULL,
                        CONSTRAINT pk_user_likes PRIMARY KEY (id),
                        CONSTRAINT ul_unique UNIQUE (user_id, agent_id),
                        CONSTRAINT fk_user_likes_agent FOREIGN KEY (agent_id) REFERENCES agents(id)
                    )
                """))
                conn.commit()

                # Add sequence trigger
                conn.execute(text("""
                    CREATE OR REPLACE TRIGGER trg_user_likes_id
                    BEFORE INSERT ON user_likes
                    FOR EACH ROW
                    BEGIN
                        IF :NEW.id IS NULL THEN
                            SELECT SEQ_USER_LIKES.NEXTVAL INTO :NEW.id FROM dual;
                        END IF;
                    END;
                """))
                conn.commit()

                # Copy data back
                conn.execute(text("""
                    INSERT INTO user_likes (id, user_id, agent_id, reaction_type, liked_at)
                    SELECT id, user_id, agent_id, reaction_type, liked_at
                    FROM user_likes_backup
                """))
                conn.commit()

                # Drop backup table
                conn.execute(text("DROP TABLE user_likes_backup"))
                conn.commit()

                _logger.info("Successfully migrated user_likes table")
            else:
                _logger.info("user_likes table is empty - no migration needed")

    except Exception as e:
        _logger.error(f"Failed to migrate user_likes table: {e}")
        raise

if __name__ == "__main__":
    migrate_user_likes_id()