import logging
import os
import tempfile
import threading
from datetime import datetime
from pathlib import Path

import oracledb

from sqlalchemy import (
    create_engine,
    Column,
    Integer,
    String,
    Text,
    DateTime,
    Date,  # Added for Oracle DATE type
    ForeignKey,
    Boolean,
    UniqueConstraint,
    Index,
    text,
    Sequence,
)
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import relationship, sessionmaker, Session
from typing import Optional
from sqlalchemy.pool import StaticPool

# Import file storage utilities
try:
    from .file_storage import migrate_existing_files_to_storage
except ImportError:
    migrate_existing_files_to_storage = None

_logger = logging.getLogger("apex.marketplace.db")
_pkg_dir = Path(__file__).resolve().parent

def _init_oracledb_thick_mode() -> None:
    """Initialize oracledb in thick mode to support national character sets.
    
    This is required when the Oracle database uses national character sets
    (like AL16UTF16) that are not supported in thin mode.
    
    Note: If Oracle Instant Client is not installed, this will fail gracefully
    and the application will continue to run in thin mode (which is the default
    mode for oracledb and supports most use cases).
    """
    import io
    import contextlib
    
    try:
        # Check if already initialized (thick mode can only be initialized once)
        if hasattr(oracledb, 'thick_mode_initialized'):
            return
        
        # Suppress stderr during initialization to prevent Oracle client error
        # messages from triggering UnicodeDecodeError in the redirector
        stderr_capture = io.StringIO()
        with contextlib.redirect_stderr(stderr_capture):
            # Initialize in thick mode with default Oracle Instant Client location
            # The library will look for instantclient in standard locations
            oracledb.init_oracle_client()
        
        oracledb.thick_mode_initialized = True
        _logger.info("oracledb initialized in thick mode for national character set support")
    except Exception as e:
        # If initialization fails, log warning but continue
        # This allows the app to run in thin mode if thick mode fails
        _logger.warning(f"Failed to initialize oracledb thick mode: {e}")
        oracledb.thick_mode_initialized = False


def _default_sqlite_url() -> str:
    """Stable path under this package (not cwd-sensitive)."""
    db_path = _pkg_dir / "marketplace.db"
    return f"sqlite:///{db_path.as_posix()}"

# Database configuration - use SQLite for local development, Oracle for production
DATABASE_URL = (
    os.environ.get("MARKETPLACE_DATABASE_URL")
    or os.environ.get("DATABASE_URL")
    or "sqlite:///marketplace.db"  # Use SQLite for local development
)

_is_sqlite = "sqlite" in DATABASE_URL.lower()
_is_oracle = "oracle" in DATABASE_URL.lower()

if _is_sqlite:
    _logger.warning(
        "Marketplace DB is using SQLite (%s). SQLite is not suitable for concurrent "
        "production load. Set MARKETPLACE_DATABASE_URL to a PostgreSQL or Oracle URL "
        "before deploying to production.",
        DATABASE_URL,
    )

# Initialize oracledb thick mode at module load time if using Oracle
# This must happen before engine creation to support national character sets
if _is_oracle:
    _init_oracledb_thick_mode()

def _engine_kwargs_for_url(url: str) -> dict:
    """Connection pool / driver options for a SQLAlchemy URL."""
    lower = url.lower()
    kwargs: dict = {"echo": False}
    if "sqlite" in lower:
        kwargs["connect_args"] = {"check_same_thread": False, "timeout": 30}
    elif "oracle" in lower:
        kwargs.update(
            {
                "pool_size": 5,
                "max_overflow": 10,
                "pool_timeout": 30,
                "pool_recycle": 1800,
            }
        )
    else:
        kwargs.update(
            {
                "pool_size": 5,
                "max_overflow": 10,
                "pool_timeout": 30,
                "pool_recycle": 1800,
                "connect_args": {"connect_timeout": 10},
            }
        )
    return kwargs

def _create_engine(url: str):
    return create_engine(url, **_engine_kwargs_for_url(url))

def _fallback_sqlite_file_urls() -> list[str]:
    """Ordered file-backed SQLite URLs when the primary server DB is down."""
    paths = [
        _pkg_dir / "marketplace_fallback.db",
        Path(tempfile.gettempdir()) / "apex_marketplace_fallback.db",
    ]
    return [f"sqlite:///{p.as_posix()}" for p in paths]

