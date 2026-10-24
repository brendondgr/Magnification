"""
Workspace operations that span the registry, the databases and the config files: creating a
workspace from an existing one, summarizing workspaces for the UI, and trashing one safely.
"""

import json
import shutil
import sqlite3
from typing import Any, Dict, List, Optional

from loguru import logger

from . import context, paths, registry

# The candidate-profile fields copied into a new workspace (never ids or timestamps).
_PROFILE_COPY_FIELDS = (
    "name", "source_filename", "resume_text", "interests_paragraph", "skills", "job_titles",
    "keyword_groups", "blocked_companies", "title_blocklist", "llm_instructions",
    "favorite_companies",
)


def _copy_file(src, dest) -> bool:
    if not src.exists():
        return False
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dest)
    return True


def create_from(name: str, clone_from: Optional[str] = None, copy_profile: bool = True,
                copy_search: bool = False, copy_guidance: bool = True,
                daily_search: bool = False) -> Dict[str, Any]:
    """Create a workspace, optionally seeded from ``clone_from``.

    Only the candidate profile, the search config (``jobs_config.json``) and the Document Guidance
    can be copied. Jobs, analyses, the tracker and documents always start empty. Returns the new
    registry entry plus a ``copied`` list naming what was carried over.
    """
    from ..database import operations as db_ops

    if clone_from is not None:
        registry.require_workspace(clone_from)
    entry = registry.create_workspace(name, daily_search=daily_search)
    slug = entry["slug"]
    copied: List[str] = []
    if clone_from is not None:
        if copy_search and _copy_file(paths.jobs_config_path(clone_from), paths.jobs_config_path(slug)):
            copied.append("search")
        if copy_guidance and _copy_file(paths.guidance_path(clone_from), paths.guidance_path(slug)):
            copied.append("guidance")
        if copy_profile:
            with context.use_workspace(clone_from):
                profile = db_ops.get_active_profile()
            if profile:
                fields = {k: profile[k] for k in _PROFILE_COPY_FIELDS if k in profile}
                with context.use_workspace(slug):
                    db_ops.create_profile({**fields, "is_active": 1})
                copied.append("profile")
    logger.info(f"Created workspace {slug!r} (from {clone_from!r}, copied {copied}).")
    return {**entry, "copied": copied}


def _job_count(slug: str) -> int:
    """Visible jobs in ``slug``'s database, read without opening (or creating) an engine."""
    path = paths.db_path(slug)
    if not path.exists():
        return 0
    try:
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            return int(conn.execute("SELECT COUNT(*) FROM jobs WHERE ignore = 0").fetchone()[0])
        finally:
            conn.close()
    except sqlite3.Error:
        return 0


def _last_daily(slug: str) -> Optional[Dict[str, Any]]:
    try:
        with open(paths.daily_state_path(slug), encoding="utf-8") as f:
            state = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(state, dict) or not state.get("last_run_date"):
        return None
    return {"date": state.get("last_run_date"), "status": state.get("last_status"),
            "at": state.get("last_run_at")}


def summaries() -> List[Dict[str, Any]]:
    """Every workspace in run order, with its job count, last daily-search outcome and legacy flag."""
    return [{**w, "legacy": w["slug"] == registry.LEGACY_SLUG, "job_count": _job_count(w["slug"]),
             "last_daily": _last_daily(w["slug"])}
            for w in registry.list_workspaces()]


def trash(slug: str):
    """Close the workspace's database, then move its folder to the trash."""
    from ..database.init_db import dispose_engine

    registry.require_workspace(slug)
    if any(t["workspace"] == slug for t in context.busy_tasks()):
        raise registry.WorkspaceError("That workspace has a task running; wait for it to finish.")
    if slug != registry.LEGACY_SLUG and slug != registry.active_slug():
        dispose_engine(slug)
    return registry.trash_workspace(slug)
