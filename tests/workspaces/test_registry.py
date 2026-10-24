"""The workspace registry (``utils/backend/workspaces/registry.py``) on a temporary root."""

import json

import pytest

from utils.backend.workspaces import registry
from utils.backend.workspaces.paths import config_dir, trash_dir, workspace_dir


def test_missing_registry_reads_as_the_legacy_workspace_without_writing(tmp_workspace_root):
    workspaces = registry.list_workspaces()
    assert [w["slug"] for w in workspaces] == ["internships"]
    assert workspaces[0]["active"] is True
    assert workspaces[0]["daily_search"] is True
    assert registry.active_slug() == "internships"
    assert not registry.registry_path().exists()


def test_create_assigns_unique_slugs_and_appends_in_order():
    a = registry.create_workspace("Part-Time")
    b = registry.create_workspace("part time!")
    assert a["slug"] == "part-time"
    assert b["slug"] == "part-time-2"
    assert [w["order"] for w in registry.list_workspaces()] == [1, 2, 3]
    assert config_dir("part-time").is_dir()
    # A new workspace is never activated by creating it.
    assert registry.active_slug() == "internships"


def test_create_rejects_blank_and_overlong_names():
    with pytest.raises(registry.WorkspaceError):
        registry.create_workspace("   ")
    with pytest.raises(registry.WorkspaceError):
        registry.create_workspace("x" * 61)


def test_save_is_atomic_and_round_trips():
    registry.create_workspace("Part-Time", daily_search=True)
    path = registry.registry_path()
    on_disk = json.loads(path.read_text())
    assert on_disk["active"] == "internships"
    assert {w["slug"] for w in on_disk["workspaces"]} == {"internships", "part-time"}
    assert not path.with_suffix(".json.tmp").exists()


def test_update_renames_toggles_and_reorders():
    registry.create_workspace("Part-Time")
    registry.create_workspace("Contract")
    registry.update_workspace("internships", name="Research Internships", daily_search=False)
    registry.update_workspace("contract", order=1)
    workspaces = registry.list_workspaces()
    assert [w["slug"] for w in workspaces] == ["contract", "internships", "part-time"]
    assert [w["order"] for w in workspaces] == [1, 2, 3]
    legacy = registry.get_workspace("internships")
    assert legacy["name"] == "Research Internships" and legacy["daily_search"] is False
    with pytest.raises(registry.WorkspaceError):
        registry.update_workspace("nope", name="x")


def test_set_active_requires_a_known_workspace():
    registry.create_workspace("Part-Time")
    registry.set_active("part-time")
    assert registry.active_slug() == "part-time"
    with pytest.raises(registry.WorkspaceError):
        registry.set_active("missing")


def test_trash_moves_the_folder_and_protects_legacy_and_active():
    registry.create_workspace("Part-Time")
    marker = workspace_dir("part-time") / "magnificiation.db"
    marker.write_bytes(b"data")

    with pytest.raises(registry.WorkspaceError):
        registry.trash_workspace("internships")
    registry.set_active("part-time")
    with pytest.raises(registry.WorkspaceError):
        registry.trash_workspace("part-time")
    registry.set_active("internships")

    dest = registry.trash_workspace("part-time")
    assert dest is not None and dest.parent == trash_dir()
    assert (dest / "magnificiation.db").read_bytes() == b"data"
    assert not workspace_dir("part-time").exists()
    assert registry.get_workspace("part-time") is None


def test_a_corrupt_registry_falls_back_to_the_legacy_workspace():
    path = registry.registry_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{not json")
    assert [w["slug"] for w in registry.list_workspaces()] == ["internships"]


def test_invalid_entries_and_unknown_active_are_dropped():
    path = registry.registry_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({
        "active": "ghost",
        "workspaces": [{"slug": "../evil", "name": "x"}, {"slug": "part-time", "name": "Part-Time"}],
    }))
    workspaces = registry.list_workspaces()
    assert [w["slug"] for w in workspaces] == ["internships", "part-time"]
    assert registry.active_slug() == "internships"
