"""
Lifecycle of the decision-model server (a dedicated ``llama-server`` for the app).

``manager.ensure_running()`` returns a base URL that answers ``/v1/systemone``:

* ``base_url`` configured → that external server is used as-is (never started or stopped here).
* otherwise, a decision server already listening on the configured port is **reused** — another
  app process (gunicorn worker, the dev reloader's previous child) may have started it;
* otherwise this process spawns ``llama-server`` with the configured model and waits for it.

Only a server this process spawned is stopped — after ``idle_shutdown_min`` without use, on
``stop()``, or at interpreter exit. Under systemd the unit's cgroup takes it down with the app.
"""

import atexit
import os
import subprocess
import threading
import time
from collections import deque
from typing import Any, Dict, Optional

import requests
from loguru import logger

from ..paths import get_project_root
from .config import load_decision_config, resolve_binary

LOG_PATH = get_project_root() / "logs" / "decision-server.log"


class DecisionUnavailable(RuntimeError):
    """The decision server is not configured, failed to start, or is unreachable."""


def _url(config: Dict[str, Any]) -> str:
    return config["base_url"] or f"http://{config['host']}:{config['port']}"


def probe(url: str, timeout: float = 3.0) -> Optional[Dict[str, Any]]:
    """
    ``None`` when nothing healthy answers at ``url``; otherwise ``{"model", "decisions"}`` where
    ``decisions`` is True/False from the server's ``architecture.output_modalities`` metadata, or
    None when the server does not report it (older builds).
    """
    try:
        if requests.get(f"{url}/health", timeout=timeout).status_code != 200:
            return None
    except requests.RequestException:
        return None
    info: Dict[str, Any] = {"model": None, "decisions": None}
    try:
        body = requests.get(f"{url}/v1/models", timeout=timeout).json()
        entries = (body.get("data") or []) + (body.get("models") or [])
        for m in entries:
            info["model"] = info["model"] or m.get("id") or m.get("name")
            mods = (m.get("architecture") or {}).get("output_modalities")
            if isinstance(mods, list):
                info["decisions"] = "decisions" in mods
                break
    except Exception:
        pass
    return info


