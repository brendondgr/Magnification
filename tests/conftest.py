"""Suite-wide guards."""

import pytest

from utils.backend.decision import server as decision_server
from utils.backend.workspaces import root as workspace_root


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


@pytest.fixture(autouse=True)
def tmp_workspace_root(tmp_path_factory):
    """
    Point every workspace path (registry, per-workspace database, ``jobs_config.json``, Document
    Guidance, PDF cache, daily stamp) at a fresh temporary root, so no test can read or write the
    real ``data/`` or ``config/``. Tests that need the path ask for this fixture by name.
    """
    root = tmp_path_factory.mktemp("workspace_root")
    workspace_root.set_root_override(root)
    try:
        yield root
    finally:
        workspace_root.set_root_override(None)
