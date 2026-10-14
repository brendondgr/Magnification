"""
Job-fit verdicts from a decision model.

The question and state shape are the ones benchmarked in docs/plans/decision-models.md: a single
``noul`` question, "Should the candidate apply to this job?", whose P(yes) × 100 becomes the
0-100 ``llm_score`` the ranker already weighs. That probability beat a 5-level ``score``
question on every model (wider spread, better ordering) and, on d3-mini, ordered 100% of the
known-answer counterfactual pairs (term, seniority, field) correctly.
"""

import json
from typing import Any, Dict, List, Optional, Tuple

APPLY_QUESTION = {"apply": {"type": "noul", "instructions": "Should the candidate apply to this job?"}}
DESCRIPTION_CHARS = 4000


def _as_list(value: Any) -> List[Any]:
    if isinstance(value, list):
        return value
    if isinstance(value, str) and value.strip():
        try:
            parsed = json.loads(value)
            return parsed if isinstance(parsed, list) else []
        except ValueError:
            return []
    return []


def build_candidate(profile: Dict[str, Any]) -> Dict[str, Any]:
    """The candidate half of the state, from the active profile."""
    return {
        "summary": profile.get("interests_paragraph") or "",
        "skills": _as_list(profile.get("skills")),
        "target_titles": _as_list(profile.get("job_titles")),
        "goals": profile.get("llm_instructions") or "",
    }


def build_state(candidate: Dict[str, Any], job: Dict[str, Any]) -> Dict[str, Any]:
    # Candidate first: it is identical across jobs, so the server can reuse its cached prefix.
    return {"candidate": candidate,
            "job": {"title": job.get("title") or "",
                    "company": job.get("company") or "",
                    "description": (job.get("description") or "")[:DESCRIPTION_CHARS]}}


def verdict_from_answers(answers: Optional[Dict[str, Any]],
                         model_label: str = "decision model") -> Optional[Tuple[float, str]]:
    """``(score 0-100, rationale)`` from a ``/v1/systemone`` answer, or None when unusable."""
    p = ((answers or {}).get("apply") or {}).get("noul")
    if isinstance(p, bool) or not isinstance(p, (int, float)):
        return None
    score = round(max(0.0, min(1.0, float(p))) * 100, 1)
    return score, f"{model_label}: {score:.0f}% likely worth applying."
