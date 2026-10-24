"""
Where each workspace's files live.

The legacy ``internships`` workspace keeps the paths the app used before workspaces existed, so its
data never moves. Every other workspace lives in one folder, ``data/workspaces/<slug>/``:

    magnificiation.db
    config/jobs_config.json
    config/document_guidance.json
    generated_pdfs/
    daily_search_state.json

Each function takes an optional ``slug``; ``None`` means the current workspace
(:func:`~.context.current_workspace`).
"""

from pathlib import Path
from typing import Optional

from .registry import LEGACY_SLUG, WorkspaceError, is_valid_slug
from .root import project_root

DATABASE_NAME = "magnificiation.db"


def _resolve(slug: Optional[str]) -> str:
    if slug is None:
        from .context import current_workspace
        slug = current_workspace()
    if not is_valid_slug(slug):
        raise WorkspaceError(f"Invalid workspace slug: {slug!r}")
    return slug


def is_legacy(slug: Optional[str] = None) -> bool:
    return _resolve(slug) == LEGACY_SLUG


def workspaces_dir() -> Path:
    return project_root() / "data" / "workspaces"


def trash_dir() -> Path:
    return workspaces_dir() / ".trash"


def workspace_dir(slug: Optional[str] = None) -> Path:
    """The workspace's own folder (the legacy workspace's files are spread over ``data/`` and ``config/``)."""
    slug = _resolve(slug)
    return project_root() / "data" if slug == LEGACY_SLUG else workspaces_dir() / slug


def db_path(slug: Optional[str] = None) -> Path:
    return workspace_dir(slug) / DATABASE_NAME


def config_dir(slug: Optional[str] = None) -> Path:
    slug = _resolve(slug)
    return project_root() / "config" if slug == LEGACY_SLUG else workspace_dir(slug) / "config"


def jobs_config_path(slug: Optional[str] = None) -> Path:
    return config_dir(slug) / "jobs_config.json"


def guidance_path(slug: Optional[str] = None) -> Path:
    return config_dir(slug) / "document_guidance.json"


def pdf_cache_dir(slug: Optional[str] = None) -> Path:
    return workspace_dir(slug) / "generated_pdfs"


def daily_state_path(slug: Optional[str] = None) -> Path:
    return workspace_dir(slug) / "daily_search_state.json"