def _memory_sqlite_engine():
    """Last-resort in-process DB so API handlers still run (not durable across restarts)."""
    return create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        echo=False,
    )

def _probe_connect(eng) -> bool:
    try:
        with eng.connect() as conn:
            # Oracle requires FROM DUAL for SELECT statements
            conn.execute(text("SELECT 1 FROM DUAL"))
        return True
    except Exception as exc:
        _logger.warning("Marketplace DB connection probe failed: %s", exc)
        return False

_engine_lock = threading.Lock()
_engine_ready = False

def _rebind_engine(new_engine) -> None:
    global engine, SessionLocal
    try:
        engine.dispose()
    except Exception:
        pass
    engine = new_engine
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

def ensure_marketplace_engine_and_schema() -> None:
    """Ensure the SQLAlchemy engine can connect to the database.

    For Oracle: verify connection before proceeding.
    If connection fails, raise an error immediately - no fallback to SQLite.
    """
    global _engine_ready
    with _engine_lock:
        if _engine_ready:
            return

        # For Oracle, verify connection
        if _is_oracle:
            if not _probe_connect(engine):
                _logger.error(
                    "Marketplace Oracle database unreachable. No fallback available."
                )
                raise RuntimeError("Oracle database connection failed")
            _engine_ready = True
            return

        # For SQLite, no connection check needed
        if _is_sqlite:
            _engine_ready = True
            return

        # For other databases, verify connection
        if not _probe_connect(engine):
            _logger.error(
                "Marketplace database unreachable."
            )
            raise RuntimeError("Database connection failed")

engine = _create_engine(DATABASE_URL)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

# ===== Models =====

class Agent(Base):
    """Marketplace Agent"""

    __tablename__ = "agents"

    # For Oracle, use autoincrement=True to let the database generate the ID
    # For SQLite/PostgreSQL, use autoincrement=True
    # Note: Oracle tables need GENERATED BY DEFAULT AS IDENTITY column for this to work
    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(100), nullable=False)
    slug = Column(String(120), unique=True, nullable=False)
    description = Column(String(1000), nullable=False)
    category = Column(String(50), nullable=False, index=True)
    tags = Column(String(500), nullable=True)  # comma-separated
    yaml_content = Column(Text, nullable=True)  # Now nullable - content stored in physical files
    yaml_filename = Column(String(255), nullable=False)
    yaml_version = Column(String(20), default="1.0.0", nullable=False)

    # SKILL column exists in database but not mapped in SQLAlchemy model
    # This column is for distinguishing skills from agents in the same table
    # We don't map it here to avoid INSERT issues with existing database

    status = Column(String(20), default="pending", nullable=False, index=True)

    # submitted_by now references TBL_APEX_USER_MANAGEMENT (external table)
    # approved_by and rejected_by are now stored as strings (admin usernames)
    # Changed to String to handle both integer IDs and usernames from external table
    submitted_by = Column(String(50), nullable=False, index=True)
    approved_by = Column(String(50), nullable=True)
    rejected_by = Column(String(50), nullable=True)

    review_notes = Column(String(2000), nullable=True)
    approved_at = Column(DateTime, nullable=True)
    rejected_at = Column(DateTime, nullable=True)
    submitted_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    download_count = Column(Integer, default=0, nullable=False)
    view_count = Column(Integer, default=0, nullable=False)
    like_count = Column(Integer, default=0, nullable=False)
    dislike_count = Column(Integer, default=0, nullable=False)

    # Removed relationship with User table
    downloads = relationship("UserDownload", back_populates="agent")
    views = relationship("UserView", back_populates="agent")
    likes = relationship("UserLike", back_populates="agent")

