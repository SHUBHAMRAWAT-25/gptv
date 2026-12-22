"""Marketplace routes: reactions, downloads, agent update requests and their approval.

Moved out of router.py unchanged; imported by router.py in the original order.
"""

import traceback
import time
from datetime import datetime
from typing import Optional
from fastapi import HTTPException, Query, UploadFile, File, Form, Depends
from fastapi.responses import Response, FileResponse
from sqlalchemy.orm import Session
from app.features.marketplace.database import (
    Agent,
    UserDownload,
    UserLike,
    Admin,
    AgentUpdateRequest,
    get_db,
    _is_oracle,
)
from app.features.marketplace.file_storage import (
    save_yaml_file,
    read_yaml_file,
    file_exists,
    get_agent_file_path,
)
from app.shared.session_manager import session_manager
from app.features.marketplace.api.routes_common import _logger, router, is_admin


@router.post("/agents/{agent_id}/reaction")
async def add_reaction(
    agent_id: int,
    reaction_type: str = Query(...),  # 'like' or 'dislike'
    login_id: str = Query(...),
    session_id: str = Query(...),
    db: Session = Depends(get_db)
):
    """Add like or dislike reaction to an agent."""
    if not login_id:
        raise HTTPException(status_code=400, detail="Missing loginId")

    # Initialize session store
    if login_id and session_id and session_manager:
        try:
            session_manager.get_or_create(login_id, session_id)
        except Exception as e:
            print(f"[MARKETPLACE] Session initialization error: {str(e)}")

    agent = db.query(Agent).filter(Agent.id == agent_id).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")

    # Use login_id as user_id
    # The user_likes table stores user_id as VARCHAR2(50) to match the actual Oracle schema
    user_id = login_id

    # Check if user already has a reaction
    existing_like = db.query(UserLike).filter(
        UserLike.user_id == user_id,  # user_id is already a string
        UserLike.agent_id == agent_id
    ).first()

    if existing_like:
        # Toggle reaction or remove
        if existing_like.reaction_type == reaction_type:
            # Remove reaction
            if reaction_type == "like":
                agent.like_count = max(0, agent.like_count - 1)
            else:
                agent.dislike_count = max(0, agent.dislike_count - 1)
            db.delete(existing_like)
        else:
            # Switch reaction
            if existing_like.reaction_type == "like":
                agent.like_count = max(0, agent.like_count - 1)
            else:
                agent.dislike_count = max(0, agent.dislike_count - 1)

            if reaction_type == "like":
                agent.like_count += 1
            else:
                agent.dislike_count += 1

            # Update the existing reaction
            existing_like.reaction_type = reaction_type
    else:
        # New reaction
        if reaction_type == "like":
            agent.like_count += 1
        else:
            agent.dislike_count += 1

        # For Oracle, we need to generate the ID client-side since the table doesn't have IDENTITY column
        # Use timestamp-based ID for Oracle
        like_id = int(time.time() * 1000)  # Millisecond timestamp as ID
        new_like = UserLike(
            id=like_id,
            user_id=user_id,  # user_id is already a string (username)
            agent_id=agent_id,
            reaction_type=reaction_type
            # liked_at will be set automatically by the __init__ method
        )
        db.add(new_like)

    # Commit all changes to database
    db.commit()

    # Refresh agent to get updated counts
    db.refresh(agent)

    # Return current reaction state
    current_reaction = db.query(UserLike).filter(
        UserLike.user_id == user_id,
        UserLike.agent_id == agent_id
    ).first()

    return {
        "message": "Reaction recorded",
        "reaction": current_reaction.reaction_type if current_reaction else None,
        "like_count": agent.like_count,
        "dislike_count": agent.dislike_count
    }