class DecisionServerManager:
    def __init__(self):
        self._lock = threading.RLock()
        self._proc: Optional[subprocess.Popen] = None
        self._proc_url: Optional[str] = None
        self._log = None
        self._last_used = 0.0
        self._idle_thread: Optional[threading.Thread] = None
        self.last_error: Optional[str] = None

    # ---- public API -------------------------------------------------

    def ensure_running(self, config: Optional[Dict[str, Any]] = None) -> str:
        """Return a base URL serving ``/v1/systemone``, starting the server if needed."""
        config = config or load_decision_config()
        url = _url(config)
        with self._lock:
            self.touch()
            if self._owns_running(url):
                return url
            info = probe(url)
            if info is not None:
                if info["decisions"] is False:
                    self._fail(f"{url} is serving {info['model'] or 'a model'} that is not a "
                               f"decision model — free port {config['port']} or set base_url")
                self.last_error = None
                return url
            if config["base_url"]:
                self._fail(f"decision server at {url} is not reachable")
            self._spawn(config, url)
            return url

    def stop(self) -> bool:
        """Stop the server this process started. Returns False when it owns none."""
        with self._lock:
            proc, self._proc, self._proc_url = self._proc, None, None
            if proc is None:
                return False
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=5)
            if self._log:
                self._log.close()
                self._log = None
            logger.info("decision server stopped")
            return True

    def touch(self) -> None:
        """Mark the server as in use (defers idle shutdown)."""
        self._last_used = time.monotonic()

    def status(self, config: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        config = config or load_decision_config()
        url = _url(config)
        info = probe(url)
        with self._lock:
            owned = self._owns_running(url)
            pid = self._proc.pid if owned else None
        return {
            "running": info is not None,
            "decision_model": None if info is None else info["decisions"],
            "model": None if info is None else info["model"],
            "owned": owned,
            "pid": pid,
            "base_url": url,
            "managed": not config["base_url"],
            "model_path": config["model_path"],
            "binary": resolve_binary(config),
            "error": self.last_error,
        }

    # ---- internals --------------------------------------------------

    def _fail(self, message: str):
        self.last_error = message
        raise DecisionUnavailable(message)

    def _owns_running(self, url: str) -> bool:
        return self._proc is not None and self._proc.poll() is None and self._proc_url == url

    def _command(self, config: Dict[str, Any], binary: str) -> list:
        cmd = [binary, "-m", config["model_path"], "--host", config["host"],
               "--port", str(config["port"]), "-c", str(config["ctx"]),
               "-b", str(config["ubatch"]), "-ub", str(config["ubatch"]),
               "-np", str(config["parallel"]),
               "--alias", os.path.splitext(os.path.basename(config["model_path"]))[0]]
        if config["device"] == "cpu":
            cmd += ["--device", "none", "-ngl", "0"]
            if config["threads"]:
                cmd += ["-t", str(config["threads"])]
        else:
            cmd += ["-ngl", "99"]
        return cmd

    def _spawn(self, config: Dict[str, Any], url: str) -> None:
        if not config["model_path"]:
            self._fail("no decision model configured (Options → Decision Model → model path)")
        if not os.path.isfile(config["model_path"]):
            self._fail(f"decision model not found: {config['model_path']}")
        binary = resolve_binary(config)
        if not binary:
            self._fail("llama-server not found (set the server binary path; needs llama.cpp "
                       "b11602+ for vllm-d3 models)")
        self.stop()  # a dead or mis-addressed previous child
        LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        self._log = open(LOG_PATH, "ab")
        env = dict(os.environ, **{str(k): str(v) for k, v in config["env"].items()})
        cmd = self._command(config, binary)
        logger.info(f"starting decision server: {' '.join(cmd)}")
        self._proc = subprocess.Popen(cmd, stdout=self._log, stderr=subprocess.STDOUT,
                                      stdin=subprocess.DEVNULL, env=env)
        self._proc_url = url

        deadline = time.monotonic() + max(5, config["startup_timeout"])
        while time.monotonic() < deadline:
            if self._proc.poll() is not None:
                tail = self._log_tail()
                self.stop()
                self._fail(f"decision server exited during startup: {tail}")
            info = probe(url, timeout=2.0)
            if info is not None:
                if info["decisions"] is False:
                    self.stop()
                    self._fail(f"{config['model_path']} loaded but is not a decision model "
                               f"(llama.cpp b11602+ is needed for vllm-d3)")
                self.last_error = None
                self.touch()
                self._start_idle_watch(config)
                logger.info(f"decision server ready at {url} (pid {self._proc.pid})")
                return
            time.sleep(0.5)
        self.stop()
        self._fail(f"decision server did not become ready within {config['startup_timeout']}s")

    def _log_tail(self, n: int = 3) -> str:
        try:
            with open(LOG_PATH, "r", errors="replace") as f:
                return " | ".join(line.strip() for line in deque(f, maxlen=n))
        except OSError:
            return "(no log)"

    def _start_idle_watch(self, config: Dict[str, Any]) -> None:
        idle_s = config["idle_shutdown_min"] * 60
        if idle_s <= 0 or (self._idle_thread and self._idle_thread.is_alive()):
            return

        def watch():
            while True:
                time.sleep(min(30, idle_s))
                with self._lock:
                    if self._proc is None or self._proc.poll() is not None:
                        return
                    if time.monotonic() - self._last_used >= idle_s:
                        logger.info("decision server idle — stopping")
                        self.stop()
                        return

        self._idle_thread = threading.Thread(target=watch, name="decision-idle", daemon=True)
        self._idle_thread.start()


manager = DecisionServerManager()
atexit.register(manager.stop)