class UserDownload(Base):
    __tablename__ = "user_downloads"

    # id is a NUMBER type to match the actual Oracle database schema
    # Changed from String(50) to Integer to match Oracle NUMBER(38,0)
    # For Oracle, use autoincrement=True to let the database generate the ID
    # For SQLite/PostgreSQL, use autoincrement=True
    # Note: Oracle tables need GENERATED BY DEFAULT AS IDENTITY column for this to work
    id = Column(Integer, primary_key=True, autoincrement=True)
    # user_id is VARCHAR2(50 BYTE) in Oracle, not referencing TBL_APEX_USER_MANAGEMENT
    # Using String to match the actual Oracle database schema
    user_id = Column(String(50), nullable=False, index=True)
    agent_id = Column(Integer, ForeignKey("agents.id"), nullable=False, index=True)
    # Explicitly set downloaded_at without default to avoid SQLAlchemy issues
    # Changed from DateTime to Date to match Oracle DATE type
    downloaded_at = Column(Date, nullable=False)

    # Removed unique constraint to allow multiple downloads by same user
    # __table_args__ = (UniqueConstraint("user_id", "agent_id", name="ud_unique"),)

    # Removed relationship with User table
    agent = relationship("Agent", back_populates="downloads")

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        if 'downloaded_at' not in kwargs:
            # Use datetime.date() instead of datetime.utcnow() to match Oracle DATE type
            self.downloaded_at = datetime.utcnow().date()

class UserView(Base):
    __tablename__ = "user_views"

    # id references TBL_APEX_USER_MANAGEMENT.aum_user_id (external table)
    # Using String as primary key, no autoincrement needed
    id = Column(String(50), primary_key=True)
    # user_id references TBL_APEX_USER_MANAGEMENT.aum_user_id (external table)
    user_id = Column(String(50), nullable=False, index=True)
    agent_id = Column(Integer, ForeignKey("agents.id"), nullable=False, index=True)
    viewed_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    __table_args__ = (UniqueConstraint("user_id", "agent_id", name="uv_unique"),)

    # Removed relationship with User table
    agent = relationship("Agent", back_populates="views")

class UserLike(Base):
    __tablename__ = "user_likes"

    # id is a NUMBER type to match the Oracle database schema
    # Using Integer with autoincrement=True to let the database generate the ID
    # For Oracle, the table uses GENERATED BY DEFAULT AS IDENTITY
    # so we don't set id manually - let Oracle auto-generate it
    id = Column(Integer, primary_key=True, autoincrement=True)
    # user_id is VARCHAR2(50 BYTE) in Oracle, not referencing TBL_APEX_USER_MANAGEMENT
    # Using String to match the actual Oracle database schema
    user_id = Column(String(50), nullable=False, index=True)
    agent_id = Column(Integer, ForeignKey("agents.id"), nullable=False, index=True)
    reaction_type = Column(String(10), nullable=False)
    # Explicitly set liked_at without default to avoid SQLAlchemy issues
    liked_at = Column(DateTime, nullable=False)

    __table_args__ = (UniqueConstraint("user_id", "agent_id", name="ul_unique"),)

    # Removed relationship with User table
    agent = relationship("Agent", back_populates="likes")

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        if 'reaction_type' not in kwargs:
            self.reaction_type = "like"
        if 'liked_at' not in kwargs:
            self.liked_at = datetime.utcnow()

class AgentUpdateRequest(Base):
    __tablename__ = "agent_update_requests"

    # For Oracle, use autoincrement=True to let the database generate the ID
    # For SQLite/PostgreSQL, use autoincrement=True
    # Note: Oracle tables need GENERATED BY DEFAULT AS IDENTITY column for this to work
    id = Column(Integer, primary_key=True, autoincrement=True)
    agent_id = Column(Integer, ForeignKey("agents.id"), nullable=False, index=True)
    # requested_by now stores the username (string) instead of numeric user ID
    # Changed to String to match how it's handled in the Agent model
    requested_by = Column(String(50), nullable=False, index=True)

    proposed_name = Column(String(100), nullable=False)
    proposed_description = Column(String(1000), nullable=False)
    proposed_category = Column(String(50), nullable=False)
    proposed_tags = Column(String(500), nullable=True)
    proposed_yaml_content = Column(Text, nullable=True)  # Now nullable - content stored in physical files
    proposed_yaml_filename = Column(String(255), nullable=False)
    proposed_yaml_version = Column(String(20), nullable=False)

    # SKILL column exists in database but not mapped in SQLAlchemy model
    # This column is for distinguishing skills from agents in the same table
    # We don't map it here to avoid INSERT issues with existing database

    status = Column(String(20), default="pending", nullable=False, index=True)
    # approved_by and rejected_by are now stored as strings (admin usernames)
    approved_by = Column(String(50), nullable=True)
    rejected_by = Column(String(50), nullable=True)
    review_notes = Column(String(2000), nullable=True)

    requested_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    approved_at = Column(DateTime, nullable=True)
    rejected_at = Column(DateTime, nullable=True)

    # At most one *pending* update request per agent (DB-enforced on SQLite/Postgres).
    # Oracle: same rule is enforced in routes (see request-update handlers); SQLAlchemy
    # does not support oracle_where on Index in all versions.
    __table_args__ = (
        ()
        if _is_oracle
        else (
            Index(
                "aur_one_pending",
                "agent_id",
                unique=True,
                sqlite_where=text("status = 'pending'"),
                postgresql_where=text("status = 'pending'"),
            ),
        )
    )

    agent = relationship("Agent", foreign_keys=[agent_id])
    # Removed relationship with User table

