"""
Load / save the decision-model server configuration.

Stored at ``config/decision_config.json`` (gitignored). A decision model (e.g. vLLM-SR's
d3-mini GGUF) answers typed questions with probabilities through llama.cpp's
``POST /v1/systemone`` endpoint, which needs llama.cpp build b11602 or newer. By default the app
launches and owns that server (``base_url`` blank); set ``base_url`` to use a server someone
else runs. See docs/plans/decision-models.md.
"""

import json
import os
import shutil
from typing import Any, Dict, Optional

from loguru import logger

from ..paths import get_project_root

# Shared root (same across the main checkout and every git worktree); see utils/backend/paths.py.
CONFIG_PATH = str(get_project_root() / "config" / "decision_config.json")

# Overrides the server binary when the config leaves it blank.
BINARY_ENV = "MAGNIFICATION_LLAMA_SERVER"

DEFAULT_DECISION_CONFIG: Dict[str, Any] = {
    # The GGUF decision model to serve (required for the managed server).
    "model_path": "",
    # llama-server binary; blank = $MAGNIFICATION_LLAMA_SERVER, then `llama-server` on PATH.
    "server_binary": "",
    # An already-running decision server ("http://host:port"); blank = the app manages one.
    "base_url": "",
    "host": "127.0.0.1",
    "port": 13375,
    "device": "gpu",            # "gpu" (offload all layers) or "cpu" (--device none)
    "ctx": 16384,
    # vllm-d3 reads the whole prompt in one ubatch, so this must exceed the longest prompt.
    "ubatch": 8192,
    # Prompt processing saturates the GPU at one slot; more slots only add queueing.
    "parallel": 1,
    "threads": 0,               # CPU threads for device=cpu; 0 = llama.cpp's default
    "env": {},                  # extra environment for the server process (e.g. AMD_VULKAN_ICD)
    "idle_shutdown_min": 15,    # stop an app-owned server after this much idle time; 0 = never
    "startup_timeout": 120,     # seconds to wait for the model to load
    "request_timeout": 300,
}

_ALLOWED_KEYS = tuple(DEFAULT_DECISION_CONFIG.keys())
_INT_KEYS = ("port", "ctx", "ubatch", "parallel", "threads", "idle_shutdown_min",
             "startup_timeout", "request_timeout")


def _normalize(config: Dict[str, Any]) -> Dict[str, Any]:
    for k in _INT_KEYS:
        try:
            config[k] = max(0, int(config.get(k)))
        except (TypeError, ValueError):
            config[k] = DEFAULT_DECISION_CONFIG[k]
    config["parallel"] = max(1, config["parallel"])
    config["device"] = "cpu" if str(config.get("device", "")).lower() == "cpu" else "gpu"
    if not isinstance(config.get("env"), dict):
        config["env"] = {}
    for k in ("model_path", "server_binary", "base_url", "host"):
        config[k] = str(config.get(k) or "").strip()
    config["host"] = config["host"] or DEFAULT_DECISION_CONFIG["host"]
    config["base_url"] = config["base_url"].rstrip("/")
    return config


def load_decision_config() -> Dict[str, Any]:
    """Return the saved decision config merged over defaults."""
    config = json.loads(json.dumps(DEFAULT_DECISION_CONFIG))
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r") as f:
                saved = json.load(f)
            if isinstance(saved, dict):
                config.update({k: saved[k] for k in _ALLOWED_KEYS if k in saved})
        except Exception as e:  # pragma: no cover - corrupt file fallback
            logger.error(f"Error loading decision config: {e}")
    return _normalize(config)


def save_decision_config(data: Dict[str, Any]) -> bool:
    """Persist the decision config (only known keys), merged over the current values."""
    try:
        config = load_decision_config()
        config.update({k: data[k] for k in _ALLOWED_KEYS if k in data})
        config = _normalize(config)
        os.makedirs(os.path.dirname(CONFIG_PATH), exist_ok=True)
        with open(CONFIG_PATH, "w") as f:
            json.dump(config, f, indent=4)
        return True
    except Exception as e:
        logger.error(f"Error saving decision config: {e}")
        return False


def resolve_binary(config: Dict[str, Any]) -> Optional[str]:
    """The llama-server binary to launch, or None when none can be found."""
    candidate = config.get("server_binary") or os.environ.get(BINARY_ENV) or "llama-server"
    if os.path.sep in candidate:
        return candidate if os.path.isfile(candidate) and os.access(candidate, os.X_OK) else None
    return shutil.which(candidate)
