"""HTTP interface of a worker (port 8700, lab network only).

    GET  /healthz
    POST /v1/ops/<operation>        X-NexaFlow-Service-Key
    GET  /v1/control/status         X-Worker-Control-Key
    POST /v1/control/reset          X-Worker-Control-Key   {"seed": {"node_token": ..., "values": {...}}}
    POST /v1/control/mode           X-Worker-Control-Key   {"mode": "vulnerable" | "secure"}
    GET  /v1/control/info           X-Worker-Control-Key
"""
from __future__ import annotations

import hmac
import json
import logging
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import info
from .core import Worker

MAX_BODY = 512 * 1024
log = logging.getLogger("nexaflow.worker")


def _key_ok(supplied: str | None, expected: str) -> bool:
    return bool(expected) and hmac.compare_digest((supplied or "").encode(), expected.encode())


def make_handler(worker: Worker, service_key: str, control_key: str):
    class Handler(BaseHTTPRequestHandler):
        server_version = "nexaflow-render"
        sys_version = ""
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):  # one short line per request, never bodies
            log.info("%s %s", self.address_string(), fmt % args)

        def _send(self, status: int, body: dict) -> None:
            data = json.dumps(body).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _body(self):
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = -1
            if length < 0 or length > MAX_BODY:
                return None, (413, {"ok": False, "error": "The request is too large."})
            raw = self.rfile.read(length) if length else b""
            try:
                body = json.loads(raw.decode("utf-8")) if raw else {}
            except (ValueError, UnicodeDecodeError):
                return None, (400, {"ok": False, "error": "The request could not be processed."})
            if not isinstance(body, dict):
                return None, (400, {"ok": False, "error": "The request could not be processed."})
            return body, None

        def _control(self) -> bool:
            if _key_ok(self.headers.get("X-Worker-Control-Key"), control_key):
                return True
            self._send(401, {"ok": False, "error": "Unauthorized."})
            return False

        def do_GET(self):  # noqa: N802
            path = self.path.split("?", 1)[0]
            if path == "/healthz":
                return self._send(200, {"ok": True, "worker": worker.name, "lab_id": worker.lab_id})
            if path == "/v1/control/status":
                if self._control():
                    self._send(200, worker.status())
                return None
            if path == "/v1/control/info":
                if self._control():
                    self._send(200, info.collect(worker.name))
                return None
            return self._send(404, {"ok": False, "error": "Not found."})

        def do_POST(self):  # noqa: N802
            path = self.path.split("?", 1)[0]
            if path.startswith("/v1/ops/"):
                if not _key_ok(self.headers.get("X-NexaFlow-Service-Key"), service_key):
                    return self._send(401, {"ok": False, "error": "Unauthorized."})
                body, err = self._body()
                if err:
                    return self._send(*err)
                status, result = worker.run_op(path[len("/v1/ops/"):], body.get("params"), body.get("context"))
                return self._send(status, result)
            if path in ("/v1/control/reset", "/v1/control/mode"):
                if not self._control():
                    return None
                body, err = self._body()
                if err:
                    return self._send(*err)
                try:
                    if path.endswith("/reset"):
                        return self._send(200, worker.reset(body.get("seed") or {}))
                    return self._send(200, worker.set_mode(str(body.get("mode", ""))))
                except ValueError as exc:
                    return self._send(400, {"ok": False, "error": str(exc)})
            return self._send(404, {"ok": False, "error": "Not found."})

    return Handler


def make_server(worker: Worker, service_key: str, control_key: str, host: str = "0.0.0.0", port: int = 8700):
    server = ThreadingHTTPServer((host, port), make_handler(worker, service_key, control_key))
    server.daemon_threads = True
    return server


def configure_logging() -> None:
    logging.basicConfig(level=logging.INFO, stream=sys.stderr,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