class Skill(Base):
    """Marketplace Skill"""

    __tablename__ = "skills"

    # For Oracle, use autoincrement=True to let the database generate the ID
    # For SQLite/PostgreSQL, use autoincrement=True
    # Note: Oracle tables need GENERATED BY DEFAULT AS IDENTITY column for this to work
    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(100), nullable=False)
    slug = Column(String(120), unique=True, nullable=False)
    description = Column(String(1000), nullable=False)
    category = Column(String(50), nullable=False, index=True)
    tags = Column(String(500), nullable=True)  # comma-separated
    markdown_content = Column(Text, nullable=True)  # Now nullable - content stored in physical files
    markdown_filename = Column(String(255), nullable=False)
    markdown_version = Column(String(20), default="1.0.0", nullable=False)

    status = Column(String(20), default="pending", nullable=False, index=True)

    # submitted_by now references TBL_APEX_USER_MANAGEMENT (external table)
    # approved_by and rejected_by are now stored as strings (admin usernames)
    # Changed to String to handle both integer IDs and usernames from external table
    submitted_by = Column(String(50), nullable=False, index=True)
    approved_by = Column(String(50), nullable=True)
    rejected_by = Column(String(50), nullable=True)

    review_notes = Column(String(2000), nullable=True)
    approved_at = Column(DateTime, nullable=True)
    rejected_at = Column(DateTime, nullable=True)
    submitted_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

    download_count = Column(Integer, default=0, nullable=False)
    view_count = Column(Integer, default=0, nullable=False)
    like_count = Column(Integer, default=0, nullable=False)
    dislike_count = Column(Integer, default=0, nullable=False)

    # Removed relationship with User table
    downloads = relationship("SkillDownload", back_populates="skill")
    views = relationship("SkillView", back_populates="skill")
    likes = relationship("SkillLike", back_populates="skill")

class SkillDownload(Base):
    __tablename__ = "skill_downloads"

    # id is a NUMBER type to match the actual Oracle database schema
    # Changed from String(50) to Integer to match Oracle NUMBER(38,0)
    # For Oracle, use autoincrement=True to let the database generate the ID
    # For SQLite/PostgreSQL, use autoincrement=True
    # Note: Oracle tables need GENERATED BY DEFAULT AS IDENTITY column for this to work
    id = Column(Integer, primary_key=True, autoincrement=True)
    # user_id is VARCHAR2(50 BYTE) in Oracle, not referencing TBL_APEX_USER_MANAGEMENT
    # Using String to match the actual Oracle database schema
    user_id = Column(String(50), nullable=False, index=True)
    skill_id = Column(Integer, ForeignKey("skills.id"), nullable=False, index=True)
    # Explicitly set downloaded_at without default to avoid SQLAlchemy issues
    # Changed from DateTime to Date to match Oracle DATE type
    downloaded_at = Column(Date, nullable=False)

    # Removed unique constraint to allow multiple downloads by same user
    # __table_args__ = (UniqueConstraint("user_id", "skill_id", name="sd_unique"),)

    # Removed relationship with User table
    skill = relationship("Skill", back_populates="downloads")

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        if 'downloaded_at' not in kwargs:
            # Use datetime.date() instead of datetime.utcnow() to match Oracle DATE type
            self.downloaded_at = datetime.utcnow().date()

class SkillView(Base):
    __tablename__ = "skill_views"

    # id references TBL_APEX_USER_MANAGEMENT.aum_user_id (external table)
    # Using String as primary key, no autoincrement needed
    id = Column(String(50), primary_key=True)
    # user_id references TBL_APEX_USER_MANAGEMENT.aum_user_id (external table)
    user_id = Column(String(50), nullable=False, index=True)
    skill_id = Column(Integer, ForeignKey("skills.id"), nullable=False, index=True)
    viewed_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    __table_args__ = (UniqueConstraint("user_id", "skill_id", name="sv_unique"),)

    # Removed relationship with User table
    skill = relationship("Skill", back_populates="views")

