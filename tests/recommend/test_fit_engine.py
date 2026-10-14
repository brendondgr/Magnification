"""
Fit-engine dispatch: decision model by default, the LLM behind the switch, fallback between them,
and engine-aware gap-fill via ``fit_source``. Fake engines / fake server — no network, no DB.
"""

from tests.decision import fake_systemone
from utils.backend.decision.server import DecisionUnavailable
from utils.backend.recommend import decision_rerank as dr
from utils.backend.recommend import runtime_config, service

JOBS = [{"id": 1, "title": "AI Engineer Intern", "description": "agents"},
        {"id": 2, "title": "Senior Staff Engineer", "description": "10+ years"}]
PROFILE = {"interests_paragraph": "PhD student in agentic AI", "skills": ["Python"]}


def _runtime(**over):
    rt = {"llm_workers": 2, "fit_engine": "decision", "fit_fallback": True}
    rt.update(over)
    return rt


def _fake_llm(monkeypatch, score=70, enabled=True):
    calls = []

    class FakeClient:
        def chat_many(self, message_lists, **kw):
            calls.append(len(message_lists))
            return [{"score": score, "rationale": "llm says so"} for _ in message_lists]

    monkeypatch.setattr(service, "load_llm_endpoint_config",
                        lambda: {"enabled": enabled, "base_url": "x"})
    monkeypatch.setattr(service.OpenAIClient, "from_config",
                        classmethod(lambda cls, cfg=None, **kw: FakeClient()))
    return calls


def _fake_decision(monkeypatch, score=88.0, fail=False):
    calls = []

    def fake(jobs, analyses, profile, indices, on_progress=None):
        calls.append(list(indices))
        if fail:
            raise DecisionUnavailable("server down")
        for i in indices:
            analyses[i].update(llm_score=score, llm_rationale="d3", fit_source="decision",
                               _fit_fresh=True)
        return len(indices)

    monkeypatch.setattr(service, "decision_rerank", fake)
    return calls


def test_defaults_make_the_decision_model_primary():
    d = runtime_config.DEFAULT_RUNTIME_CONFIG
    assert d["fit_engine"] == "decision" and d["fit_fallback"] is True


def test_gapfill_is_engine_aware():
    analyses = [{"llm_score": 60.0},                             # legacy NULL source = llm
                {"llm_score": 80.0, "fit_source": "decision"},
                {}]
    assert service._select_llm_indices(analyses, {}, engine="llm") == [1, 2]
    assert service._select_llm_indices(analyses, {}, engine="decision") == [0, 2]


def test_decision_primary_scores_and_skips_llm(monkeypatch):
    llm_calls = _fake_llm(monkeypatch)
    d_calls = _fake_decision(monkeypatch)
    analyses = [{}, {}]
    assert service._fit_rerank(JOBS, analyses, PROFILE, _runtime()) == 2
    assert d_calls == [[0, 1]] and llm_calls == []
    assert all(a["fit_source"] == "decision" and a["llm_score"] == 88.0 for a in analyses)
    assert not any("_fit_fresh" in a for a in analyses)


def test_decision_down_falls_back_to_llm(monkeypatch):
    llm_calls = _fake_llm(monkeypatch, score=65)
    _fake_decision(monkeypatch, fail=True)
    events = []
    analyses = [{}, {}]
    assert service._fit_rerank(JOBS, analyses, PROFILE, _runtime(), progress_callback=events.append) == 2
    assert llm_calls == [2]
    assert all(a["fit_source"] == "llm" and a["llm_score"] == 65.0 for a in analyses)
    messages = [e["details"]["message"] for e in events]
    assert any("unavailable" in m for m in messages) and any("falling back to the LLM" in m for m in messages)


def test_no_fallback_when_disabled(monkeypatch):
    llm_calls = _fake_llm(monkeypatch)
    _fake_decision(monkeypatch, fail=True)
    analyses = [{}, {}]
    assert service._fit_rerank(JOBS, analyses, PROFILE, _runtime(fit_fallback=False)) == 0
    assert llm_calls == [] and all("llm_score" not in a for a in analyses)


def test_llm_primary_disabled_falls_back_to_decision(monkeypatch):
    _fake_llm(monkeypatch, enabled=False)
    d_calls = _fake_decision(monkeypatch, score=40.0)
    analyses = [{}, {}]
    assert service._fit_rerank(JOBS, analyses, PROFILE, _runtime(fit_engine="llm")) == 2
    assert d_calls == [[0, 1]] and all(a["fit_source"] == "decision" for a in analyses)


def test_fallback_gapfill_keeps_existing_backup_verdicts(monkeypatch):
    llm_calls = _fake_llm(monkeypatch)
    _fake_decision(monkeypatch, fail=True)
    analyses = [{"llm_score": 50.0, "fit_source": "llm"}, {}]   # job 0 already has an LLM verdict
    assert service._fit_rerank(JOBS, analyses, PROFILE, _runtime()) == 1
    assert llm_calls == [1] and analyses[0]["llm_score"] == 50.0


def test_legacy_runtime_without_engine_keys_is_llm_only(monkeypatch):
    llm_calls = _fake_llm(monkeypatch)
    d_calls = _fake_decision(monkeypatch)
    analyses = [{}, {}]
    assert service._fit_rerank(JOBS, analyses, PROFILE, {"llm_workers": 2}) == 2
    assert llm_calls == [2] and d_calls == []


def test_decision_rerank_against_a_fake_server(monkeypatch):
    srv, url = fake_systemone.serve()
    try:
        monkeypatch.setattr(dr.manager, "ensure_running", lambda cfg=None: url)
        monkeypatch.setattr(dr, "load_decision_config", lambda: {
            "model_path": "/m/vllm-d3-mini-Q4_K_M.gguf", "base_url": "", "parallel": 1,
            "request_timeout": 5})
        seen = []
        analyses = [{}, {}]
        n = dr.decision_rerank(JOBS, analyses, PROFILE, [0, 1],
                               on_progress=lambda d, t: seen.append(d))
        assert n == 2 and seen == [1, 2]
        assert analyses[0]["llm_score"] == 90.0 and analyses[1]["llm_score"] == 10.0  # "Senior" → 0.1
        assert analyses[0]["llm_rationale"].startswith("Decision model (vllm-d3-mini-Q4_K_M): 90%")
        assert analyses[0]["fit_source"] == "decision"
    finally:
        srv.shutdown()
