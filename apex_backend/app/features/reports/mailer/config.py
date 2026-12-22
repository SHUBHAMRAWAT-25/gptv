"""
Single configuration file for all mailer settings.
This file reads ALL configuration from environment variables (llm.env file).
"""

import os
from dotenv import load_dotenv
from pathlib import Path

# Load environment variables from llm.env file if it exists
# This follows the same pattern as db_config.py
# Look in parent directory first, then current directory
env_path = Path(__file__).parent.parent / "llm.env"
if not env_path.exists():
    env_path = Path(__file__).parent / "llm.env"
if env_path.exists():
    load_dotenv(dotenv_path=env_path)

# =============================================================================
# EMAIL CONFIGURATION - ALL FROM ENVIRONMENT VARIABLES
# =============================================================================

EMAIL_CONFIG = {
    "api_url": os.environ.get("EMAIL_API_URL", "https://api.apex.nse.co.in/mailer/v1/send"),
    "auth_token": os.environ.get("EMAIL_AUTH_TOKEN", "Bearer your-auth-token-here"),
    "from_email": os.environ.get("EMAIL_FROM", "apex@nse.co.in"),
    "to_emails": os.environ.get("EMAIL_TO", "apex-team@nse.co.in"),
    "cc_emails": os.environ.get("EMAIL_CC", ""),
    "bcc_emails": os.environ.get("EMAIL_BCC", ""),
    "app_name": os.environ.get("EMAIL_APP_NAME", "APEX Token Usage Report"),
    "error_notification_email": os.environ.get("ERROR_NOTIFICATION_EMAIL", ""),
}

# =============================================================================
# APPLICATION CONFIGURATION - ALL FROM ENVIRONMENT VARIABLES
# =============================================================================


APP_CONFIG = {
   "team_name": os.environ.get("TEAM_NAME", "APEX-PROD"),
}
def _llm_env_path():
   """Return the llm.env path used by the mailer, or None if it is missing."""
   env_path = Path(__file__).parent.parent / "llm.env"
   if not env_path.exists():
       env_path = Path(__file__).parent / "llm.env"
   return env_path if env_path.exists() else None
def read_total_registered_users():
   """Read TOTAL_REGISTERED_USERS from llm.env on every call.
   The file is parsed directly so a change in llm.env is used on the next
   report without restarting the process, and there is no hardcoded count.
   """
   env_path = _llm_env_path()
   if env_path is None:
       raise RuntimeError("llm.env not found; set TOTAL_REGISTERED_USERS there")
   value = None
   with env_path.open(encoding="utf-8") as env_file:
       for line in env_file:
           stripped = line.strip()
           if not stripped or stripped.startswith("#") or "=" not in stripped:
               continue
           key, raw = stripped.split("=", 1)
           key = key.strip()
           if key.startswith("export "):
               key = key[len("export "):].strip()
           if key != "TOTAL_REGISTERED_USERS":
               continue
           value = raw.split("#", 1)[0].strip().strip('"').strip("'")
   if not value:
       raise RuntimeError("TOTAL_REGISTERED_USERS is not set in llm.env")
   return int(value)


# =============================================================================
# MODEL MAPPING - ALL FROM ENVIRONMENT VARIABLES
# =============================================================================

# Parse model mapping from environment variable
# Format: "model_name1:display_name1,model_name2:display_name2"
MODEL_MAPPING_CONFIG = os.environ.get("MODEL_MAPPING", "apex-vision:Devstral-small-24B,qwen:qwen 3.6")

MODEL_MAPPING = {}
if MODEL_MAPPING_CONFIG:
    for mapping in MODEL_MAPPING_CONFIG.split(","):
        if ":" in mapping:
            model_name, display_name = mapping.split(":", 1)
            MODEL_MAPPING[model_name.strip()] = display_name.strip()

# =============================================================================
# GETTER FUNCTIONS
# =============================================================================

def get_email_config():
    """Get email configuration from environment variables."""
    return EMAIL_CONFIG

def get_app_config():
   """Get application configuration, with registered users read fresh from llm.env."""
   config = dict(APP_CONFIG)
   config["total_registered_users"] = read_total_registered_users()
   return config

def get_model_mapping():
    """Get model mapping from environment variables."""
    return MODEL_MAPPING

# =============================================================================
# BACKWARD COMPATIBILITY WITH db_config.py
# =============================================================================

# Import db_config functions to maintain compatibility
from db_config import get_db_config, get_apex_db_config, get_dsn, get_apex_dsn

# =============================================================================
# SUMMARY
# =============================================================================

# This configuration file provides:
# 1. Email configuration (from .env)
# 2. Application configuration (from .env)
# 3. Model mapping (from .env)
# 4. Database configuration (via db_config.py which also uses .env)
#
# ALL configuration comes from environment variables - NO hardcoded values!