class SkillLike(Base):
    __tablename__ = "skill_likes"

    # id is a NUMBER type to match the Oracle database schema
    # Using Integer with autoincrement=True to let the database generate the ID
    # For Oracle, the table uses GENERATED BY DEFAULT AS IDENTITY
    # so we don't set id manually - let Oracle auto-generate it
    id = Column(Integer, primary_key=True, autoincrement=True)
    # user_id is VARCHAR2(50 BYTE) in Oracle, not referencing TBL_APEX_USER_MANAGEMENT
    # Using String to match the actual Oracle database schema
    user_id = Column(String(50), nullable=False, index=True)
    skill_id = Column(Integer, ForeignKey("skills.id"), nullable=False, index=True)
    reaction_type = Column(String(10), nullable=False)
    # Explicitly set liked_at without default to avoid SQLAlchemy issues
    liked_at = Column(DateTime, nullable=False)

    __table_args__ = (UniqueConstraint("user_id", "skill_id", name="sl_unique"),)

    # Removed relationship with User table
    skill = relationship("Skill", back_populates="likes")

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        if 'reaction_type' not in kwargs:
            self.reaction_type = "like"
        if 'liked_at' not in kwargs:
            self.liked_at = datetime.utcnow()

class SkillUpdateRequest(Base):
    __tablename__ = "skill_update_requests"

    # For Oracle, use autoincrement=True to let the database generate the ID
    # For SQLite/PostgreSQL, use autoincrement=True
    # Note: Oracle tables need GENERATED BY DEFAULT AS IDENTITY column for this to work
    id = Column(Integer, primary_key=True, autoincrement=True)
    skill_id = Column(Integer, ForeignKey("skills.id"), nullable=False, index=True)
    # requested_by now stores the username (string) instead of numeric user ID
    # Changed to String to match how it's handled in the Skill model
    requested_by = Column(String(50), nullable=False, index=True)

    proposed_name = Column(String(100), nullable=False)
    proposed_description = Column(String(1000), nullable=False)
    proposed_category = Column(String(50), nullable=False)
    proposed_tags = Column(String(500), nullable=True)
    proposed_markdown_content = Column(Text, nullable=True)  # Now nullable - content stored in physical files
    proposed_markdown_filename = Column(String(255), nullable=False)
    proposed_markdown_version = Column(String(20), nullable=False)

    status = Column(String(20), default="pending", nullable=False, index=True)
    # approved_by and rejected_by are now stored as strings (admin usernames)
    approved_by = Column(String(50), nullable=True)
    rejected_by = Column(String(50), nullable=True)
    review_notes = Column(String(2000), nullable=True)

    requested_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    approved_at = Column(DateTime, nullable=True)
    rejected_at = Column(DateTime, nullable=True)

    # At most one *pending* update request per skill (DB-enforced on SQLite/Postgres).
    # Oracle: same rule is enforced in routes (see request-update handlers); SQLAlchemy
    # does not support oracle_where on Index in all versions.
    __table_args__ = (
        ()
        if _is_oracle
        else (
            Index(
                "sur_one_pending",
                "skill_id",
                unique=True,
                sqlite_where=text("status = 'pending'"),
                postgresql_where=text("status = 'pending'"),
            ),
        )
    )

    skill = relationship("Skill", foreign_keys=[skill_id])
    # Removed relationship with User table

class Admin(Base):
    __tablename__ = "admins"

    # For Oracle, use autoincrement=True to let the database generate the ID
    # For SQLite/PostgreSQL, use autoincrement=True
    # Note: Oracle tables need GENERATED BY DEFAULT AS IDENTITY column for this to work
    id = Column(Integer, primary_key=True, autoincrement=True)
    username = Column(String(50), unique=True, nullable=False)
    name = Column(String(100), nullable=False)
    is_superadmin = Column(Boolean, default=False, nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)

