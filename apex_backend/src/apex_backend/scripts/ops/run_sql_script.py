#!/usr/bin/env python3
"""
Oracle SQL Script Runner
Executes SQL scripts against an Oracle database using oracledb
"""

import oracledb
import os
import sys
import re
from pathlib import Path


def load_env_file(env_path):
    """Load environment variables from .env file"""
    env_vars = {}
    if os.path.exists(env_path):
        with open(env_path, 'r') as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith('#') and '=' in line:
                    key, value = line.split('=', 1)
                    env_vars[key.strip()] = value.strip()
    return env_vars


def find_statements(content):
    """Find all complete SQL statements in the content.
    
    This function uses a state machine approach to parse Oracle SQL statements.
    
    A statement is either:
    1. A regular SQL statement (like CREATE SEQUENCE, INSERT, SELECT) - these are executed individually
    2. A PL/SQL block (like CREATE TRIGGER) - these end with / on its own line
    
    The key insight is that Oracle SQL*Plus uses:
    - ; for regular SQL statements (but oracledb doesn't support this)
    - / on its own line for PL/SQL blocks
    
    Since oracledb doesn't support ; terminators, we need to:
    1. Split by / for PL/SQL blocks
    2. For regular statements, we need to handle them differently
    """
    statements = []
    
    # First, remove comment lines
    lines = content.split('\n')
    code_lines = [line for line in lines if not line.strip().startswith('--')]
    content = '\n'.join(code_lines)
    
    # Split by / which is the PL/SQL block terminator
    # But we need to be careful about / that might appear in strings
    
    # Use regex to find PL/SQL blocks (CREATE OR REPLACE TRIGGER ... /)
    # and regular statements separately
    
    # First, let's try a simpler approach:
    # 1. Split by / to get PL/SQL blocks
    # 2. For each part, check if it contains a PL/SQL block or just regular SQL
    
    parts = content.split('/')
    
    for part in parts:
        part = part.strip()
        if not part:
            continue
        
        # Check if this part contains a CREATE TRIGGER statement
        if 'CREATE OR REPLACE TRIGGER' in part.upper():
            # This is a PL/SQL block, add it as is
            statements.append(part)
        else:
            # This might contain multiple regular SQL statements
            # Split by newline and look for statements that don't end with /
            lines = part.split('\n')
            current_stmt = []
            
            for line in lines:
                stripped = line.strip()
                if stripped:
                    current_stmt.append(line)
            
            if current_stmt:
                stmt = '\n'.join(current_stmt).strip()
                if stmt:
                    statements.append(stmt)
    
    return statements


def execute_sql_script(connection, sql_script_path):
    """Execute SQL script file against the database"""
    with open(sql_script_path, 'r') as f:
        sql_content = f.read()
    
    # Find all complete statements
    statements = find_statements(sql_content)
    
    cursor = connection.cursor()
    
    for stmt in statements:
        # Clean up the statement - remove leading/trailing whitespace
        stmt = stmt.strip()
        
        # Remove any trailing / that might be there (for PL/SQL blocks)
        if stmt.endswith('/'):
            stmt = stmt[:-1].strip()
        
        # Skip empty statements
        if not stmt:
            continue
        
        try:
            print(f"Executing statement (length: {len(stmt)} chars)...")
            print(f"  First 100 chars: {stmt[:100]}")
            cursor.execute(stmt)
            print("  [OK] Success")
        except oracledb.Error as e:
            print(f"  [ERROR] Error: {e}")
            print(f"  Statement: {stmt}")
            # Continue with other statements even if one fails
    
    connection.commit()
    cursor.close()


def main():
    # Determine the base directory
    base_dir = Path(__file__).parent
    
    # Load environment variables from llm.env
    env_path = base_dir / 'llm.env'
    env_vars = load_env_file(env_path)
    
    # Get database connection parameters from environment or use defaults
    # db_user = env_vars.get('DB_USER', 'dbuser')
    # db_password = env_vars.get('DB_PASSWORD', '')
    # db_host = env_vars.get('DB_HOST', '172.17.178.136')
    # db_port = env_vars.get('DB_PORT', '1541')
    # db_service = env_vars.get('DB_SERVICE', 'APEXDB')
    db_user = env_vars.get('DB_USER', 'dapexdb1')
    db_password = env_vars.get('DB_PASSWORD', '')
    db_host = env_vars.get('DB_HOST', '172.17.180.88')
    db_port = env_vars.get('DB_PORT', '1541')
    db_service = env_vars.get('DB_SERVICE', 'apexdb2')
    
    # SQL script path
    sql_script_path = base_dir / 'USERS_TABLE_FIX.sql'
    
    print("=" * 60)
    print("Oracle SQL Script Runner")
    print("=" * 60)
    print(f"Database Host: {db_host}:{db_port}")
    print(f"Service: {db_service}")
    print(f"User: {db_user}")
    print(f"SQL Script: {sql_script_path}")
    print("=" * 60)
    
    # Check if SQL script exists
    if not sql_script_path.exists():
        print(f"Error: SQL script not found at {sql_script_path}")
        sys.exit(1)
    
    # Build connection string
    dsn = oracledb.makedsn(db_host, db_port, service_name=db_service)
    
    try:
        print("\nConnecting to database...")
        connection = oracledb.connect(user=db_user, password=db_password, dsn=dsn)
        print("[OK] Connected successfully!")
        
        print(f"\nExecuting SQL script: {sql_script_path}")
        execute_sql_script(connection, sql_script_path)
        
        print("\n" + "=" * 60)
        print("SQL script execution completed!")
        print("=" * 60)
        
        connection.close()
        
    except oracledb.Error as e:
        print(f"\n[ERROR] Database connection error: {e}")
        sys.exit(1)
    except Exception as e:
        print(f"\n[ERROR] Error: {e}")
        sys.exit(1)


if __name__ == '__main__':
    main()