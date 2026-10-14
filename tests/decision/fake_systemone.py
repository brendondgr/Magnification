"""
A stand-in decision server for offline tests: ``/health``, ``/v1/models`` and ``/v1/systemone``.

Importable (``serve()`` in a thread) and runnable as a fake ``llama-server`` binary — it accepts
the real flags and listens on ``--port``. ``noul`` answers are 0.1 for states mentioning
"Senior" and 0.9 otherwise, so ranking tests have a known ordering.
"""

import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def make_handler(decisions: bool = True):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, code, body):
            data = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.path == "/health":
                return self._send(200, {"status": "ok"})
            if self.path == "/v1/models":
                mods = ["decisions"] if decisions else ["text"]
                return self._send(200, {"data": [{"id": "fake-d3",
                                                  "architecture": {"output_modalities": mods}}]})
            self._send(404, {})

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if not decisions:
                return self._send(501, {"error": "not a decision model"})
            if "state" not in body:
                return self._send(400, {"error": '"state" must be provided'})
            text = json.dumps(body["state"])
            p = 0.1 if "Senior" in text else 0.9
            answers = {qid: {"type": "noul", "noul": p} for qid in body.get("questions", {})}
            self._send(200, {"answers": answers, "usage": {"input_tokens": 10, "output_tokens": 0}})

    return Handler


def serve(port: int = 0, decisions: bool = True):
    """Start in a daemon thread; returns (server, base_url)."""
    srv = ThreadingHTTPServer(("127.0.0.1", port), make_handler(decisions))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


if __name__ == "__main__":  # fake llama-server: only --port matters
    args = sys.argv[1:]
    port = int(args[args.index("--port") + 1])
    ThreadingHTTPServer(("127.0.0.1", port), make_handler(True)).serve_forever()