# Alias route for backward compatibility with frontend
@router.post("/agents-marketplace/{agent_id}/download")
@router.post("/agents/{agent_id}/download")
async def download_agent(
    agent_id: int,
    login_id: str = Query(...),
    session_id: str = Query(...),
    db: Session = Depends(get_db)
):
    """Record agent download and return the actual YAML file from physical storage."""
    if not login_id:
        raise HTTPException(status_code=400, detail="Missing loginId")

    # Initialize session store
    if login_id and session_id and session_manager:
        try:
            session_manager.get_or_create(login_id, session_id)
        except Exception as e:
            print(f"[MARKETPLACE] Session initialization error: {str(e)}")

    agent = db.query(Agent).filter(Agent.id == agent_id).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")

    # Use login_id directly as user_id since TBL_APEX_USER_MANAGEMENT doesn't have a username column
    # The table only has AUM_USERID, AUM_LOGIN_TIMESTAMP, and AUM_FEATURE_OPTIONS
    user_id = login_id

    # Debug: Log the agent and user information
    _logger.info(f"Download request for agent {agent_id} (name: {agent.name}) by user {user_id}")

    # Every download increments the counter (no duplicate prevention)
    _logger.info(f"User {user_id} is downloading agent {agent_id}, incrementing counter from {agent.download_count} to {agent.download_count + 1}")

    # New download - increment counter
    # For Oracle, the user_downloads table uses GENERATED BY DEFAULT AS IDENTITY
    # Use a simple integer ID instead of UUID to match Oracle schema
    download_id = int(time.time() * 1000)  # Millisecond timestamp as ID
    download = UserDownload(
        id=download_id,
        user_id=str(user_id),
        agent_id=agent_id
        # downloaded_at will be set automatically by the __init__ method
    )
    db.add(download)
    agent.download_count += 1

    # Commit the transaction to save both the download record and the updated counter
    db.commit()
    # Refresh agent to get the updated download_count
    db.refresh(agent)
    download_count = agent.download_count
    _logger.info(f"Successfully recorded download for agent {agent_id} by user {user_id}")

    # Get filename from agent record
    filename = agent.yaml_filename or f"agent_{agent_id}.yaml"

    # Check if file exists in physical storage
    if not file_exists(agent_id, filename):
        # Fallback: try to read from database if file doesn't exist in storage
        # This handles legacy agents that haven't been migrated yet
        if agent.yaml_content:
            return Response(
                content=agent.yaml_content.encode("utf-8"),
                media_type="application/x-yaml",
                headers={
                    "Content-Disposition": f'attachment; filename="{filename}"',
                },
            )
        else:
            raise HTTPException(status_code=404, detail="YAML file not found")

    # Return file from physical storage using FileResponse
    # This is more efficient and proper for file downloads
    file_path = get_agent_file_path(agent_id, filename)

    return FileResponse(
        file_path,
        filename=filename,
        media_type="application/x-yaml",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "public, max-age=3600",  # Cache for 1 hour
            "X-Download-Count": str(download_count),  # Return the updated download count
        }
    )


@router.post("/agents/{agent_id}/request-update")
async def request_agent_update(
    agent_id: int,
    login_id: str = Query(...),
    session_id: Optional[str] = Query(None),
    db: Session = Depends(get_db)
):
    """User requests an update to an existing approved agent.

    Accepts multipart form data with:
    - proposed_name
    - proposed_description
    - proposed_category
    - proposed_tags (optional, comma-separated)
    - proposed_yaml_version
    - proposed_yaml (file upload)
    """
    if not login_id:
        raise HTTPException(status_code=400, detail="Missing loginId")

    # Get agent
    agent = db.query(Agent).filter(Agent.id == agent_id).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")

    if agent.status != "approved":
        raise HTTPException(status_code=400, detail="Can only request updates to approved agents")

    # Use login_id directly as user identifier (username)
    # The database schema supports both numeric IDs and usernames
    user_id = login_id

    # Check if there's already a pending update request for this agent
    existing_pending = db.query(AgentUpdateRequest).filter(
        AgentUpdateRequest.agent_id == agent_id,
        AgentUpdateRequest.status == "pending"
    ).first()

    if existing_pending:
        raise HTTPException(
            status_code=400,
            detail="An update request for this agent is already pending review"
        )

    raise HTTPException(
        status_code=501,
        detail="This endpoint should be called with form data. Use the multipart form endpoint."
    )


