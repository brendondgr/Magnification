"""
Contract tests for the workspace API (``routes/workspace_routes.py``).

Everything runs on the suite's temporary workspace root (``tests/conftest.py``): the registry, each
workspace's database and its config files are throwaway, so the real ones are never touched.
"""

import threading

import pytest

from app import application
from utils.backend.database import operations as db_ops
from utils.backend.workspaces import context, paths


@pytest.fixture()
def client():
    application.config.update(TESTING=True)
    return application.test_client()


def _seed_internships():
    db_ops.create_profile({"name": "me", "is_active": 1, "skills": ["nlp", "python"],
                           "interests_paragraph": "Research internships in NLP."})
    db_ops.add_job({"title": "ML Intern", "company": "Acme", "location": "Remote",
                    "link": "https://example.com/1", "description": "nlp"})
    paths.jobs_config_path().parent.mkdir(parents=True, exist_ok=True)
    paths.jobs_config_path().write_text('{"search_terms": ["ml intern"], "sites": ["indeed"]}')
    paths.guidance_path().write_text('{"guidance": "Be brief."}')


def test_list_starts_with_the_legacy_workspace(client):
    body = client.get("/api/workspaces").get_json()
    assert body["active"] == "internships"
    assert [w["slug"] for w in body["workspaces"]] == ["internships"]
    assert body["workspaces"][0]["job_count"] == 0
    assert body["busy"] == []


def test_create_with_clone_copies_profile_and_guidance_but_never_jobs(client):
    _seed_internships()
    res = client.post("/api/workspaces", json={"name": "Part-Time", "clone_from": "internships"})
    assert res.status_code == 201
    body = res.get_json()
    assert body["workspace"]["slug"] == "part-time"
    assert sorted(body["workspace"]["copied"]) == ["guidance", "profile"]
    assert body["active"] == "internships"  # creating doesn't switch

    with context.use_workspace("part-time"):
        profile = db_ops.get_active_profile()
        assert profile["skills"] == ["nlp", "python"]
        assert db_ops.get_all_jobs() == []
    assert paths.guidance_path("part-time").read_text() == '{"guidance": "Be brief."}'
    assert not paths.jobs_config_path("part-time").exists()  # search not copied by default
    counts = {w["slug"]: w["job_count"] for w in body["workspaces"]}
    assert counts == {"internships": 1, "part-time": 0}


def test_create_can_copy_search_settings(client):
    _seed_internships()
    res = client.post("/api/workspaces", json={
        "name": "Copy", "clone_from": "internships",
        "copy": {"profile": False, "search": True, "guidance": False}})
    assert res.get_json()["workspace"]["copied"] == ["search"]
    assert "ml intern" in paths.jobs_config_path("copy").read_text()


def test_create_validates(client):
    assert client.post("/api/workspaces", json={"name": " "}).status_code == 400
    assert client.post("/api/workspaces", json={"name": "x", "clone_from": "nope"}).status_code == 400


def test_activate_switches_what_the_other_apis_return(client):
    _seed_internships()
    client.post("/api/workspaces", json={"name": "Part-Time"})
    assert client.get("/api/profile").get_json()["exists"] is True

    res = client.post("/api/workspaces/part-time/activate")
    assert res.status_code == 200 and res.get_json()["active"] == "part-time"
    assert client.get("/api/profile").get_json()["exists"] is False
    assert client.get("/api/config/load").get_json()["search_terms"] == []
    client.post("/api/config/save", json={"search_terms": ["part time data analyst"],
                                          "sites": ["indeed", "linkedin"]})

    client.post("/api/workspaces/internships/activate")
    assert client.get("/api/config/load").get_json()["search_terms"] == ["ml intern"]
    assert client.get("/api/profile").get_json()["skills"] == ["nlp", "python"]


def test_activate_is_refused_while_a_scrape_runs(client):
    client.post("/api/workspaces", json={"name": "Part-Time"})
    release = threading.Event()
    thread = context.spawn_in_workspace(lambda: release.wait(5), label="Find Jobs")
    try:
        res = client.post("/api/workspaces/part-time/activate")
        assert res.status_code == 409
        assert "Find Jobs" in res.get_json()["message"]
        assert client.get("/api/workspaces").get_json()["busy"][0]["label"] == "Find Jobs"
        # Re-activating the current workspace is harmless.
        assert client.post("/api/workspaces/internships/activate").status_code == 200
    finally:
        release.set()
        thread.join(5)
    assert client.post("/api/workspaces/part-time/activate").status_code == 200


def test_patch_renames_toggles_and_reorders(client):
    client.post("/api/workspaces", json={"name": "Part-Time"})
    body = client.patch("/api/workspaces/part-time",
                        json={"name": "Part-Time Local", "daily_search": True, "order": 1}).get_json()
    first = body["workspaces"][0]
    assert (first["slug"], first["name"], first["daily_search"]) == ("part-time", "Part-Time Local", True)
    assert client.patch("/api/workspaces/missing", json={"name": "x"}).status_code == 404
    assert client.patch("/api/workspaces/part-time", json={"name": ""}).status_code == 400


def test_delete_moves_to_trash_and_protects_legacy_and_active(client):
    client.post("/api/workspaces", json={"name": "Part-Time"})
    with context.use_workspace("part-time"):
        db_ops.add_job({"title": "x", "company": "y", "location": "z", "link": "https://e.com/x"})

    assert client.delete("/api/workspaces/internships").status_code == 400
    client.post("/api/workspaces/part-time/activate")
    assert client.delete("/api/workspaces/part-time").status_code == 400
    client.post("/api/workspaces/internships/activate")

    res = client.delete("/api/workspaces/part-time")
    assert res.status_code == 200
    trashed = res.get_json()["trashed_to"]
    assert trashed and (paths.trash_dir() / trashed.split("/")[-1] / "magnificiation.db").exists()
    assert [w["slug"] for w in res.get_json()["workspaces"]] == ["internships"]
    assert client.delete("/api/workspaces/part-time").status_code == 404


def test_help_lists_the_workspace_routes(client):
    routes = {r["path"] for r in client.get("/api/help").get_json()["routes"]}
    assert {"/api/workspaces", "/api/workspaces/<slug>", "/api/workspaces/<slug>/activate"} <= routes
