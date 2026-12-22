#!/usr/bin/env python3
"""
Standalone script to create missing Oracle sequences for marketplace.
Run this script to create all required sequences before starting the backend.
"""

import os
import sys
from pathlib import Path

# Set the Oracle database URL
if not os.environ.get('MARKETPLACE_DATABASE_URL'):
    sys.exit('Set MARKETPLACE_DATABASE_URL before running this script.')

print("Creating Oracle sequences for marketplace...")
print("=" * 60)

try:
    from sqlalchemy import create_engine, text
    import logging

    logging.basicConfig(level=logging.INFO)

    # Create engine
    engine = create_engine(
        os.environ['MARKETPLACE_DATABASE_URL'],
        pool_size=5,
        max_overflow=10,
        pool_timeout=30,
        pool_recycle=1800,
    )

    print("[OK] Connected to Oracle database")
    print("[OK] Database URL: from MARKETPLACE_DATABASE_URL")

    # List of sequences to create
    sequences = [
        ("agents_id_seq", "agents"),
        ("user_downloads_id_seq", "user_downloads"),
        ("user_likes_id_seq", "user_likes"),
        ("admins_id_seq", "admins"),
        ("agent_update_requests_id_seq", "agent_update_requests"),
    ]

    created_count = 0
    exists_count = 0

    with engine.connect() as conn:
        for seq_name, table_name in sequences:
            try:
                # Check if sequence exists
                result = conn.execute(text(f"""
                    SELECT sequence_name
                    FROM user_sequences
                    WHERE sequence_name = '{seq_name}'
                """))
                sequence_exists = result.fetchone() is not None

                if not sequence_exists:
                    # Create the sequence
                    conn.execute(text(f"""
                        CREATE SEQUENCE {seq_name}
                        START WITH 1
                        INCREMENT BY 1
                        NOCACHE
                        NOCYCLE
                    """))
                    conn.commit()
                    print(f"[OK] Created {seq_name} sequence for {table_name} table")
                    created_count += 1
                else:
                    print(f"[OK] {seq_name} sequence already exists (for {table_name})")
                    exists_count += 1

            except Exception as e:
                if "ORA-01536" in str(e):  # Sequence already exists
                    print(f"[OK] {seq_name} sequence already exists (for {table_name})")
                    exists_count += 1
                else:
                    print(f"✗ Failed to create {seq_name}: {e}")
                    raise

    print("\n" + "=" * 60)
    print(f"Summary: {created_count} sequences created, {exists_count} already existed")
    print("[OK] All required sequences are ready")
    print("=" * 60)
    print("\nYou can now start the backend server and upload agents.")

except ImportError as e:
    print(f"[ERROR] Import error: {e}")
    print("Please install required packages:")
    print("  pip install sqlalchemy oracledb")
    sys.exit(1)
except Exception as e:
    print(f"[ERROR] Error: {e}")
    import traceback
    traceback.print_exc()
    sys.exit(1)