"""
The workspace registry: ``config/workspaces.json``.

A workspace is a self-contained search (its own database, search config, Document Guidance, PDF
cache and daily-search stamp). The registry lists them, records which one is active, and holds the
per-workspace ``name``, ``daily_search`` flag and run ``order``.

The first workspace, ``internships``, is the *legacy* one: its files are the ones the app used
before workspaces existed (``data/magnificiation.db``, ``config/jobs_config.json``, ...), left
exactly where they are. A missing registry file reads as just that one workspace, so nothing is
written until something actually changes. See ``docs/plans/workspaces-multi-profile.md``.
"""

import copy
import json
import re
import shutil
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from .root import project_root

LEGACY_SLUG = "internships"
LEGACY_NAME = "Internships"
REGISTRY_NAME = "workspaces.json"
MAX_NAME_LENGTH = 60

_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
_lock = threading.RLock()
# Parsed registry, reused while the file's mtime is unchanged (it's read on every DB session).
_cache: Dict[str, Any] = {"key": None, "data": None}


class WorkspaceError(ValueError):
    """A workspace request that can't be carried out (unknown slug, bad name, protected, ...)."""


def registry_path() -> Path:
    return project_root() / "config" / REGISTRY_NAME


def is_valid_slug(slug: str) -> bool:
    return isinstance(slug, str) and bool(_SLUG_RE.match(slug))


def slugify(name: str) -> str:
    """Lowercase, hyphen-separated, filesystem-safe slug for ``name``."""
    slug = re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")[:40].strip("-")
    return slug or "workspace"


def _default_registry() -> Dict[str, Any]:
    return {
        "active": LEGACY_SLUG,
        "workspaces": [
            {"slug": LEGACY_SLUG, "name": LEGACY_NAME, "daily_search": True, "order": 1},
        ],
    }


def _normalize(data: Any) -> Dict[str, Any]:
    """Coerce whatever is on disk into a valid registry (legacy entry present, active valid)."""
    if not isinstance(data, dict):
        data = {}
    entries = []
    seen = set()
    for raw in data.get("workspaces") or []:
        if not isinstance(raw, dict) or not is_valid_slug(raw.get("slug")) or raw["slug"] in seen:
            continue
        seen.add(raw["slug"])
        entries.append({
            "slug": raw["slug"],
            "name": str(raw.get("name") or raw["slug"])[:MAX_NAME_LENGTH],
            "daily_search": bool(raw.get("daily_search", False)),
            "order": raw.get("order") if isinstance(raw.get("order"), int) else len(entries) + 1,
            **({"created_at": raw["created_at"]} if raw.get("created_at") else {}),
        })
    if LEGACY_SLUG not in seen:
        entries.insert(0, _default_registry()["workspaces"][0])
    entries.sort(key=lambda w: w["order"])
    for i, w in enumerate(entries, start=1):
        w["order"] = i
    active = data.get("active")
    if active not in {w["slug"] for w in entries}:
        active = LEGACY_SLUG
    return {"active": active, "workspaces": entries}


def load_registry() -> Dict[str, Any]:
    """The registry (a copy — mutate it and pass it to :func:`save_registry`)."""
    path = registry_path()
    with _lock:
        try:
            stat = path.stat()
            key = (str(path), stat.st_mtime_ns, stat.st_size)
        except OSError:
            key = (str(path), None, None)
        if _cache["key"] != key:
            data: Any = None
            if key[1] is not None:
                try:
                    with open(path, encoding="utf-8") as f:
                        data = json.load(f)
                except (OSError, ValueError):
                    data = None
            _cache["key"], _cache["data"] = key, _normalize(data)
        return copy.deepcopy(_cache["data"])


def save_registry(data: Dict[str, Any]) -> None:
    """Write the registry atomically."""
    path = registry_path()
    with _lock:
        data = _normalize(data)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        tmp.replace(path)
        _cache["key"] = None


