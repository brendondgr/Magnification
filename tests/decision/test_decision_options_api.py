"""
Options API for the decision-model server. The config file is redirected to a temp path (the
real config/decision_config.json is never read or written) and the server is faked.
"""

import pytest

from app import application
from tests.decision import fake_systemone
from utils.backend.decision import config as dconfig
from utils.backend.routes import options_routes


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(dconfig, "CONFIG_PATH", str(tmp_path / "decision_config.json"))
    application.config["TESTING"] = True
    with application.test_client() as c:
        yield c


def test_decision_config_round_trip(client):
    assert client.get("/api/options/decision").get_json()["port"] == 13375
    r = client.post("/api/options/decision", json={"model_path": "/m/d3.gguf", "device": "cpu"})
    assert r.get_json()["success"] is True
    cfg = client.get("/api/options/decision").get_json()
    assert cfg["model_path"] == "/m/d3.gguf" and cfg["device"] == "cpu"


def test_status_and_stop_without_a_server(client):
    st = client.get("/api/options/decision/status").get_json()
    assert {"running", "owned", "base_url", "managed", "error"} <= set(st)
    assert client.post("/api/options/decision/stop").get_json()["stopped"] is False


def test_start_reports_unavailable(client):
    # tests/conftest.py makes the process-wide manager unavailable
    r = client.post("/api/options/decision/start")
    assert r.status_code == 502 and "disabled in tests" in r.get_json()["error"]


def test_test_endpoint_scores_a_sample(client, monkeypatch):
    srv, url = fake_systemone.serve()
    try:
        monkeypatch.setattr(options_routes.decision_manager, "ensure_running", lambda cfg=None: url)
        r = client.post("/api/options/decision/test", json={})
        body = r.get_json()
        assert r.status_code == 200 and body["ok"] is True and body["score"] == 90.0
        assert body["latency_ms"] >= 0
    finally:
        srv.shutdown()


def test_test_endpoint_failure(client):
    r = client.post("/api/options/decision/test", json={})
    assert r.status_code == 502 and r.get_json()["ok"] is False
