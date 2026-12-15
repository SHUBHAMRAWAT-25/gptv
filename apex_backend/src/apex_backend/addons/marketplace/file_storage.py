"""File storage utility for marketplace YAML files.

This module provides functions to manage physical file storage for YAML files
uploaded to the marketplace, ensuring proper file organization, permissions,
and cleanup.
"""

import logging
import os
import re
import shutil
from pathlib import Path
from typing import Optional, BinaryIO
from datetime import datetime
from sqlalchemy import func

_logger = logging.getLogger("apex.marketplace.file_storage")

# Configuration constants
MAX_FILE_SIZE = 1024 * 1024  # 1MB
ALLOWED_EXTENSIONS = {".yaml", ".yml"}

def get_storage_root() -> Path:
    """Get the root directory for uploaded files.

    Returns:
        Path: Absolute path to the UploadedFiles directory
    """
    # Get storage path from environment variable, or use default
    storage_path = os.environ.get("MARKETPLACE_STORAGE_PATH", None)

    if storage_path:
        # Use absolute path from environment variable
        storage_dir = Path(storage_path)
        _logger.info(f"Using MARKETPLACE_STORAGE_PATH from environment: {storage_dir}")
    else:
        # Fallback to default path relative to module
        module_dir = Path(__file__).resolve().parent
        storage_dir = module_dir.parent.parent.parent.parent / "UploadedFiles"
        _logger.info(f"Using default storage path: {storage_dir}")

    # Create directory if it doesn't exist
    storage_dir.mkdir(exist_ok=True, parents=True)

    # Set proper permissions (readable by all, writable by owner)
    try:
        os.chmod(storage_dir, 0o755)
    except Exception as e:
        _logger.warning(f"Could not set permissions on storage directory: {e}")

    # Log the storage directory path for debugging
    _logger.info(f"Marketplace storage root: {storage_dir}")

    return storage_dir

def get_agent_file_path(agent_id: int, filename: str) -> Path:
    """Get the file path for a specific agent's YAML file.

    Args:
        agent_id: The agent ID
        filename: The original filename

    Returns:
        Path: Full path to the agent's YAML file
    """
    storage_root = get_storage_root()
    # Use agent_id as subdirectory for better organization
    agent_dir = storage_root / str(agent_id)
    agent_dir.mkdir(exist_ok=True)

    # Sanitize filename and ensure it has .yaml extension
    sanitized_name = sanitize_filename(filename)
    if not sanitized_name.lower().endswith(('.yaml', '.yml')):
        sanitized_name += '.yaml'

    return agent_dir / sanitized_name

def sanitize_filename(filename: str) -> str:
    """Sanitize filename to remove potentially dangerous characters.

    Args:
        filename: Original filename

    Returns:
        str: Sanitized filename
    """
    # Remove path components
    filename = os.path.basename(filename)
    # Replace dangerous characters with underscore
    sanitized = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', filename)
    # Remove leading/trailing dots and spaces
    sanitized = sanitized.strip('. ')
    # Ensure non-empty
    if not sanitized:
        sanitized = "agent_file"
    return sanitized

def save_yaml_file(agent_id: int, filename: str, file_content: bytes) -> Path:
    """Save YAML file to physical storage.

    Args:
        agent_id: The agent ID
        filename: The original filename
        file_content: The file content as bytes

    Returns:
        Path: Path to the saved file

    Raises:
        ValueError: If file is too large or has invalid extension
        IOError: If file cannot be written
    """
    # Validate file size
    if len(file_content) > MAX_FILE_SIZE:
        raise ValueError(f"File too large. Maximum size is {MAX_FILE_SIZE} bytes")

    # Get file path
    file_path = get_agent_file_path(agent_id, filename)

    # Write file content
    try:
        with open(file_path, 'wb') as f:
            f.write(file_content)

        # Set file permissions (readable by all, writable by owner)
        try:
            os.chmod(file_path, 0o644)
        except Exception as e:
            _logger.warning(f"Could not set permissions on file {file_path}: {e}")

        _logger.info(f"Saved YAML file: {file_path}")
        return file_path

    except Exception as e:
        _logger.error(f"Failed to save YAML file {file_path}: {e}")
        raise IOError(f"Failed to save file: {str(e)}")