def list_workspaces() -> List[Dict[str, Any]]:
    """Every workspace in run order, each flagged ``active``."""
    reg = load_registry()
    return [{**w, "active": w["slug"] == reg["active"]} for w in reg["workspaces"]]


def get_workspace(slug: str) -> Optional[Dict[str, Any]]:
    for w in load_registry()["workspaces"]:
        if w["slug"] == slug:
            return w
    return None


def require_workspace(slug: str) -> Dict[str, Any]:
    w = get_workspace(slug)
    if w is None:
        raise WorkspaceError(f"Unknown workspace: {slug!r}")
    return w


def active_slug() -> str:
    return load_registry()["active"]


def set_active(slug: str) -> None:
    with _lock:
        reg = load_registry()
        require_workspace(slug)
        reg["active"] = slug
        save_registry(reg)


def _clean_name(name: Any) -> str:
    name = " ".join(str(name or "").split())
    if not name:
        raise WorkspaceError("A workspace needs a name.")
    if len(name) > MAX_NAME_LENGTH:
        raise WorkspaceError(f"Workspace names are at most {MAX_NAME_LENGTH} characters.")
    return name


def create_workspace(name: str, daily_search: bool = False) -> Dict[str, Any]:
    """Register a new workspace (appended last in run order) and create its folder."""
    from .paths import config_dir, workspace_dir

    name = _clean_name(name)
    with _lock:
        reg = load_registry()
        taken = {w["slug"] for w in reg["workspaces"]}
        base = slugify(name)
        slug, n = base, 2
        while slug in taken:
            suffix = f"-{n}"
            slug = base[: 40 - len(suffix)] + suffix
            n += 1
        entry = {
            "slug": slug,
            "name": name,
            "daily_search": bool(daily_search),
            "order": len(reg["workspaces"]) + 1,
            "created_at": datetime.now().isoformat(timespec="seconds"),
        }
        reg["workspaces"].append(entry)
        config_dir(slug).mkdir(parents=True, exist_ok=True)
        workspace_dir(slug).mkdir(parents=True, exist_ok=True)
        save_registry(reg)
        return dict(entry)


def update_workspace(slug: str, name: Any = None, daily_search: Any = None,
                     order: Any = None) -> Dict[str, Any]:
    """Rename, toggle the daily search, or move to 1-based position ``order``."""
    with _lock:
        reg = load_registry()
        entries = reg["workspaces"]
        entry = next((w for w in entries if w["slug"] == slug), None)
        if entry is None:
            raise WorkspaceError(f"Unknown workspace: {slug!r}")
        if name is not None:
            entry["name"] = _clean_name(name)
        if daily_search is not None:
            entry["daily_search"] = bool(daily_search)
        if order is not None:
            try:
                position = int(order)
            except (TypeError, ValueError):
                raise WorkspaceError("order must be a whole number.")
            entries.remove(entry)
            entries.insert(min(max(position, 1), len(entries) + 1) - 1, entry)
            for i, w in enumerate(entries, start=1):
                w["order"] = i
        save_registry(reg)
        return dict(entry)


def trash_workspace(slug: str) -> Optional[Path]:
    """Unregister ``slug`` and move its folder to ``data/workspaces/.trash/`` (never deleted).

    The legacy workspace and the active workspace can't be trashed. Returns where the folder went
    (``None`` if it had no folder on disk).
    """
    from .paths import trash_dir, workspace_dir

    with _lock:
        reg = load_registry()
        require_workspace(slug)
        if slug == LEGACY_SLUG:
            raise WorkspaceError("The Internships workspace holds the original data and can't be deleted.")
        if slug == reg["active"]:
            raise WorkspaceError("Switch to another workspace before deleting this one.")
        src = workspace_dir(slug)
        dest = None
        if src.exists():
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
            dest = trash_dir() / f"{slug}-{stamp}"
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(dest))
        reg["workspaces"] = [w for w in reg["workspaces"] if w["slug"] != slug]
        save_registry(reg)
        return dest
