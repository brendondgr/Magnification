"""Workspaces: separate, switchable searches, each with its own database and config.

See ``docs/plans/workspaces-multi-profile.md``.
"""

from .context import busy_tasks, current_workspace, spawn_in_workspace, use_workspace
from .registry import (
    LEGACY_SLUG,
    WorkspaceError,
    create_workspace,
    get_workspace,
    list_workspaces,
    set_active,
    trash_workspace,
    update_workspace,
)

__all__ = [
    "LEGACY_SLUG", "WorkspaceError", "busy_tasks", "create_workspace", "current_workspace",
    "get_workspace", "list_workspaces", "set_active", "spawn_in_workspace", "trash_workspace",
    "update_workspace", "use_workspace",
]
