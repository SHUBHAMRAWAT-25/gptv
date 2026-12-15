"""Script to create the SEQ_USER_LIKES sequence in Oracle database if it doesn't exist."""

import logging
from sqlalchemy import text
from .database import engine, _is_oracle, _logger

def create_user_likes_sequence():
    """Create SEQ_USER_LIKES sequence in Oracle database if it doesn't exist."""
    if not _is_oracle:
        _logger.info("Skipping sequence creation - not using Oracle database")
        return

    try:
        with engine.connect() as conn:
            # Check if sequence exists
            result = conn.execute(text("""
                SELECT sequence_name
                FROM user_sequences
                WHERE sequence_name = 'SEQ_USER_LIKES'
            """))
            sequence_exists = result.fetchone() is not None

            if not sequence_exists:
                _logger.info("Creating SEQ_USER_LIKES sequence in Oracle database")
                conn.execute(text("""
                    CREATE SEQUENCE SEQ_USER_LIKES
                    START WITH 1
                    INCREMENT BY 1
                    NOCACHE
                    NOCYCLE
                """))
                conn.commit()
                _logger.info("Successfully created SEQ_USER_LIKES sequence")
            else:
                _logger.info("SEQ_USER_LIKES sequence already exists")

    except Exception as e:
        _logger.error(f"Failed to create SEQ_USER_LIKES sequence: {e}")
        raise

if __name__ == "__main__":
    create_user_likes_sequence()