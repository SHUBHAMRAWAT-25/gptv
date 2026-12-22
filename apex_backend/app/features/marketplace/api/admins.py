"""Marketplace admin routes: list, add and remove admins.

Moved out of router.py unchanged; imported by router.py in the original order.
"""

import time
from fastapi import HTTPException, Query, Depends, Body
from sqlalchemy.orm import Session
from app.features.marketplace.database import Admin, get_db, _is_oracle
from app.shared.session_manager import session_manager
from app.features.marketplace.api.routes_common import router, is_superadmin


@router.get("/admin/admins")
async def get_admins(
    login_id: str = Query(...),
    session_id: str = Query(...),
    db: Session = Depends(get_db)
):
    """Get list of admins (superadmin only)."""
    if not login_id or not is_superadmin(login_id, db):
        raise HTTPException(status_code=403, detail="Superadmin access required")

    # Initialize session store
    if login_id and session_id and session_manager:
        try:
            session_manager.get_or_create(login_id, session_id)
        except Exception as e:
            print(f"[MARKETPLACE] Session initialization error: {str(e)}")

    admins = db.query(Admin).filter(Admin.is_active == True).all()

    return {
        "admins": [
            {
                "id": a.id,
                "username": a.username,
                "name": a.name,
                "is_superadmin": a.is_superadmin,
            }
            for a in admins
        ]
    }


@router.post("/admin/admins")
async def add_admin(
    body: dict = Body(...),
    db: Session = Depends(get_db)
):
    """Add a new admin (superadmin only)."""
    # Support both camelCase and snake_case
    login_id = body.get("login_id") or body.get("loginId")
    session_id = body.get("session_id") or body.get("sessionId")
    name = body.get("name")
    username = body.get("username")

    if not login_id or not is_superadmin(login_id, db):
        raise HTTPException(status_code=403, detail="Superadmin access required")

    if not name or not username:
        raise HTTPException(status_code=400, detail="Missing name or username")

    # Check if admin already exists
    existing = db.query(Admin).filter(Admin.username == username).first()
    if existing:
        raise HTTPException(status_code=400, detail="Admin already exists")

    # For Oracle, we need to generate the ID client-side since the table doesn't have IDENTITY column
    if _is_oracle:
        # Use timestamp-based ID for Oracle
        admin_id = int(time.time() * 1000)  # Millisecond timestamp as ID
        new_admin = Admin(
            id=admin_id,
            username=username,
            name=name,
            is_superadmin=False,
            is_active=True
        )
    else:
        new_admin = Admin(
            username=username,
            name=name,
            is_superadmin=False,
            is_active=True
        )

    db.add(new_admin)
    try:
        # For Oracle with sequences, flush() should automatically retrieve the generated ID
        db.flush()
        db.commit()

    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=500, detail=f"Database commit failed: {str(e)}")

    return {
        "message": "Admin added successfully",
        "admin": {
            "id": new_admin.id,
            "username": new_admin.username,
            "name": new_admin.name,
            "is_superadmin": new_admin.is_superadmin,
        }
    }


@router.delete("/admin/admins/{admin_id}")
async def delete_admin(
    admin_id: int,
    body: dict = Body(...),
    db: Session = Depends(get_db)
):
    """Delete an admin (superadmin only)."""
    # Support both camelCase and snake_case
    login_id = body.get("login_id") or body.get("loginId")
    session_id = body.get("session_id") or body.get("sessionId")

    if not login_id or not is_superadmin(login_id, db):
        raise HTTPException(status_code=403, detail="Superadmin access required")

    admin = db.query(Admin).filter(Admin.id == admin_id).first()
    if not admin:
        raise HTTPException(status_code=404, detail="Admin not found")

    if admin.is_superadmin:
        raise HTTPException(status_code=400, detail="Cannot delete superadmin")

    # Soft delete - mark as inactive
    admin.is_active = False
    db.commit()

    return {"message": "Admin deleted successfully"}
