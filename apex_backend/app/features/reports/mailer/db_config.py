"""
Database Configuration Module

This module provides database connection configuration functions.
"""

import os
from typing import Dict

# --- ENV FILE LOADING -------------------------------------------------------
# This module reads DB credentials from environment variables. To let the
# values come from the backend llm.env (instead of the hardcoded fallbacks
# below), we load an env file at import time if one can be found.
#
# Resolution order for the env file:
#   1. REPORT_ENV_FILE env var (explicit path to the env file).
#   2. "llm.env" in the module directory, the CWD, or a parent directory.
#
# Only variables not already present in the environment are applied, so real
# environment variables always take precedence over the file.

def _find_env_file():
    """Locate the env file to load, or return None if not found.

    Resolution order:
      1. REPORT_ENV_FILE env var. May be an absolute path, or a path
         relative to this module's directory (preferred for portability
         across servers), or relative to the CWD.
      2. Auto-discovery of "llm.env" in the module directory, the CWD,
         or any parent directory (up to 4 levels).
    """
    explicit = os.environ.get('REPORT_ENV_FILE')
    if explicit:
        if os.path.isabs(explicit):
            if os.path.isfile(explicit):
                return explicit
        else:
            here = os.path.dirname(os.path.abspath(__file__))
            for base in (here, os.getcwd()):
                candidate = os.path.normpath(os.path.join(base, explicit))
                if os.path.isfile(candidate):
                    return candidate
    here = os.path.dirname(os.path.abspath(__file__))
    candidates = [here, os.getcwd()]
    parent = here
    for _ in range(4):
        parent = os.path.dirname(parent)
        if not parent:
            break
        candidates.append(parent)
    for d in candidates:
        p = os.path.join(d, 'llm.env')
        if os.path.isfile(p):
            return p
    return None

def _load_env_file():
    """Load KEY=VALUE pairs from the env file into os.environ (no override)."""
    path = _find_env_file()
    if not path:
        return
    try:
        with open(path, 'r', encoding='utf-8') as fh:
            for raw in fh:
                line = raw.strip()
                if not line or line.startswith('#') or '=' not in line:
                    continue
                key, _, value = line.partition('=')
                key = key.strip()
                value = value.strip().strip('"').strip("'")
                if key and key not in os.environ:
                    os.environ[key] = value
    except OSError:
        pass

_load_env_file()

# ============================================================
# DATABASE CONFIGURATION
# ============================================================

def get_db_config() -> Dict[str, str]:
    """
    Get database configuration from environment variables or use defaults.

    Returns:
        Dict[str, str]: Database configuration dictionary
    """
    return {
        'host': os.environ.get('REPORT_DB_HOST', '172.17.194.91'),
        'port': os.environ.get('REPORT_DB_PORT', '1541'),
        'service_name': os.environ.get('REPORT_DB_SERVICE_NAME', 'GENAIDB1'),
        'user': os.environ.get('REPORT_DB_USER', 'GENAIDB_UAT'),
        'password': os.environ.get('REPORT_DB_PASSWORD', '')
    }

def get_apex_db_config() -> Dict[str, str]:
    """
    Get Apex database configuration from environment variables or use defaults.

    Returns:
        Dict[str, str]: Apex database configuration dictionary
    """
    return {
        'host': os.environ.get('REPORT_APEX_DB_HOST', '172.17.178.136'),
        'port': os.environ.get('REPORT_APEX_DB_PORT', '1541'),
        'service_name': os.environ.get('REPORT_APEX_DB_SERVICE_NAME', 'APEXDB'),
        'user': os.environ.get('REPORT_APEX_DB_USER', 'dbuser'),
        'password': os.environ.get('REPORT_APEX_DB_PASSWORD', '')
    }

def get_dsn() -> str:
    """
    Get the Data Source Name (DSN) for the main database.

    Returns:
        str: DSN string in format host:port/service_name
    """
    config = get_db_config()
    return f"{config['host']}:{config['port']}/{config['service_name']}"

def get_apex_dsn() -> str:
    """
    Get the Data Source Name (DSN) for the Apex database.

    Returns:
        str: DSN string in format host:port/service_name
    """
    config = get_apex_db_config()
    return f"{config['host']}:{config['port']}/{config['service_name']}"

def print_config() -> None:
    """Print database configuration (for debugging purposes)."""
    print("Main Database Configuration:")
    config = get_db_config()
    print(f"  Host: {config['host']}")
    print(f"  Port: {config['port']}")
    print(f"  Service Name: {config['service_name']}")
    print(f"  User: {config['user']}")
    print(f"  Password: {'*' * len(config['password'])}")
    
    print("\nApex Database Configuration:")
    config = get_apex_db_config()
    print(f"  Host: {config['host']}")
    print(f"  Port: {config['port']}")
    print(f"  Service Name: {config['service_name']}")
    print(f"  User: {config['user']}")
    print(f"  Password: {'*' * len(config['password'])}")