@router.post("/agents/{agent_id}/request-update-multipart")
async def request_agent_update_multipart(
    agent_id: int,
    login_id: str = Query(...),
    session_id: Optional[str] = Query(None),
    proposed_name: str = Form(...),
    proposed_description: str = Form(...),
    proposed_category: str = Form(...),
    proposed_tags: Optional[str] = Form(None),
    proposed_yaml_version: str = Form(...),
    proposed_yaml: UploadFile = File(...),
    db: Session = Depends(get_db)
):
    """User requests an update to an existing approved agent with YAML file upload."""
    try:
        if not login_id:
            raise HTTPException(status_code=400, detail="Missing loginId")

        # Get agent
        agent = db.query(Agent).filter(Agent.id == agent_id).first()
        if not agent:
            raise HTTPException(status_code=404, detail="Agent not found")

        if agent.status != "approved":
            raise HTTPException(status_code=400, detail="Can only request updates to approved agents")

        # Get user identifier
        # Store the username directly (string) instead of trying to convert to numeric ID
        user_id = login_id
        _logger.info(f"Using login_id '{login_id}' as requested_by for update request")

        # Check if there's already ANY update request for this agent
        existing_request = db.query(AgentUpdateRequest).filter(
            AgentUpdateRequest.agent_id == agent_id
        ).first()

        if existing_request and existing_request.status == "pending":
            raise HTTPException(
                status_code=400,
                detail="An update request for this agent is already pending review"
            )

        # Read and validate YAML file
        try:
            yaml_bytes = await proposed_yaml.read()
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"Invalid YAML file encoding: {str(e)}")

        # Validate YAML size (max 1MB)
        if len(yaml_bytes) > 1_000_000:
            raise HTTPException(status_code=400, detail="YAML file too large (max 1MB)")

        if existing_request:
            # Overwrite the existing request record because of the unique constraint on agent_id
            # Store the username directly (string)
            existing_request.requested_by = user_id

            existing_request.proposed_name = proposed_name
            existing_request.proposed_description = proposed_description
            existing_request.proposed_category = proposed_category
            existing_request.proposed_tags = proposed_tags
            existing_request.proposed_yaml_filename = proposed_yaml.filename
            existing_request.proposed_yaml_version = proposed_yaml_version
            existing_request.status = "pending"
            existing_request.requested_at = datetime.utcnow()
            existing_request.review_notes = None  # Clear old notes
            existing_request.approved_by = None
            existing_request.rejected_by = None

            update_request = existing_request
        else:
            # Create a brand new update request
            # Store the username directly (string)
            # For Oracle, we need to generate the ID client-side since the table doesn't have IDENTITY column
            if _is_oracle:
                # Use timestamp-based ID for Oracle
                update_request_id = int(time.time() * 1000)  # Millisecond timestamp as ID
                update_request = AgentUpdateRequest(
                    id=update_request_id,
                    agent_id=agent_id,
                    requested_by=user_id,  # Store username (string) instead of numeric ID
                    proposed_name=proposed_name,
                    proposed_description=proposed_description,
                    proposed_category=proposed_category,
                    proposed_tags=proposed_tags,
                    proposed_yaml_filename=proposed_yaml.filename,
                    proposed_yaml_version=proposed_yaml_version,
                    status="pending"
                )
            else:
                update_request = AgentUpdateRequest(
                    agent_id=agent_id,
                    requested_by=user_id,  # Store username (string) instead of numeric ID
                    proposed_name=proposed_name,
                    proposed_description=proposed_description,
                    proposed_category=proposed_category,
                    proposed_tags=proposed_tags,
                    proposed_yaml_filename=proposed_yaml.filename,
                    proposed_yaml_version=proposed_yaml_version,
                    status="pending"
                )
            db.add(update_request)
            try:
                # For Oracle with sequences, flush() should automatically retrieve the generated ID
                db.flush()
                db.commit()

            except Exception as e:
                db.rollback()
                raise HTTPException(status_code=500, detail=f"Database commit failed: {str(e)}")

        # Save the proposed YAML file to physical storage
        try:
            save_yaml_file(
                agent_id=update_request.id,  # Use update request ID for storage
                filename=proposed_yaml.filename,
                file_content=yaml_bytes
            )
        except Exception as e:
            # Clean up database record if file save fails
            db.delete(update_request)
            db.commit()
            raise HTTPException(status_code=500, detail=f"Failed to save proposed YAML file: {str(e)}")

        return {
            "id": update_request.id,
            "agent_id": agent_id,
            "status": "pending",
            "message": "Update request submitted successfully",
            "requested_at": update_request.requested_at.isoformat()
        }
    except HTTPException:
        raise
    except Exception as e:
        print("[MARKETPLACE][request-update-multipart] ERROR:", str(e))
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Internal server error: {str(e)}")


