"""Per-workspace path resolution and the current-workspace context."""

import threading

import pytest

from utils.backend.workspaces import context, paths, registry


def test_legacy_workspace_keeps_todays_paths(tmp_workspace_root):
    root = tmp_workspace_root
    assert paths.db_path("internships") == root / "data" / "magnificiation.db"
    assert paths.jobs_config_path("internships") == root / "config" / "jobs_config.json"
    assert paths.guidance_path("internships") == root / "config" / "document_guidance.json"
    assert paths.pdf_cache_dir("internships") == root / "data" / "generated_pdfs"
    assert paths.daily_state_path("internships") == root / "data" / "daily_search_state.json"


def test_new_workspaces_live_in_one_folder(tmp_workspace_root):
    base = tmp_workspace_root / "data" / "workspaces" / "part-time"
    assert paths.db_path("part-time") == base / "magnificiation.db"
    assert paths.jobs_config_path("part-time") == base / "config" / "jobs_config.json"
    assert paths.guidance_path("part-time") == base / "config" / "document_guidance.json"
    assert paths.pdf_cache_dir("part-time") == base / "generated_pdfs"
    assert paths.daily_state_path("part-time") == base / "daily_search_state.json"


def test_unsafe_slugs_are_refused():
    for bad in ("../x", "A", "", "a/b"):
        with pytest.raises(registry.WorkspaceError):
            paths.db_path(bad)


def test_no_slug_means_the_active_workspace_unless_pinned():
    registry.create_workspace("Part-Time")
    assert paths.is_legacy()
    registry.set_active("part-time")
    assert paths.jobs_config_path().parent.parent.name == "part-time"
    with context.use_workspace("internships"):
        assert paths.is_legacy()
    assert not paths.is_legacy()


def test_use_workspace_rejects_unknown_slugs():
    with pytest.raises(registry.WorkspaceError):
        with context.use_workspace("missing"):
            pass


def test_spawned_threads_keep_their_workspace_and_show_as_busy():
    registry.create_workspace("Part-Time")
    release = threading.Event()
    seen = []

    def work():
        release.wait(5)
        seen.append(context.current_workspace())

    with context.use_workspace("part-time"):
        thread = context.spawn_in_workspace(work, label="Find Jobs")
    # The spawner left part-time, and the active workspace is still internships...
    assert context.current_workspace() == "internships"
    busy = context.busy_tasks()
    assert [(t["label"], t["workspace"]) for t in busy] == [("Find Jobs", "part-time")]
    assert context.busy_tasks(blocking_only=True) == busy
    release.set()
    thread.join(5)
    # ...but the thread acted on the workspace it was started from.
    assert seen == ["part-time"]
    assert context.busy_tasks() == []


@pytest.mark.filterwarnings("ignore::pytest.PytestUnhandledThreadExceptionWarning")
def test_a_failing_task_still_leaves_the_busy_list():
    def boom():
        raise RuntimeError("fail")

    thread = context.spawn_in_workspace(boom, label="Analyze Matches")
    thread.join(5)
    assert context.busy_tasks() == []


def test_non_blocking_tasks_are_busy_but_do_not_block_a_switch():
    release = threading.Event()
    thread = context.spawn_in_workspace(lambda: release.wait(5), label="Cover letter",
                                        blocks_switch=False)
    assert [t["label"] for t in context.busy_tasks()] == ["Cover letter"]
    assert context.busy_tasks(blocking_only=True) == []
    release.set()
    thread.join(5)
