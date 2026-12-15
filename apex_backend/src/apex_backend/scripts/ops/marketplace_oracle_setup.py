#!/usr/bin/env python3
"""
Marketplace Oracle Database Setup Script

This script helps configure and test the Oracle database connection for the marketplace.
It provides utilities for:
1. Generating Oracle connection strings
2. Testing database connectivity
3. Creating Oracle-compatible database schema
4. Migrating data from SQLite to Oracle (if needed)
"""

import os
import sys
from pathlib import Path

# Add the apex_backend to the path so we can import the marketplace module
sys.path.insert(0, str(Path(__file__).parent))

def generate_oracle_connection_string(user=None, password=None, host=None, port=None, service=None):
    """
    Generate Oracle database connection string for marketplace.

    Args:
        user (str): Oracle database username
        password (str): Oracle database password
        host (str): Oracle database host
        port (int): Oracle database port
        service (str): Oracle service name

    Returns:
        str: Oracle connection URL for SQLAlchemy
    """
    import urllib.parse
    
    # Use environment variables if parameters not provided
    # user = user or os.environ.get('IDAM_ORACLE_USER', 'dbuser')
    # password = password or os.environ.get('IDAM_ORACLE_PASSWORD', '')
    # host = host or os.environ.get('IDAM_ORACLE_HOST', '172.17.178.136')
    # port = port or os.environ.get('IDAM_ORACLE_PORT', '1541')
    # service = service or os.environ.get('IDAM_ORACLE_SERVICE', 'APEXDB')


    user = user or os.environ.get('IDAM_ORACLE_USER', 'apexdb1')
    password = password or os.environ.get('IDAM_ORACLE_PASSWORD', '')
    host = host or os.environ.get('IDAM_ORACLE_HOST', '172.17.180.88')
    port = port or os.environ.get('IDAM_ORACLE_PORT', '1541')
    service = service or os.environ.get('IDAM_ORACLE_SERVICE', 'APEapexdb2')

    # URL-encode the password to handle special characters like #, @, etc.
    encoded_password = urllib.parse.quote(password, safe='')

    # SQLAlchemy Oracle connection format: oracle+oracledb://user:password@host:port/?service_name=service
    connection_string = f"oracle+oracledb://{user}:{encoded_password}@{host}:{port}/?service_name={service}"

    return connection_string

def test_oracle_connection(connection_string=None):
    """
    Test Oracle database connection.

    Args:
        connection_string (str): Oracle connection string

    Returns:
        bool: True if connection successful, False otherwise
    """
    try:
        from sqlalchemy import create_engine, text

        if not connection_string:
            connection_string = generate_oracle_connection_string()

        print(f"Testing connection to: {connection_string}")

        # Create engine with minimal settings for testing
        engine = create_engine(
            connection_string,
            pool_size=1,
            max_overflow=0,
            pool_timeout=10,
            pool_recycle=3600,
            echo=False
        )

        # Test connection
        with engine.connect() as conn:
            result = conn.execute(text("SELECT 1 FROM DUAL"))
            row = result.fetchone()
            if row and row[0] == 1:
                print("✓ Oracle database connection successful!")
                print(f"✓ Server version: {conn.engine.dialect.server_version_info}")
                return True
            else:
                print("✗ Connection test failed: Unexpected result")
                return False

    except ImportError as e:
        print(f"✗ Missing required package: {e}")
        print("Please install: pip install sqlalchemy oracledb")
        return False
    except Exception as e:
        print(f"✗ Oracle database connection failed: {e}")
        return False

def create_oracle_schema():
    """
    Create Oracle database schema for marketplace.

    Returns:
        bool: True if schema creation successful, False otherwise
    """
    try:
        from apex_backend.addons.marketplace.database import Base, engine, init_db

        print("Creating Oracle database schema...")

        # Create all tables
        Base.metadata.create_all(bind=engine)
        print("✓ Oracle database schema created successfully!")

        # Initialize database with default superadmins
        init_db()
        print("✓ Database initialized with default superadmins")

        return True

    except Exception as e:
        print(f"✗ Schema creation failed: {e}")
        return False

def get_marketplace_tables_info():
    """
    Get information about marketplace database tables.

    Returns:
        list: List of table information dictionaries
    """
    try:
        from apex_backend.addons.marketplace.database import Base

        tables_info = []
        for table in Base.metadata.sorted_tables:
            table_info = {
                'name': table.name,
                'columns': [str(col) for col in table.columns],
                'primary_key': [str(col) for col in table.primary_key.columns],
                'foreign_keys': [str(fk) for fk in table.foreign_keys],
                'indexes': [str(idx) for idx in table.indexes],
                'unique_constraints': [str(uc) for uc in table.unique_constraints]
            }
            tables_info.append(table_info)

        return tables_info

    except Exception as e:
        print(f"✗ Error getting table information: {e}")
        return []

def main():
    """Main entry point for the setup script."""
    print("=" * 60)
    print("APEX Marketplace Oracle Database Setup")
    print("=" * 60)

    # Generate connection string
    connection_string = generate_oracle_connection_string()
    print(f"\nGenerated Oracle Connection String:")
    print(f"MARKETPLACE_DATABASE_URL={connection_string}")

    # Test connection
    print("\n" + "-" * 60)
    print("Testing Oracle Database Connection...")
    print("-" * 60)
    if test_oracle_connection(connection_string):
        print("\n✓ Connection test passed!")

        # Show table information
        print("\n" + "-" * 60)
        print("Marketplace Database Tables:")
        print("-" * 60)
        tables_info = get_marketplace_tables_info()
        for table_info in tables_info:
            print(f"\nTable: {table_info['name']}")
            print(f"  Columns: {', '.join(table_info['columns'])}")
            print(f"  Primary Key: {', '.join(table_info['primary_key'])}")
            if table_info['foreign_keys']:
                print(f"  Foreign Keys: {', '.join(table_info['foreign_keys'])}")
            if table_info['indexes']:
                print(f"  Indexes: {', '.join(table_info['indexes'])}")
            if table_info['unique_constraints']:
                print(f"  Unique Constraints: {', '.join(table_info['unique_constraints'])}")

        # Offer to create schema
        print("\n" + "-" * 60)
        print("Oracle Database Schema Setup")
        print("-" * 60)
        choice = input("Do you want to create the Oracle database schema now? (y/n): ").strip().lower()
        if choice == 'y':
            if create_oracle_schema():
                print("\n✓ Oracle database setup completed successfully!")
            else:
                print("\n✗ Oracle database setup failed.")
        else:
            print("Schema creation skipped.")
    else:
        print("\n✗ Connection test failed. Please check your Oracle database configuration.")
        print("\nYou can update the connection string in apex-backend/llm.env:")
        print(f"MARKETPLACE_DATABASE_URL={connection_string}")

    print("\n" + "=" * 60)
    print("Setup completed.")
    print("=" * 60)

if __name__ == "__main__":
    main()