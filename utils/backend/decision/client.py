"""
A thin client for llama.cpp's ``POST /v1/systemone`` decision API (TypeSafe-compatible).

One request carries a ``state`` (text or JSON) and named questions; each answer is a
probability distribution, not generated text — so there is nothing to parse or repair.
Question types: ``noul`` (yes/no → P(true)), ``choice`` and ``score``.
"""

from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Dict, List, Optional

import requests
from loguru import logger


class DecisionError(RuntimeError):
    """Raised when the decision server rejects a request or cannot be reached."""


class DecisionClient:
    def __init__(self, base_url: str, timeout: float = 300.0):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def decide(self, state: Any, questions: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
        """Answer ``questions`` about ``state``; returns the ``answers`` mapping."""
        try:
            resp = requests.post(f"{self.base_url}/v1/systemone",
                                 json={"state": state, "questions": questions},
                                 timeout=self.timeout)
        except requests.RequestException as e:
            raise DecisionError(f"decision server unreachable: {e}") from e
        if resp.status_code == 501:
            raise DecisionError("the loaded model is not a decision model (HTTP 501)")
        if resp.status_code != 200:
            raise DecisionError(f"HTTP {resp.status_code}: {resp.text[:300]}")
        answers = (resp.json() or {}).get("answers")
        if not isinstance(answers, dict):
            raise DecisionError("response has no answers")
        return answers

    def decide_many(self, states: List[Any], questions: Dict[str, Dict[str, Any]],
                    max_workers: int = 1,
                    on_progress: Optional[Callable[[int, int], None]] = None
                    ) -> List[Optional[Dict[str, Any]]]:
        """
        ``decide`` over many states, preserving order. A failed item yields ``None`` (logged) so
        one bad job never sinks the batch. ``on_progress(done, total)`` fires after each item.
        """
        total = len(states)
        results: List[Optional[Dict[str, Any]]] = [None] * total
        done = 0

        def one(i: int):
            try:
                return i, self.decide(states[i], questions)
            except Exception as e:
                logger.warning(f"decision item {i} failed: {e}")
                return i, None

        with ThreadPoolExecutor(max_workers=max(1, max_workers)) as ex:
            for i, answers in ex.map(one, range(total)):
                results[i] = answers
                done += 1
                if on_progress:
                    try:
                        on_progress(done, total)
                    except Exception:  # pragma: no cover - progress is best-effort
                        pass
        return results
