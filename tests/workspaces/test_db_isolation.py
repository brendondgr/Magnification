"""Each workspace has its own SQLite database (``database/init_db.py``), on a temporary root."""

import sqlite3
import threading

from utils.backend.database import init_db
from utils.backend.database import operations as db_ops
from utils.backend.workspaces import context, paths, registry


def _job(title):
    return {"title": title, "company": "Acme", "location": "Tallahassee, FL",
            "link": f"https://example.com/{title}", "description": "python"}


def _titles():
    return [j["title"] for j in db_ops.get_all_jobs()]


def test_two_workspaces_never_see_each_others_rows():
    registry.create_workspace("Part-Time")
    with context.use_workspace("internships"):
        db_ops.add_job(_job("ML Research Intern"))
        db_ops.create_profile({"name": "intern", "is_active": 1, "skills": ["nlp"]})
    with context.use_workspace("part-time"):
        db_ops.add_job(_job("Part-Time Data Analyst"))
        db_ops.create_profile({"name": "part", "is_active": 1, "skills": ["sql"]})

    with context.use_workspace("internships"):
        assert _titles() == ["ML Research Intern"]
        assert db_ops.get_active_profile()["skills"] == ["nlp"]
    with context.use_workspace("part-time"):
        assert _titles() == ["Part-Time Data Analyst"]
        assert db_ops.get_active_profile()["skills"] == ["sql"]

    # Two separate files on disk, each with only its own job.
    for slug, title in (("internships", "ML Research Intern"), ("part-time", "Part-Time Data Analyst")):
        conn = sqlite3.connect(paths.db_path(slug))
        try:
            assert conn.execute("SELECT title FROM jobs").fetchall() == [(title,)]
        finally:
            conn.close()


def test_the_active_workspace_decides_where_unpinned_sessions_go():
    registry.create_workspace("Part-Time")
    db_ops.add_job(_job("Legacy job"))
    registry.set_active("part-time")
    assert _titles() == []
    db_ops.add_job(_job("Part-time job"))
    registry.set_active("internships")
    assert _titles() == ["Legacy job"]


def test_reset_database_only_clears_the_current_workspace():
    registry.create_workspace("Part-Time")
    with context.use_workspace("internships"):
        db_ops.add_job(_job("Keep me"))
    with context.use_workspace("part-time"):
        db_ops.add_job(_job("Clear me"))
        init_db.reset_database()
        assert _titles() == []
    with context.use_workspace("internships"):
        assert _titles() == ["Keep me"]


def test_a_pinned_thread_keeps_writing_to_its_workspace_after_a_switch():
    registry.create_workspace("Part-Time")
    switched = threading.Event()

    def scrape():
        switched.wait(5)
        db_ops.add_job(_job("Found by the old scrape"))

    thread = context.spawn_in_workspace(scrape, label="Find Jobs")
    registry.set_active("part-time")  # the user switches mid-scrape
    switched.set()
    thread.join(5)

    assert _titles() == []  # part-time stayed clean
    with context.use_workspace("internships"):
        assert _titles() == ["Found by the old scrape"]


def test_a_new_workspace_database_is_created_with_every_table_on_first_use():
    registry.create_workspace("Part-Time")
    with context.use_workspace("part-time"):
        init_db.init_database()
    conn = sqlite3.connect(paths.db_path("part-time"))
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    finally:
        conn.close()
    assert {"jobs", "profiles", "job_analyses", "application_statuses"} <= tables


def test_dispose_engine_releases_the_workspace_database():
    registry.create_workspace("Part-Time")
    with context.use_workspace("part-time"):
        db_ops.add_job(_job("x"))
    init_db.dispose_engine("part-time")
    assert str(paths.db_path("part-time")) not in init_db._engines
    with context.use_workspace("part-time"):
        assert _titles() == ["x"]  # reopens on next use
