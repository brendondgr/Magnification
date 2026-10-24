"""
The root directory every workspace path hangs off.

Normally this is the shared project root from :func:`utils.backend.paths.get_project_root` (the
main checkout, whichever worktree the code runs from). Tests point it at a temporary directory with
:func:`set_root_override`, and a throwaway preview server can do the same with the
``MAGNIFICATION_WORKSPACE_ROOT`` environment variable, so neither can read or write the real
``data/`` and ``config/`` workspace files. (The machine-level configs — LLM endpoint, decision model,
runtime — always come from the real root.)
"""

import os
from pathlib import Path
from typing import Optional, Union

from ..paths import get_project_root

ROOT_ENV = "MAGNIFICATION_WORKSPACE_ROOT"
_ROOT_OVERRIDE: Optional[Path] = None


def project_root() -> Path:
    """Root for the workspace registry and every per-workspace file."""
    if _ROOT_OVERRIDE is not None:
        return _ROOT_OVERRIDE
    env = os.environ.get(ROOT_ENV)
    return Path(env).expanduser().resolve() if env else get_project_root()


def set_root_override(path: Optional[Union[str, Path]]) -> None:
    """Point every workspace path at ``path`` (``None`` restores the real root). For tests."""
    global _ROOT_OVERRIDE
    _ROOT_OVERRIDE = Path(path) if path is not None else None