def read_yaml_file(agent_id: int, filename: str) -> bytes:
    """Read YAML file from physical storage.

    Args:
        agent_id: The agent ID
        filename: The filename

    Returns:
        bytes: File content

    Raises:
        FileNotFoundError: If file doesn't exist
        IOError: If file cannot be read
    """
    file_path = get_agent_file_path(agent_id, filename)

    try:
        with open(file_path, 'rb') as f:
            content = f.read()
        _logger.info(f"Read YAML file: {file_path}")
        return content
    except FileNotFoundError:
        _logger.warning(f"YAML file not found: {file_path}")
        raise
    except Exception as e:
        _logger.error(f"Failed to read YAML file {file_path}: {e}")
        raise IOError(f"Failed to read file: {str(e)}")

def file_exists(agent_id: int, filename: str) -> bool:
    """Check if a YAML file exists in storage.

    Args:
        agent_id: The agent ID
        filename: The filename

    Returns:
        bool: True if file exists, False otherwise
    """
    file_path = get_agent_file_path(agent_id, filename)
    exists = file_path.exists()
    _logger.debug(f"file_exists(agent_id={agent_id}, filename={filename}): path={file_path}, exists={exists}")
    return exists

def cleanup_old_files(max_days: int = 30) -> int:
    """Clean up old YAML files from storage.

    Args:
        max_days: Maximum age of files to keep (in days)

    Returns:
        int: Number of files cleaned up
    """
    storage_root = get_storage_root()
    cleanup_count = 0

    try:
        cutoff_time = datetime.now().timestamp() - (max_days * 24 * 60 * 60)

        for agent_dir in storage_root.iterdir():
            if not agent_dir.is_dir():
                continue

            for file_path in agent_dir.iterdir():
                if file_path.is_file():
                    file_mtime = file_path.stat().st_mtime
                    if file_mtime < cutoff_time:
                        try:
                            file_path.unlink()
                            cleanup_count += 1
                            _logger.info(f"Cleaned up old file: {file_path}")
                        except Exception as e:
                            _logger.warning(f"Could not delete {file_path}: {e}")

        _logger.info(f"Cleaned up {cleanup_count} old files")
        return cleanup_count

    except Exception as e:
        _logger.error(f"Error during cleanup: {e}")
        return cleanup_count

def get_file_info(agent_id: int, filename: str) -> Optional[dict]:
    """Get file information for a specific agent file.

    Args:
        agent_id: The agent ID
        filename: The filename

    Returns:
        Optional[dict]: File information including size, modified time, etc.
    """
    file_path = get_agent_file_path(agent_id, filename)

    if not file_path.exists():
        return None

    try:
        stat = file_path.stat()
        return {
            "path": str(file_path),
            "size": stat.st_size,
            "modified": datetime.fromtimestamp(stat.st_mtime).isoformat(),
            "exists": True
        }
    except Exception as e:
        _logger.warning(f"Could not get file info for {file_path}: {e}")
        return None

def migrate_existing_files_to_storage(db_session):
    """Migrate existing YAML content from database to physical storage.

    This function should be called during application startup to migrate
    any existing YAML files stored in the database to physical storage.

    Args:
        db_session: Database session

    Returns:
        int: Number of files migrated
    """
    from .database import Agent

    storage_root = get_storage_root()
    migrated_count = 0

    try:
        # Get all agents with YAML content
        # Use func.length() for Oracle CLOB compatibility (CLOBs can't be compared with != "")
        agents = db_session.query(Agent).filter(
            Agent.yaml_content.isnot(None),
            func.length(Agent.yaml_content) > 0
        ).all()

        for agent in agents:
            if not agent.yaml_content:
                continue

            try:
                # Generate filename if not available
                filename = agent.yaml_filename or f"agent_{agent.id}.yaml"

                # Save to physical storage
                file_path = save_yaml_file(
                    agent_id=agent.id,
                    filename=filename,
                    file_content=agent.yaml_content.encode('utf-8')
                )

                # Update database to mark migration (optional)
                # This could be used to track which files have been migrated
                migrated_count += 1
                _logger.info(f"Migrated agent {agent.id} to {file_path}")

            except Exception as e:
                _logger.error(f"Failed to migrate agent {agent.id}: {e}")
                continue

        _logger.info(f"Migrated {migrated_count} files to physical storage")
        return migrated_count

    except Exception as e:
        _logger.error(f"Error during migration: {e}")
        return migrated_count

# Import re at the module level for sanitize_filename
import re