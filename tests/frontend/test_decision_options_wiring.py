"""
Static wiring of the decision-model UI in the served page: the Options tab, the Runtime fit-engine
switch + fallback toggle, the endpoints they call, and the engine-labelled fit bar.
"""

from pathlib import Path

import pytest

INDEX = Path(__file__).resolve().parents[2] / "utils" / "frontend" / "templates" / "index.html"


@pytest.fixture(scope="module")
def html():
    return INDEX.read_text()


def test_decision_tab_is_the_default_and_wired(html):
    assert "optionsTab:'decision'" in html
    assert 'onclick="{{ setOptTabDecision }}"' in html
    assert "optTabDecision:s.optionsTab==='decision'&&!s.optLoading" in html
    for binding in ("decModelPath", "decBinary", "decBaseUrl", "decPort", "decIdle",
                    "setDecGpu", "setDecCpu", "testDecision", "toggleDecisionServer",
                    "saveDecisionOptions", "decStatusTitle", "decTestText"):
        assert "{{ " + binding + " }}" in html, binding


def test_decision_endpoints_are_called(html):
    for url in ("'/api/options/decision'", "'/api/options/decision/status'",
                "'/api/options/decision/test'", "'/api/options/decision/start'",
                "'/api/options/decision/stop'"):
        assert url in html, url


def test_runtime_fit_engine_switch_and_fallback(html):
    assert 'onclick="{{ setFitDecision }}"' in html and 'onclick="{{ setFitLlm }}"' in html
    assert 'aria-pressed="{{ fitDecisionPressed }}"' in html
    assert 'onclick="{{ toggleRtFallback }}"' in html
    assert "fit_engine:'decision',fit_fallback:true" in html


def test_fit_bar_is_labelled_by_engine(html):
    assert "an.fit_source==='decision'?'Decision fit':'LLM fit'" in html
