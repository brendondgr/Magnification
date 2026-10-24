"""
Database Initialization and Session Management for Magnification Job Search Application.

This module handles:
- One SQLAlchemy engine + session factory per workspace database
- Routing every session to the current workspace's database
- Database table creation and migrations
"""

import threading
from contextlib import contextmanager
from typing import Dict, Optional

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import sessionmaker, Session

from ..workspaces import paths as workspace_paths
from .config import ENGINE_OPTIONS, SESSION_OPTIONS
from .models import Base


# One engine (and session factory) per workspace database, keyed by the database file's path and
# created — tables, migrations and all — the first time that workspace is used. Every session the
# app opens goes to the *current* workspace's database (``workspaces.context``), so each
# workspace's jobs, profile, analyses, tracker and documents stay in their own file.
_engines: Dict[str, Engine] = {}
_session_factories: Dict[str, sessionmaker] = {}
_engines_lock = threading.RLock()


def _open(slug: Optional[str] = None) -> str:
    """Create (once) the engine for ``slug``'s database and return its key."""
    path = workspace_paths.db_path(slug)
    key = str(path)
    if key in _engines:
        return key
    with _engines_lock:
        if key not in _engines:
            path.parent.mkdir(parents=True, exist_ok=True)
            engine = create_engine(f"sqlite:///{path}", **ENGINE_OPTIONS)
            Base.metadata.create_all(bind=engine)
            _run_migrations(path)
            _session_factories[key] = sessionmaker(bind=engine, **SESSION_OPTIONS)
            _engines[key] = engine
    return key


def get_engine(slug: Optional[str] = None) -> Engine:
    """The engine for ``slug``'s database (default: the current workspace)."""
    return _engines[_open(slug)]


def SessionLocal() -> Session:
    """A new session on the current workspace's database.

    Kept under the old session-factory name so tests can still swap it out with
    ``monkeypatch.setattr(init_db, "SessionLocal", ...)``.
    """
    return _session_factories[_open()]()


def dispose_engine(slug: str) -> None:
    """Close and forget ``slug``'s engine (before its folder is moved to the trash)."""
    key = str(workspace_paths.db_path(slug))
    with _engines_lock:
        engine = _engines.pop(key, None)
        _session_factories.pop(key, None)
    if engine is not None:
        engine.dispose()


def init_database(slug: Optional[str] = None):
    """
    Initialize a workspace's database (default: the current one) by creating all tables.

    Called once at application startup; other workspaces initialize on first use. Tables are only
    created if they don't already exist, and the lightweight, idempotent column migrations for
    pre-existing databases run afterwards. Safe to call repeatedly.
    """
    key = _open(slug)
    Base.metadata.create_all(bind=_engines[key])
    _run_migrations(workspace_paths.db_path(slug))


def _run_migrations(db_path):
    """Run idempotent additive migrations for databases created before newer columns."""
    from .migrate_profile_blocklists import migrate as migrate_profile_blocklists
    from .migrate_profile_llm_instructions import migrate as migrate_profile_llm_instructions
    from .migrate_profile_favorites import migrate as migrate_profile_favorites
    from .migrate_job_saved import migrate as migrate_job_saved
    from .migrate_job_compensation_checked import migrate as migrate_job_compensation_checked
    from .migrate_job_industry import migrate as migrate_job_industry
    from .migrate_job_pipeline_dates import migrate as migrate_job_pipeline_dates
    from .migrate_clean_bad_compensation import migrate as migrate_clean_bad_compensation
    from .migrate_reset_unlabeled_industry import migrate as migrate_reset_unlabeled_industry
    from .migrate_analysis_fit_source import migrate as migrate_analysis_fit_source
    from .migrate_hide_duplicate_jobs import migrate as migrate_hide_duplicate_jobs
    from .migrate_job_type_remote import migrate as migrate_job_type_remote
    migrate_profile_blocklists(db_path)
    migrate_profile_llm_instructions(db_path)
    migrate_profile_favorites(db_path)
    migrate_job_saved(db_path)
    migrate_job_compensation_checked(db_path)
    migrate_job_industry(db_path)
    migrate_job_pipeline_dates(db_path)
    migrate_analysis_fit_source(db_path)
    migrate_job_type_remote(db_path)
    # Data repair (must run after the columns above exist).
    migrate_clean_bad_compensation(db_path)
    migrate_reset_unlabeled_industry(db_path)
    migrate_hide_duplicate_jobs(db_path)


def get_db_session() -> Session:
    """
    Get a new database session.
    
    Returns:
        Session: A new SQLAlchemy session instance
    
    Note:
        The caller is responsible for closing the session.
        Consider using get_db_context() for automatic cleanup.
    """
    return SessionLocal()


@contextmanager
def get_db_context():
    """
    Context manager for database sessions.
    
    Provides automatic session cleanup and rollback on errors.
    
    Usage:
        with get_db_context() as db:
            jobs = db.query(Job).all()
    
    Yields:
        Session: A SQLAlchemy session that auto-commits on success,
                 rolls back on exception, and always closes.
    """
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def drop_all_tables():
    """
    Drop all tables in the current workspace's database.
    
    WARNING: This will delete all of that workspace's data! Other workspaces are untouched.
    """
    Base.metadata.drop_all(bind=get_engine())


def reset_database():
    """
    Reset the current workspace's database by dropping and recreating all tables.
    
    WARNING: This will delete all of that workspace's data! Other workspaces are untouched.
    """
    drop_all_tables()
    init_database()