@router.get("/admin/update-requests")
async def get_admin_update_requests(
    login_id: str = Query(...),
    session_id: Optional[str] = Query(None),
    status: Optional[str] = Query(None),  # 'pending', 'approved', 'rejected'
    db: Session = Depends(get_db)
):
    """Get agent update requests for admin review."""
    if not login_id or not is_admin(login_id, db):
        raise HTTPException(status_code=403, detail="Admin access required")

    query = db.query(AgentUpdateRequest)

    if status:
        query = query.filter(AgentUpdateRequest.status == status)
    else:
        # Default to pending
        query = query.filter(AgentUpdateRequest.status == "pending")

    requests = query.order_by(AgentUpdateRequest.requested_at.desc()).all()

    return {
        "requests": [
            {
                "id": r.id,
                "agent_id": r.agent_id,
                "agent_name": r.agent.name if r.agent else "Unknown",
                "requested_by": r.requested_by,  # ID from TBL_APEX_USER_MANAGEMENT
                "requested_by_username": r.requested_by,  # Placeholder - should query TBL_APEX_USER_MANAGEMENT
                "status": r.status,
                "proposed_name": r.proposed_name,
                "proposed_description": r.proposed_description,
                "proposed_category": r.proposed_category,
                "proposed_tags": r.proposed_tags.split(",") if r.proposed_tags else [],
                "proposed_yaml_version": r.proposed_yaml_version,
                "proposed_yaml_filename": r.proposed_yaml_filename,
                "proposed_yaml_content": "FILE_STORED_IN_PHYSICAL_STORAGE",
                "proposed_yaml_file_exists": file_exists(r.id, r.proposed_yaml_filename),
                "requested_at": r.requested_at.isoformat(),
                "review_notes": r.review_notes
            }
            for r in requests
        ]
    }


# Alias routes for backward compatibility with frontend URL pattern (without /marketplace prefix)
@router.post("/agents-marketplace/admin/update-requests/{request_id}/approve")
async def approve_update_request_alias(
    request_id: int,
    login_id: str = Query(...),
    session_id: Optional[str] = Query(None),
    review_notes: Optional[str] = Query(None),
    db: Session = Depends(get_db)
):
    """Alias endpoint for /admin/update-requests/{request_id}/approve to support legacy frontend calls."""
    return await approve_update_request(request_id=request_id, login_id=login_id, session_id=session_id, review_notes=review_notes, db=db)


@router.post("/agents-marketplace/admin/update-requests/{request_id}/reject")
async def reject_update_request_alias(
    request_id: int,
    login_id: str = Query(...),
    session_id: Optional[str] = Query(None),
    review_notes: Optional[str] = Query(None),
    db: Session = Depends(get_db)
):
    """Alias endpoint for /admin/update-requests/{request_id}/reject to support legacy frontend calls."""
    return await reject_update_request(request_id=request_id, login_id=login_id, session_id=session_id, review_notes=review_notes, db=db)


