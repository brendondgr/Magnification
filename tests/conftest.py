"""Suite-wide guards."""

import pytest

from utils.backend.decision import server as decision_server


@pytest.fixture(autouse=True)
def _no_real_decision_server(monkeypatch):
    """
    Never launch the real decision-model server from a test. ``config/decision_config.json`` is
    shared by every worktree, so a test that runs ``analyze_jobs`` with the real runtime config
    would otherwise start a multi-GB llama-server. The process-wide manager reports itself
    unavailable instead (engines then fall back); tests that exercise the manager build their
    own ``DecisionServerManager``.
    """
    def unavailable(*_a, **_k):
        raise decision_server.DecisionUnavailable("decision server disabled in tests")

    monkeypatch.setattr(decision_server.manager, "ensure_running", unavailable)