class AuditLog(Base):
    """Audit log for tracking user activity"""
    __tablename__ = "audit_logs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    timestamp = Column(DateTime, nullable=False)
    user_id = Column(String(128), nullable=False, index=True)
    surface = Column(String(20), nullable=False, index=True)
    feature = Column(String(64), nullable=False, index=True)
    request_id = Column(String(64), nullable=False, index=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)

    __table_args__ = (
        Index('idx_audit_user_surface', 'user_id', 'surface'),
        Index('idx_audit_feature', 'feature'),
    )

def init_db():
    """Create tables and seed default superadmins if missing.

    Seeds ``smartavya_anangare`` and ``mpuri`` when absent. If ``mpuri`` already exists as a
    non-superadmin row, promotes to active superadmin so redeploys stay consistent.
    """
    ensure_marketplace_engine_and_schema()
    try:
        # Create tables for both Oracle and non-Oracle databases
        Base.metadata.create_all(bind=engine)

        if _is_oracle:
            # Oracle: Create IDENTITY columns for tables that don't have them
            # This ensures auto-increment works properly
            with engine.connect() as conn:
                tables_to_update = [
                    ("agents", "agents_id_seq"),
                    ("user_downloads", "user_downloads_id_seq"),
                    ("user_likes", "user_likes_id_seq"),
                    ("agent_update_requests", "agent_update_requests_id_seq"),
                    ("admins", "admins_id_seq"),
                ]
                
                for table_name, _ in tables_to_update:
                    try:
                        # Check if the table has an IDENTITY column
                        result = conn.execute(text(f"""
                            SELECT column_name
                            FROM user_tab_identity_cols
                            WHERE table_name = UPPER(:table_name)
                        """), {"table_name": table_name})
                        has_identity = result.fetchone() is not None
                        
                        if not has_identity:
                            # Add IDENTITY column using ALTER TABLE
                            # First, we need to recreate the table with IDENTITY
                            # For now, we'll just log that the table needs to be updated
                            _logger.warning(
                                f"Table {table_name} does not have an IDENTITY column. "
                                "Please recreate the table with GENERATED BY DEFAULT AS IDENTITY."
                            )
                    except Exception as e:
                        _logger.warning(f"Failed to check IDENTITY for table {table_name}: {e}")
            
            _logger.info("Oracle database detected - IDENTITY columns configuration check completed")
        else:
            _logger.info("Non-Oracle database detected - using standard auto-increment")

        # Migrate existing YAML files from database to physical storage
        if migrate_existing_files_to_storage is not None:
            db = SessionLocal()
            try:
                migrate_count = migrate_existing_files_to_storage(db)
                _logger.info(f"Migrated {migrate_count} YAML files to physical storage")
            except Exception as e:
                _logger.error(f"Migration failed: {e}")
            finally:
                db.close()

        # Migrate requested_by column from Integer to String in agent_update_requests table
        db = SessionLocal()
        try:
            migrate_count = migrate_requested_by_to_string(db)
            _logger.info(f"Migrated {migrate_count} agent_update_requests records")
        except Exception as e:
            _logger.error(f"Failed to migrate requested_by column: {e}")
        finally:
            db.close()

        if _is_oracle:
            with engine.connect() as conn:
                # Check if any admins exist in the database
                # If admins exist, use them; otherwise, insert default superadmins
                try:
                    result = conn.execute(text("""
                        SELECT COUNT(*) FROM ADMINS
                    """))
                    admin_count = result.scalar()
                    if admin_count == 0:
                        # No admins exist, insert default superadmins
                        _logger.info("No admins found in Oracle database, inserting default superadmins")
                        conn.execute(text("""
                            INSERT INTO ADMINS (id, username, name, is_superadmin, is_active, created_at, updated_at)
                            VALUES (1, 'smartavya_anangare', 'Smartavya Anangare', 1, 1, SYSTIMESTAMP, SYSTIMESTAMP)
                        """))
                        conn.execute(text("""
                            INSERT INTO ADMINS (id, username, name, is_superadmin, is_active, created_at, updated_at)
                            VALUES (2, 'mpuri', 'mpuri', 1, 1, SYSTIMESTAMP, SYSTIMESTAMP)
                        """))
                        conn.commit()
                        _logger.info("Default superadmins inserted into Oracle database")
                    else:
                        # Admins already exist, log them for debugging
                        _logger.info(f"Found {admin_count} admin(s) in Oracle database")
                        result = conn.execute(text("""
                            SELECT username, is_superadmin, is_active FROM ADMINS
                        """))
                        for admin in result.fetchall():
                            _logger.info(f"  Admin: {admin[0]} (Superadmin: {admin[1]}, Active: {admin[2]})")
                except Exception as exc:
                    if "ORA-00001" in str(exc):  # Duplicate key
                        _logger.info("Superadmin users already exist")
                    else:
                        _logger.error(f"Error checking/inserting admins: {exc}")
                        raise
        else:
            db = SessionLocal()
            try:
                default_superadmins: tuple[tuple[str, str], ...] = (
                    ("smartavya_anangare", "Smartavya Anangare"),
                    ("mpuri", "mpuri"),
                )
                changed = False
                for username, display_name in default_superadmins:
                    row = db.query(Admin).filter_by(username=username).first()
                    if not row:
                        db.add(
                            Admin(
                                username=username,
                                name=display_name,
                                is_superadmin=True,
                                is_active=True,
                            )
                        )
                        changed = True
                        _logger.info("Marketplace superadmin seeded: %s", username)
                    elif username == "mpuri" and (not row.is_superadmin or not row.is_active):
                        row.is_superadmin = True
                        row.is_active = True
                        changed = True
                        _logger.info("Marketplace admin mpuri promoted to active superadmin")
                if changed:
                    db.commit()
            finally:
                db.close()

    except Exception as exc:
        _logger.error("Marketplace DB seed failed: %s", exc)
        raise

