"""
Workspace API: list, create, update, switch and delete workspaces.

A workspace is a separate search with its own database and search config (see
``utils/backend/workspaces``). Every other API reads and writes the *active* workspace, so switching
here changes what ``/api/jobs``, ``/api/profile``, ``/api/config/load`` and the rest return.
"""

from flask import Blueprint, jsonify, request
from loguru import logger

from ..workspaces import busy_tasks, registry, service
from ..workspaces.registry import WorkspaceError

workspace_bp = Blueprint("workspace_bp", __name__)


def _error(message: str, status: int = 400):
    return jsonify({"success": False, "message": message}), status


def _listing():
    return {"success": True, "active": registry.active_slug(), "workspaces": service.summaries(),
            "busy": busy_tasks(blocking_only=True)}


@workspace_bp.route("/api/workspaces", methods=["GET"])
def list_workspaces():
    """List every workspace (run order, active flag, job count, last daily search) and running tasks."""
    return jsonify(_listing())


@workspace_bp.route("/api/workspaces", methods=["POST"])
def create_workspace():
    """Create a workspace. Body: ``{name, clone_from?, copy?: {profile, search, guidance}, daily_search?}``.

    ``clone_from`` copies the chosen parts of another workspace (by default the candidate profile and
    Document Guidance, not the search settings). Jobs, analyses, the tracker and documents are never
    copied. The new workspace is not activated.
    """
    data = request.get_json(silent=True) or {}
    copy = data.get("copy") if isinstance(data.get("copy"), dict) else {}
    try:
        entry = service.create_from(
            data.get("name"),
            clone_from=data.get("clone_from") or None,
            copy_profile=bool(copy.get("profile", True)),
            copy_search=bool(copy.get("search", False)),
            copy_guidance=bool(copy.get("guidance", True)),
            daily_search=bool(data.get("daily_search", False)),
        )
    except WorkspaceError as e:
        return _error(str(e))
    return jsonify({**_listing(), "workspace": entry}), 201


@workspace_bp.route("/api/workspaces/<slug>", methods=["PATCH"])
def update_workspace(slug):
    """Rename a workspace, turn its daily search on/off, or move it. Body: ``{name?, daily_search?, order?}``."""
    if registry.get_workspace(slug) is None:
        return _error(f"Unknown workspace: {slug}", 404)
    data = request.get_json(silent=True) or {}
    try:
        registry.update_workspace(slug, name=data.get("name"), daily_search=data.get("daily_search"),
                                  order=data.get("order"))
    except WorkspaceError as e:
        return _error(str(e))
    return jsonify(_listing())


@workspace_bp.route("/api/workspaces/<slug>/activate", methods=["POST"])
def activate_workspace(slug):
    """Switch the app to ``slug``. Refused with 409 while a Find Jobs or Analyze Matches run is going."""
    if registry.get_workspace(slug) is None:
        return _error(f"Unknown workspace: {slug}", 404)
    running = busy_tasks(blocking_only=True)
    if running and slug != registry.active_slug():
        labels = ", ".join(sorted({t["label"] for t in running}))
        return jsonify({"success": False, "busy": running,
                        "message": f"Wait for {labels} to finish before switching."}), 409
    registry.set_active(slug)
    logger.info(f"Active workspace is now {slug!r}.")
    return jsonify(_listing())


@workspace_bp.route("/api/workspaces/<slug>", methods=["DELETE"])
def delete_workspace(slug):
    """Remove a workspace. Its folder is moved to ``data/workspaces/.trash/``, never deleted.

    The Internships workspace (the original data) and the active workspace can't be removed.
    """
    if registry.get_workspace(slug) is None:
        return _error(f"Unknown workspace: {slug}", 404)
    try:
        dest = service.trash(slug)
    except WorkspaceError as e:
        return _error(str(e))
    return jsonify({**_listing(), "trashed_to": str(dest) if dest else None})
