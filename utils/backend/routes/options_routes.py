"""
Options API: configure the OpenAI-compatible LLM endpoint, the decision-model server (the
default fit engine) and the runtime knobs (parallelism + analysis toggles + fit engine + score
weights). Backs the Options panel's three tabs.
"""

import time

from flask import Blueprint, request, jsonify
from loguru import logger

from utils.backend.llm.config import (
    load_llm_endpoint_config,
    save_llm_endpoint_config,
)
from utils.backend.llm.client import OpenAIClient, LLMConfigError
from utils.backend.recommend.runtime_config import (
    get_runtime_config,
    save_runtime_config,
)
from utils.backend.decision.client import DecisionClient, DecisionError
from utils.backend.decision.config import load_decision_config, save_decision_config
from utils.backend.decision.fit import APPLY_QUESTION, verdict_from_answers
from utils.backend.decision.server import DecisionUnavailable, manager as decision_manager

options_bp = Blueprint("options_bp", __name__)


# ---- LLM endpoint config (tab 1) -------------------------------------

@options_bp.route("/api/options/llm", methods=["GET"])
def get_llm_options():
    return jsonify(load_llm_endpoint_config())


@options_bp.route("/api/options/llm", methods=["POST"])
def save_llm_options():
    data = request.json or {}
    if save_llm_endpoint_config(data):
        return jsonify({"success": True, "config": load_llm_endpoint_config()})
    return jsonify({"success": False, "message": "Failed to save LLM config"}), 500


@options_bp.route("/api/options/llm/test", methods=["POST"])
def test_llm_options():
    """
    Test connectivity. Uses the posted config if provided (so the user can test
    before saving), otherwise the saved config. Ignores the enabled flag for tests.
    """
    data = request.json or {}
    config = load_llm_endpoint_config()
    config.update({k: v for k, v in data.items() if k in config})
    try:
        client = OpenAIClient.from_config(config, require_enabled=False)
    except LLMConfigError as e:
        return jsonify({"ok": False, "error": str(e)}), 400
    result = client.test_connection()
    status = 200 if result.get("ok") else 502
    return jsonify(result), status


# ---- Runtime knobs (tab 2) -------------------------------------------

@options_bp.route("/api/options/runtime", methods=["GET"])
def get_runtime_options():
    return jsonify(get_runtime_config())


@options_bp.route("/api/options/runtime", methods=["POST"])
def save_runtime_options():
    data = request.json or {}
    if save_runtime_config(data):
        return jsonify({"success": True, "config": get_runtime_config()})
    return jsonify({"success": False, "message": "Failed to save runtime config"}), 500


# ---- Decision model server (tab 3) -----------------------------------

@options_bp.route("/api/options/decision", methods=["GET"])
def get_decision_options():
    return jsonify(load_decision_config())


@options_bp.route("/api/options/decision", methods=["POST"])
def save_decision_options():
    data = request.json or {}
    if save_decision_config(data):
        return jsonify({"success": True, "config": load_decision_config()})
    return jsonify({"success": False, "message": "Failed to save decision config"}), 500


@options_bp.route("/api/options/decision/status", methods=["GET"])
def decision_status():
    return jsonify(decision_manager.status())


@options_bp.route("/api/options/decision/start", methods=["POST"])
def decision_start():
    """Start (or adopt) the decision server now instead of on first use. Blocks while it loads."""
    try:
        decision_manager.ensure_running()
    except DecisionUnavailable as e:
        return jsonify({"ok": False, "error": str(e), "status": decision_manager.status()}), 502
    return jsonify({"ok": True, "status": decision_manager.status()})


@options_bp.route("/api/options/decision/stop", methods=["POST"])
def decision_stop():
    stopped = decision_manager.stop()
    return jsonify({"ok": True, "stopped": stopped, "status": decision_manager.status()})


@options_bp.route("/api/options/decision/test", methods=["POST"])
def decision_test():
    """
    End-to-end check: start the server if needed (using the posted config merged over the saved
    one, so the user can test before saving) and score one sample job.
    """
    data = request.json or {}
    config = load_decision_config()
    config.update({k: v for k, v in data.items() if k in config})
    try:
        url = decision_manager.ensure_running(config)
        t0 = time.perf_counter()
        answers = DecisionClient(url, timeout=config["request_timeout"]).decide(
            {"candidate": {"summary": "PhD student in machine learning seeking a summer internship"},
             "job": {"title": "Machine Learning Research Intern (Summer)",
                     "description": "Build and evaluate ML models with Python and PyTorch."}},
            APPLY_QUESTION)
        latency_ms = round((time.perf_counter() - t0) * 1000)
    except (DecisionUnavailable, DecisionError) as e:
        return jsonify({"ok": False, "error": str(e)}), 502
    verdict = verdict_from_answers(answers)
    if verdict is None:
        return jsonify({"ok": False, "error": "server answered without a usable probability"}), 502
    status = decision_manager.status(config)
    return jsonify({"ok": True, "latency_ms": latency_ms, "score": verdict[0],
                    "model": status.get("model")})