def migrate_requested_by_to_string(db: Session) -> int:
    """Migrate requested_by column from Integer to String in agent_update_requests table.

    This function handles the migration for existing data when the column type changes.
    Returns the number of rows migrated.
    """
    try:
        # Check if the table exists and has data
        result = db.execute(text("SELECT COUNT(*) FROM agent_update_requests"))
        count = result.scalar()
        if count == 0:
            _logger.info("No agent_update_requests to migrate (table is empty)")
            return 0

        _logger.info(f"Migrating {count} agent_update_requests records to store requested_by as string")

        # For SQLite and non-Oracle databases, we can use ALTER TABLE
        if not _is_oracle:
            try:
                # For SQLite, we need to create a new table and copy data
                if _is_sqlite:
                    _logger.info("Migrating requested_by column for SQLite database")

                    # Create a backup table
                    db.execute(text("""
                        CREATE TABLE IF NOT EXISTS agent_update_requests_backup AS
                        SELECT * FROM agent_update_requests
                    """))

                    # Drop the original table
                    db.execute(text("DROP TABLE agent_update_requests"))

                    # Recreate with the new schema
                    Base.metadata.create_all(bind=engine, tables=[AgentUpdateRequest.__table__])

                    # Copy data back, converting requested_by to string
                    db.execute(text("""
                        INSERT INTO agent_update_requests
                        (id, agent_id, requested_by, proposed_name, proposed_description,
                         proposed_category, proposed_tags, proposed_yaml_content, proposed_yaml_filename,
                         proposed_yaml_version, status, approved_by, rejected_by, review_notes,
                         requested_at, approved_at, rejected_at)
                        SELECT
                        id, agent_id, CAST(requested_by AS TEXT), proposed_name, proposed_description,
                         proposed_category, proposed_tags, proposed_yaml_content, proposed_yaml_filename,
                         proposed_yaml_version, status, approved_by, rejected_by, review_notes,
                         requested_at, approved_at, rejected_at
                        FROM agent_update_requests_backup
                    """))

                    # Drop the backup table
                    db.execute(text("DROP TABLE agent_update_requests_backup"))

                    _logger.info("Successfully migrated requested_by column for SQLite")
                    return count
            except Exception as e:
                _logger.error(f"Failed to migrate requested_by column: {e}")
                # Try to restore from backup if it exists
                try:
                    if _is_sqlite:
                        db.execute(text("DROP TABLE agent_update_requests"))
                        db.execute(text("ALTER TABLE agent_update_requests_backup RENAME TO agent_update_requests"))
                except Exception as restore_e:
                    _logger.error(f"Failed to restore from backup: {restore_e}")
                raise

        # For Oracle, we need to use ALTER TABLE MODIFY
        if _is_oracle:
            _logger.info("Migrating requested_by column for Oracle database")
            try:
                # Oracle: Modify the column type
                db.execute(text("""
                    ALTER TABLE agent_update_requests
                    MODIFY (requested_by VARCHAR2(50))
                """))
                _logger.info("Successfully modified requested_by column in Oracle")
                return count
            except Exception as e:
                _logger.error(f"Failed to modify requested_by column in Oracle: {e}")
                raise

        return count
    except Exception as e:
        _logger.error(f"Migration failed: {e}")
        raise

