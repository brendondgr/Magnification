"""
Which workspace the running code is acting on.

The registry's ``active`` workspace is the process-wide default (what the web UI shows). Code that
must act on a specific workspace regardless of the active one — the daily scheduler looping over
workspaces, or a background thread started before the user switched — sets a context variable with
:func:`use_workspace`, which :func:`current_workspace` prefers.

:func:`spawn_in_workspace` is the way to start a background thread: the thread keeps the
workspace it was started from, and it is listed in :func:`busy_tasks` while it runs so a switch can
be refused until it finishes.
"""

import itertools
import threading
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime
from typing import Any, Callable, Dict, Iterator, List, Optional

from . import registry

_current: ContextVar[Optional[str]] = ContextVar("magnification_workspace", default=None)

_busy_lock = threading.Lock()
_busy: Dict[int, Dict[str, Any]] = {}
_ids = itertools.count(1)


def current_workspace() -> str:
    """The workspace pinned in this context, else the registry's active one."""
    return _current.get() or registry.active_slug()


@contextmanager
def use_workspace(slug: str) -> Iterator[str]:
    """Act on ``slug`` inside the block, whatever the active workspace is."""
    registry.require_workspace(slug)
    token = _current.set(slug)
    try:
        yield slug
    finally:
        _current.reset(token)


def busy_tasks() -> List[Dict[str, Any]]:
    """Background tasks started with :func:`spawn_in_workspace` that are still running."""
    with _busy_lock:
        return [dict(t) for t in _busy.values()]


def spawn_in_workspace(target: Callable[..., Any], args: tuple = (), kwargs: Optional[dict] = None,
                       *, label: str, daemon: bool = True,
                       name: Optional[str] = None) -> threading.Thread:
    """Start ``target`` on a thread pinned to the current workspace, tracked as ``label``."""
    slug = current_workspace()
    task_id = next(_ids)
    with _busy_lock:
        _busy[task_id] = {"label": label, "workspace": slug,
                          "started_at": datetime.now().isoformat(timespec="seconds")}

    def run() -> None:
        token = _current.set(slug)
        try:
            target(*args, **(kwargs or {}))
        finally:
            _current.reset(token)
            with _busy_lock:
                _busy.pop(task_id, None)

    thread = threading.Thread(target=run, daemon=daemon, name=name)
    try:
        thread.start()
    except Exception:
        with _busy_lock:
            _busy.pop(task_id, None)
        raise
    return thread
