"""
Fit verdicts from the local decision model — the decision-engine counterpart of
``service._llm_rerank``. Writes ``llm_score`` (0-100), a one-line ``llm_rationale`` and
``fit_source = "decision"`` onto the given analyses, in place.
"""

import os
from typing import Any, Callable, Dict, List, Optional

from utils.backend.decision.client import DecisionClient
from utils.backend.decision.config import load_decision_config
from utils.backend.decision.fit import APPLY_QUESTION, build_candidate, build_state, verdict_from_answers
from utils.backend.decision.server import manager

SOURCE = "decision"


def decision_rerank(jobs: List[Dict[str, Any]], analyses: List[Dict[str, Any]],
                    profile: Dict[str, Any], indices: List[int],
                    on_progress: Optional[Callable[[int, int], None]] = None) -> int:
    """
    Score ``jobs[i]`` for each ``i`` in ``indices``; returns how many verdicts were written.
    Raises ``DecisionUnavailable`` when the server cannot be started or reached. Each written
    analysis is tagged ``_fit_fresh`` so the caller can tell refreshed jobs from failed ones.
    """
    if not indices:
        return 0
    cfg = load_decision_config()
    url = manager.ensure_running(cfg)
    client = DecisionClient(url, timeout=cfg["request_timeout"])
    label = "Decision model"
    if cfg["model_path"] and not cfg["base_url"]:
        label += f" ({os.path.splitext(os.path.basename(cfg['model_path']))[0]})"

    candidate = build_candidate(profile)
    states = [build_state(candidate, jobs[i]) for i in indices]

    def progress(done: int, total: int) -> None:
        manager.touch()  # a long batch must not be idled out mid-run
        if on_progress:
            on_progress(done, total)

    answers = client.decide_many(states, APPLY_QUESTION, max_workers=cfg["parallel"],
                                 on_progress=progress)
    written = 0
    for idx, ans in zip(indices, answers):
        verdict = verdict_from_answers(ans, label)
        if verdict is None:
            continue
        analyses[idx]["llm_score"], analyses[idx]["llm_rationale"] = verdict
        analyses[idx]["fit_source"] = SOURCE
        analyses[idx]["_fit_fresh"] = True
        written += 1
    return written