def get_db():
    ensure_marketplace_engine_and_schema()
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

# ===== External Table Models =====

class ApexUserManagement(Base):
    """APEX User Management external table (TBL_APEX_USER_MANAGEMENT).

    This table is managed externally and contains user information.
    The AUM_USER_ID is a NUMBER type in Oracle.
    """
    __tablename__ = "TBL_APEX_USER_MANAGEMENT"

    aum_user_id = Column(Integer, primary_key=True)
    username = Column(String(100), nullable=True)
    email = Column(String(200), nullable=True)
    created_at = Column(DateTime, nullable=True)
    updated_at = Column(DateTime, nullable=True)

# ===== Helper Functions =====

def get_username_from_user_id(user_id: int, db: Session) -> Optional[str]:
    """Get the username from TBL_APEX_USER_MANAGEMENT by numeric user ID.

    Args:
        user_id: The numeric AUM_USER_ID
        db: Database session

    Returns:
        The username if found, None otherwise
    """
    try:
        result = db.query(ApexUserManagement).filter(
            ApexUserManagement.aum_user_id == user_id
        ).first()
        if result:
            return result.username
        return None
    except Exception as e:
        _logger.warning(f"Failed to get username for user ID '{user_id}': {e}")
        return None


def get_next_sequence_value(db: Session, seq_name: str) -> int:
    """Get the next value from an Oracle sequence.

    Args:
        db: Database session
        seq_name: Name of the sequence

    Returns:
        The next sequence value
    """
    result = db.execute(text(f"SELECT {seq_name}.NEXTVAL FROM DUAL"))
    return result.scalar()

def get_last_inserted_id(db: Session, table_name: str) -> int:
    """Get the last inserted ID from a table with IDENTITY column.

    Args:
        db: Database session
        table_name: Name of the table

    Returns:
        The last inserted ID
    """
    result = db.execute(text(f"""
        SELECT id FROM {table_name}
        WHERE ROWNUM = 1
        ORDER BY id DESC
    """))
    row = result.fetchone()
    if row:
        return row[0]
    raise RuntimeError(f"No rows found in table {table_name}")

def record_audit_to_db(
    db: Session,
    user: str,
    surface: str,
    feature: str,
    request_id: str = None
) -> None:
    """Store audit log in database."""
    try:
        audit_log = AuditLog(
            timestamp=datetime.utcnow(),
            user_id=user,
            surface=surface,
            feature=feature,
            request_id=request_id or "-"
        )
        db.add(audit_log)
        db.commit()
    except Exception as e:
        _logger.error(f"Failed to record audit log to database: {e}")
        raise

def migrate_audit_logs_to_db() -> None:
    """Migrate existing audit logs from files to database."""
    from apex_backend.addons.marketplace.database import SessionLocal, init_db
    import json
    import os

    # Initialize database
    init_db()

    log_dir = os.environ.get("APEX_AUDIT_LOG_DIR") or os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(__file__)))), "logs"
    )
    log_file = os.path.join(log_dir, "apex-audit.log")

    if not os.path.exists(log_file):
        _logger.info("No audit log file found for migration")
        return

    db = SessionLocal()
    try:
        with open(log_file, 'r', encoding='utf-8') as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue

                try:
                    log_entry = json.loads(line)
                    audit_log = AuditLog(
                        timestamp=datetime.strptime(log_entry['timestamp'], "%Y-%m-%dT%H:%M:%S"),
                        user_id=log_entry['user'],
                        surface=log_entry['surface'],
                        feature=log_entry['feature'],
                        request_id=log_entry['request_id'],
                        created_at=datetime.utcnow()
                    )
                    db.add(audit_log)
                except Exception as e:
                    _logger.warning(f"Failed to migrate log entry: {e}")

        db.commit()
        _logger.info("Audit log migration to database completed successfully")
    except Exception as e:
        _logger.error(f"Audit log migration failed: {e}")
        db.rollback()
    finally:
        db.close()