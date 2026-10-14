"""LLM reachability probe for the scheduled daily job search.

"Is the LLM running?" is answered by whether the configured OpenAI-compatible
endpoint responds to ``GET {base_url}/models``. ``base_url`` is read from
``config/llm_endpoint_config.json`` (see ``utils/backend/llm/config.py``), so
this automatically follows whatever endpoint the app is configured to use
(currently ``http://localhost:9090/v1``, served by ``llamacpp-router.service``).
"""

from __future__ import annotations

import os

import requests
from loguru import logger

from ..llm.config import load_llm_endpoint_config

# A boot-time reachability probe should be snappy, not the full inference timeout.
_MAX_PROBE_TIMEOUT = 10.0


def _models_url(base_url: str) -> str:
    return base_url.rstrip("/") + "/models"


def check_pipeline_ready(timeout: float | None = None) -> bool:
    """
    Gate for the daily search. In decision-model mode the pipeline makes no LLM calls, so it only
    needs a configured decision model (the app starts its server on demand); in LLM mode the LLM
    endpoint must answer.
    """
    from ..decision.config import load_decision_config
    from ..recommend.runtime_config import get_runtime_config, uses_llm

    if uses_llm(get_runtime_config()):
        return check_llm_ready(timeout)
    cfg = load_decision_config()
    ready = bool(cfg["base_url"] or (cfg["model_path"] and os.path.isfile(cfg["model_path"])))
    if not ready:
        logger.warning("Decision-model mode but no decision model is configured; not running.")
    return ready


def check_llm_ready(timeout: float | None = None) -> bool:
    """Return True if the configured LLM endpoint answers ``GET /models`` with HTTP 2xx.

    Any connection error, timeout, missing ``base_url``, or non-2xx response is
    treated as "the LLM is not running" (returns False) rather than raising.
    """
    config = load_llm_endpoint_config()
    base_url = str(config.get("base_url") or "").strip()
    if not base_url:
        logger.warning("LLM endpoint base_url is not configured; treating LLM as unavailable.")
        return False

    if timeout is None:
        try:
            timeout = float(config.get("timeout", _MAX_PROBE_TIMEOUT))
        except (TypeError, ValueError):
            timeout = _MAX_PROBE_TIMEOUT
        timeout = min(timeout, _MAX_PROBE_TIMEOUT)

    url = _models_url(base_url)
    headers = {}
    api_key = str(config.get("api_key") or "").strip()
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    try:
        resp = requests.get(url, headers=headers, timeout=timeout)
    except requests.RequestException as e:
        logger.info(f"LLM not reachable at {url}: {e}")
        return False

    if resp.ok:
        return True
    logger.info(f"LLM endpoint {url} returned HTTP {resp.status_code}; treating as unavailable.")
    return False
