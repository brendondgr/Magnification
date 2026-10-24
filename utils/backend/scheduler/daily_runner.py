"""Once-per-day, LLM-gated driver for the scraping workflow.

Behaviour (see ``docs/plans/systemd-daily-search.md`` and
``docs/plans/workspaces-multi-profile.md``):

* Every workspace with ``daily_search`` on is searched, one after another in run
  ``order``, each inside its own workspace (database + search config).
* At most one real run per workspace per calendar day. Each workspace has its own
  stamp file (``workspaces.paths.daily_state_path``), which records the day as
  consumed once that workspace's run finishes — success *or* give-up — so a
  workspace that failed or was added mid-day still gets its run.
* On each invocation the runner re-checks the pipeline (LLM or decision model) up
  to ``max_attempts`` times, ``interval_seconds`` apart. The first time it is
  ready, every workspace still due today runs. If every attempt fails, it logs,
  stamps each due workspace ``llm_unavailable`` and skips until the next day.

``execute_full_scraping_workflow`` is imported lazily and ``time.sleep`` is
injectable so the unit tests stay offline and instant.
"""

from __future__ import annotations

import json
import time
from datetime import date, datetime
from pathlib import Path
from typing import Callable, List, Optional

from loguru import logger

from ..workspaces import context as workspace_context
from ..workspaces import registry as workspace_registry
from ..workspaces.paths import daily_state_path
from .llm_health import check_pipeline_ready

DEFAULT_MAX_ATTEMPTS = 6
DEFAULT_INTERVAL_SECONDS = 600  # 10 minutes → 6 attempts ≈ 1 hour


def get_state_path() -> Path:
    """Path of the current workspace's once-per-day stamp file."""
    return daily_state_path()


def _load_state(state_path: Path) -> dict:
    try:
        with open(state_path) as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def already_ran_today(today: date, state_path: Path) -> bool:
    """True if a run cycle (success or give-up) was already recorded for ``today``."""
    return _load_state(state_path).get("last_run_date") == today.isoformat()


def mark_ran_today(today: date, state_path: Path, status: str, attempts: int) -> None:
    """Record that ``today``'s single run cycle completed (with any outcome)."""
    state = _load_state(state_path)
    state.update(
        {
            "last_run_date": today.isoformat(),
            "last_status": status,
            "last_run_at": datetime.now().isoformat(timespec="seconds"),
            "attempts": attempts,
        }
    )
    state_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = state_path.with_suffix(state_path.suffix + ".tmp")
    with open(tmp, "w") as f:
        json.dump(state, f, indent=2)
    tmp.replace(state_path)  # atomic on the same filesystem


def daily_workspaces() -> List[str]:
    """Slugs of the workspaces whose daily search is on, in run order."""
    return [w["slug"] for w in workspace_registry.list_workspaces() if w["daily_search"]]


def _run_workspace(slug: str, today: date, state_path: Path, attempts: int) -> bool:
    """Run one workspace's scrape inside that workspace and stamp it. True on success."""
    from ..scrapers.scraping_service import execute_full_scraping_workflow

    with workspace_context.use_workspace(slug):
        try:
            result = execute_full_scraping_workflow(save_to_database=True)
        except Exception as e:  # pragma: no cover - defensive
            logger.error(f"[{slug}] Daily search workflow raised: {e}")
            mark_ran_today(today, state_path, "scrape_error", attempts)
            return False

    ok = bool(result.get("success"))
    mark_ran_today(today, state_path, "success" if ok else "scrape_failed", attempts)
    if ok:
        logger.info(
            f"[{slug}] Daily search complete: "
            f"found={result.get('jobs_found')} kept={result.get('jobs_kept')} "
            f"added={result.get('jobs_added')}."
        )
    else:
        logger.error(f"[{slug}] Daily search finished with errors: {result.get('errors')}")
    return ok


def run_daily_search(
    force: bool = False,
    check_only: bool = False,
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    interval_seconds: int = DEFAULT_INTERVAL_SECONDS,
    sleep_fn: Callable[[float], None] = time.sleep,
    today: Optional[date] = None,
    state_path: Optional[Path] = None,
    check_llm: Callable[[], bool] = check_pipeline_ready,
    workspace: Optional[str] = None,
) -> int:
    """Run (or skip) today's LLM-gated job search for each daily workspace. Returns an exit code.

    ``workspace`` runs just that workspace (whether or not its daily search is on). ``state_path``
    overrides the stamp file and is only valid when a single workspace runs (tests use it).

    Exit code 0 means the day is handled (ran, skipped, or gave up because the
    LLM never came up); non-zero means a workspace actually errored, worth
    surfacing in ``systemctl status``.
    """
    if today is None:
        today = date.today()

    if check_only:
        ready = check_llm()
        logger.info(f"LLM readiness check: {'ready' if ready else 'not ready'}")
        return 0 if ready else 1

    if workspace is not None:
        workspace_registry.require_workspace(workspace)
        slugs = [workspace]
    else:
        slugs = daily_workspaces()
    if state_path is not None and len(slugs) != 1:
        raise ValueError("state_path can only be given when a single workspace runs.")

    def stamp(slug: str) -> Path:
        return state_path if state_path is not None else daily_state_path(slug)

    due = [s for s in slugs if force or not already_ran_today(today, stamp(s))]
    if not due:
        logger.info(
            f"Daily search already handled for {today.isoformat()} "
            f"({', '.join(slugs) or 'no daily workspaces'}); skipping."
        )
        return 0

    for attempt in range(1, max_attempts + 1):
        if check_llm():
            logger.info(
                f"LLM reachable (attempt {attempt}/{max_attempts}); "
                f"starting daily search for {', '.join(due)}."
            )
            failed = [s for s in due if not _run_workspace(s, today, stamp(s), attempt)]
            return 1 if failed else 0

        if attempt < max_attempts:
            logger.info(
                f"LLM not reachable (attempt {attempt}/{max_attempts}); "
                f"retrying in {interval_seconds}s."
            )
            sleep_fn(interval_seconds)
        else:
            logger.warning(
                f"LLM not reachable after {max_attempts} attempts; "
                f"skipping today ({today.isoformat()})."
            )
            for slug in due:
                mark_ran_today(today, stamp(slug), "llm_unavailable", attempt)
            return 0

    return 0  # pragma: no cover - loop always returns
