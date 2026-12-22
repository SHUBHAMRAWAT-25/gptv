"""The marketplace APIRouter and the helpers every marketplace route uses (admin checks, slugs).

Moved out of router.py unchanged; router.py re-imports every name here.
"""

import logging
import re
import uuid
from fastapi import APIRouter
from sqlalchemy.orm import Session
from app.features.marketplace.database import Admin


_logger = logging.getLogger("apex.marketplace.routes")


router = APIRouter(tags=["marketplace"])


def is_superadmin(login_id: str, db: Session) -> bool:
    """Check if user is superadmin."""
    # Hardcoded superadmins for marketplace
    hardcoded_superadmins = {"smartavya_anangare", "mpuri"}

    if login_id in hardcoded_superadmins:
        return True

    admin = db.query(Admin).filter(
        Admin.username == login_id,
        Admin.is_superadmin == True,
        Admin.is_active == True
    ).first()
    return admin is not None


def is_admin(login_id: str, db: Session) -> bool:
    """Check if user is admin or superadmin."""
    # Hardcoded admins for marketplace
    hardcoded_admins = {"ptandel", "sandipc", "sakash","testuser"}

    if login_id in hardcoded_admins:
        return True

    admin = db.query(Admin).filter(
        Admin.username == login_id,
        Admin.is_active == True
    ).first()
    return admin is not None


def generate_slug(name: str) -> str:
    """Generate URL-safe slug from name."""
    slug = re.sub(r'[^a-z0-9]+', '-', name.lower()).strip('-')
    # Add UUID suffix to ensure uniqueness
    return f"{slug}-{uuid.uuid4().hex[:8]}"
