"""Marketplace API routes for APEX Backend.

Handles:
- Browsing approved agents and skills
- Uploading new agents and skills (stored as pending requests)
- Managing admins (superadmin only)
- Approving/rejecting agent and skill requests
- Agent and skill reactions (likes/dislikes)
- Download tracking
"""

import logging

_logger = logging.getLogger("apex.marketplace.routes")

import json
import os
import re
import uuid
import traceback
import time  # Added for download ID generation
from datetime import datetime
from pathlib import Path
from typing import List, Optional, Dict, Any

# Import email notification utility using NSE Splitter API
from apex_backend.services.email.splitter_email import send_email
from apex_backend.services.email.email_env_loader import load_email_config, validate_email_config, get_email_config_summary

from fastapi import APIRouter, HTTPException, Query, UploadFile, File, Form, Depends, Body
from fastapi.responses import JSONResponse, Response, FileResponse
from sqlalchemy.orm import Session, joinedload
from sqlalchemy import text

from apex_backend.addons.marketplace.database import (
    Agent,
    UserDownload,
    UserView,
    UserLike,
    Admin,
    AgentUpdateRequest,
    get_db,
    _is_oracle,

)

# Import file storage utilities
from apex_backend.addons.marketplace.file_storage import (
    save_yaml_file,
    read_yaml_file,
    file_exists,
    get_agent_file_path
)

# Import SQLAlchemy text for raw SQL queries
from sqlalchemy import text

