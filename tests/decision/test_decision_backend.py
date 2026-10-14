"""
Decision backend: config round-trip, the /v1/systemone client, the server manager (reuse,
external, spawn via a fake binary, non-decision refusal) and the fit helpers. Offline.
"""

import os
import socket
import stat
import sys
from pathlib import Path

import pytest

from tests.decision import fake_systemone
from utils.backend.decision import config as dconfig
from utils.backend.decision import fit
from utils.backend.decision import server as dserver
from utils.backend.decision.client import DecisionClient, DecisionError


@pytest.fixture
def cfg_path(tmp_path, monkeypatch):
    path = tmp_path / "decision_config.json"
    monkeypatch.setattr(dconfig, "CONFIG_PATH", str(path))
    return path


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


# ---- config ----

def test_config_defaults_and_round_trip(cfg_path):
    cfg = dconfig.load_decision_config()
    assert cfg["port"] == 13375 and cfg["device"] == "gpu" and cfg["parallel"] == 1
    assert dconfig.save_decision_config({"model_path": " /m/d3.gguf ", "device": "CPU",
                                         "port": "14000", "parallel": 0, "bogus": 1})
    cfg = dconfig.load_decision_config()
    assert cfg["model_path"] == "/m/d3.gguf" and cfg["device"] == "cpu"
    assert cfg["port"] == 14000 and cfg["parallel"] == 1 and "bogus" not in cfg


def test_resolve_binary(tmp_path, monkeypatch):
    exe = tmp_path / "llama-server"
    exe.write_text("#!/bin/sh\n")
    exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    assert dconfig.resolve_binary({"server_binary": str(exe)}) == str(exe)
    assert dconfig.resolve_binary({"server_binary": str(tmp_path / "missing")}) is None
    monkeypatch.setenv(dconfig.BINARY_ENV, str(exe))
    assert dconfig.resolve_binary({"server_binary": ""}) == str(exe)


# ---- client ----

def test_client_decide_and_many():
    srv, url = fake_systemone.serve()
    try:
        c = DecisionClient(url, timeout=5)
        assert c.decide("Junior role", fit.APPLY_QUESTION)["apply"]["noul"] == 0.9
        seen = []
        out = c.decide_many(["Senior role", "Intern role"], fit.APPLY_QUESTION,
                            on_progress=lambda d, t: seen.append((d, t)))
        assert [a["apply"]["noul"] for a in out] == [0.1, 0.9]
        assert seen == [(1, 2), (2, 2)]
    finally:
        srv.shutdown()


def test_client_errors_become_none_in_batch():
    srv, url = fake_systemone.serve(decisions=False)
    try:
        c = DecisionClient(url, timeout=5)
        with pytest.raises(DecisionError, match="not a decision model"):
            c.decide("x", fit.APPLY_QUESTION)
        assert c.decide_many(["a", "b"], fit.APPLY_QUESTION) == [None, None]
    finally:
        srv.shutdown()


# ---- server manager ----

def _cfg(**over):
    cfg = dict(dconfig.DEFAULT_DECISION_CONFIG)
    cfg.update(over)
    return dconfig._normalize(cfg)


def test_manager_reuses_a_decision_server_on_the_port():
    srv, url = fake_systemone.serve()
    port = srv.server_address[1]
    try:
        m = dserver.DecisionServerManager()
        assert m.ensure_running(_cfg(port=port)) == url
        st = m.status(_cfg(port=port))
        assert st["running"] and st["decision_model"] is True and st["owned"] is False
        assert m.stop() is False  # never stops a server it did not start
    finally:
        srv.shutdown()


def test_manager_refuses_a_non_decision_server():
    srv, _ = fake_systemone.serve(decisions=False)
    try:
        with pytest.raises(dserver.DecisionUnavailable, match="not a decision model"):
            dserver.DecisionServerManager().ensure_running(_cfg(port=srv.server_address[1]))
    finally:
        srv.shutdown()


def test_manager_external_unreachable():
    m = dserver.DecisionServerManager()
    with pytest.raises(dserver.DecisionUnavailable, match="not reachable"):
        m.ensure_running(_cfg(base_url=f"http://127.0.0.1:{_free_port()}"))
    assert "not reachable" in m.last_error


def test_manager_missing_model_is_reported():
    with pytest.raises(dserver.DecisionUnavailable, match="no decision model configured"):
        dserver.DecisionServerManager().ensure_running(_cfg(port=_free_port(), model_path=""))


def test_manager_spawns_and_stops_a_fake_llama_server(tmp_path, monkeypatch):
    monkeypatch.setattr(dserver, "LOG_PATH", tmp_path / "decision-server.log")
    fake = tmp_path / "llama-server"
    script = Path(fake_systemone.__file__).resolve()
    fake.write_text(f"#!/bin/sh\nexec {sys.executable} {script} \"$@\"\n")
    fake.chmod(fake.stat().st_mode | stat.S_IEXEC)
    model = tmp_path / "d3.gguf"
    model.write_bytes(b"GGUF")
    port = _free_port()
    cfg = _cfg(port=port, model_path=str(model), server_binary=str(fake), startup_timeout=20)

    m = dserver.DecisionServerManager()
    try:
        url = m.ensure_running(cfg)
        assert url == f"http://127.0.0.1:{port}"
        st = m.status(cfg)
        assert st["owned"] and st["pid"] and st["running"]
        assert m.ensure_running(cfg) == url  # second call reuses the owned child
        assert DecisionClient(url).decide("x", fit.APPLY_QUESTION)["apply"]["noul"] == 0.9
    finally:
        assert m.stop() is True
    assert dserver.probe(f"http://127.0.0.1:{port}") is None


def test_command_flags_gpu_and_cpu():
    m = dserver.DecisionServerManager()
    gpu = m._command(_cfg(model_path="/m/vllm-d3-mini.gguf"), "llama-server")
    assert gpu[gpu.index("-ngl") + 1] == "99" and gpu[gpu.index("--alias") + 1] == "vllm-d3-mini"
    assert gpu[gpu.index("-ub") + 1] == "8192"
    cpu = m._command(_cfg(model_path="/m/x.gguf", device="cpu", threads=16), "llama-server")
    assert "--device" in cpu and cpu[cpu.index("-t") + 1] == "16" and cpu[cpu.index("-ngl") + 1] == "0"


# ---- fit helpers ----

def test_build_state_and_verdict():
    cand = fit.build_candidate({"interests_paragraph": "PhD, agents", "skills": '["Python"]',
                                "job_titles": ["ai engineer"], "llm_instructions": "Summer 2027"})
    assert cand == {"summary": "PhD, agents", "skills": ["Python"],
                    "target_titles": ["ai engineer"], "goals": "Summer 2027"}
    st = fit.build_state(cand, {"title": "T", "company": "C", "description": "d" * 5000})
    assert list(st) == ["candidate", "job"] and len(st["job"]["description"]) == fit.DESCRIPTION_CHARS
    assert fit.verdict_from_answers({"apply": {"noul": 0.873}}, "d3") == (87.3, "d3: 87% likely worth applying.")
    assert fit.verdict_from_answers({"apply": {"noul": True}}) is None
    assert fit.verdict_from_answers(None) is None