@router.post("/admin/update-requests/{request_id}/approve")
async def approve_update_request(
    request_id: int,
    login_id: str = Query(...),
    session_id: Optional[str] = Query(None),
    review_notes: Optional[str] = Query(None),
    db: Session = Depends(get_db)
):
    """Admin approves an agent update request and applies the changes."""
    if not login_id or not is_admin(login_id, db):
        raise HTTPException(status_code=403, detail="Admin access required")

    # Get update request
    update_req = db.query(AgentUpdateRequest).filter(
        AgentUpdateRequest.id == request_id
    ).first()

    if not update_req:
        raise HTTPException(status_code=404, detail="Update request not found")

    if update_req.status != "pending":
        raise HTTPException(status_code=400, detail="Update request is not pending")

    # Validate review_notes is provided
    if not review_notes or not review_notes.strip():
        raise HTTPException(status_code=400, detail="Remark is required for approval")

    # Get admin user
    admin = db.query(Admin).filter(Admin.username == login_id).first()
    if not admin:
        raise HTTPException(status_code=403, detail="Admin user not found")

    # Get the agent
    agent = db.query(Agent).filter(Agent.id == update_req.agent_id).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")

    # Apply the update to the agent
    agent.name = update_req.proposed_name
    agent.description = update_req.proposed_description
    agent.category = update_req.proposed_category
    agent.tags = update_req.proposed_tags
    agent.yaml_filename = update_req.proposed_yaml_filename
    agent.yaml_version = update_req.proposed_yaml_version
    agent.updated_at = datetime.utcnow()

    # Update the request status - approved_by now stores admin username (string)
    update_req.status = "approved"
    update_req.approved_by = login_id  # Store admin username instead of user ID
    update_req.approved_at = datetime.utcnow()
    update_req.review_notes = review_notes

    db.commit()

    # Copy the approved YAML file from update request storage to agent storage
    try:
        # Read the proposed YAML file
        proposed_file_path = get_agent_file_path(update_req.id, update_req.proposed_yaml_filename)
        if proposed_file_path.exists():
            proposed_content = read_yaml_file(update_req.id, update_req.proposed_yaml_filename)

            # Save to agent's storage location
            save_yaml_file(
                agent_id=agent.id,
                filename=update_req.proposed_yaml_filename,
                file_content=proposed_content
            )
    except Exception as e:
        _logger.error(f"Failed to copy YAML file for approved update request {request_id}: {e}")

    return {
        "id": request_id,
        "status": "approved",
        "message": "Update request approved and agent updated",
        "approved_at": update_req.approved_at.isoformat()
    }


@router.post("/admin/update-requests/{request_id}/reject")
async def reject_update_request(
    request_id: int,
    login_id: str = Query(...),
    session_id: Optional[str] = Query(None),
    review_notes: Optional[str] = Query(None),
    db: Session = Depends(get_db)
):
    """Admin rejects an agent update request."""
    if not login_id or not is_admin(login_id, db):
        raise HTTPException(status_code=403, detail="Admin access required")

    # Get update request
    update_req = db.query(AgentUpdateRequest).filter(
        AgentUpdateRequest.id == request_id
    ).first()

    if not update_req:
        raise HTTPException(status_code=404, detail="Update request not found")

    if update_req.status != "pending":
        raise HTTPException(status_code=400, detail="Update request is not pending")

    # Validate review_notes is provided
    if not review_notes or not review_notes.strip():
        raise HTTPException(status_code=400, detail="Remark is required for rejection")

    # Get admin user
    admin = db.query(Admin).filter(Admin.username == login_id).first()
    if not admin:
        raise HTTPException(status_code=403, detail="Admin user not found")

    # Update the request status - rejected_by now stores admin username (string)
    update_req.status = "rejected"
    update_req.rejected_by = login_id  # Store admin username instead of user ID
    update_req.rejected_at = datetime.utcnow()
    update_req.review_notes = review_notes

    db.commit()

    return {
        "id": request_id,
        "status": "rejected",
        "message": "Update request rejected",
        "rejected_at": update_req.rejected_at.isoformat()
    }


@router.get("/admin/requests/{request_id}/yaml")
async def download_pending_request_yaml(
    request_id: int,
    login_id: str = Query(...),
    session_id: Optional[str] = Query(None),
    db: Session = Depends(get_db)
):
    """Download YAML file for a pending agent request (admin only)."""
    if not login_id or not is_admin(login_id, db):
        raise HTTPException(status_code=403, detail="Admin access required")

    # Get the pending agent
    agent = db.query(Agent).filter(Agent.id == request_id).first()
    if not agent:
        raise HTTPException(status_code=404, detail="Agent not found")

    if agent.status != "pending":
        raise HTTPException(status_code=400, detail="Agent is not in pending status")

    # Get filename from agent record
    filename = agent.yaml_filename or f"agent_{request_id}.yaml"

    # Check if file exists in physical storage
    if not file_exists(request_id, filename):
        raise HTTPException(status_code=404, detail="YAML file not found in storage")

    # Read the YAML file content
    try:
        yaml_content = read_yaml_file(request_id, filename)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="YAML file not found")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to read YAML file: {str(e)}")

    # Return the YAML content as a file download
    return Response(
        content=yaml_content,
        media_type="application/x-yaml",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
        },
    )
