"""The worker HTTP contract (docs/architecture.md): auth, routes, control API and the isolation report."""
from __future__ import annotations

import json
import os
import stat
import threading
import urllib.error
import urllib.request

import pytest

from conftest import STATE_DIR, TOKEN
from payloads import INVOICE, INVOICE_NOTE_LEGIT, ORG
from nexaflow_worker.core import Worker
from nexaflow_worker.server import make_server

SERVICE_KEY = "test-service-key"
CONTROL_KEY = "test-control-key-render-invoice"


@pytest.fixture
def base_url():
    worker = Worker("render-invoice", "invoice_note", STATE_DIR)
    worker.set_mode("vulnerable")
    server = make_server(worker, SERVICE_KEY, CONTROL_KEY, host="127.0.0.1", port=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


def call(url: str, method: str = "GET", body: dict | None = None, headers: dict | None = None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={"Content-Type": "application/json", **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read())


OPS = {"X-NexaFlow-Service-Key": SERVICE_KEY}
CTL = {"X-Worker-Control-Key": CONTROL_KEY}
PREVIEW = {"params": {"invoice": INVOICE, "customer_note": INVOICE_NOTE_LEGIT, "org": ORG},
           "context": {"actor": "marcus.lindqvist", "request_ref": "INV-2026-0142", "trigger": "interactive"}}


def test_healthz(base_url):
    assert call(base_url + "/healthz") == (200, {"ok": True, "worker": "render-invoice",
                                                  "lab_id": "ssti-basic-invoice-note"})


def test_operations_need_the_service_key(base_url):
    assert call(base_url + "/v1/ops/invoice.preview", "POST", PREVIEW)[0] == 401
    assert call(base_url + "/v1/ops/invoice.preview", "POST", PREVIEW, {"X-NexaFlow-Service-Key": "nope"})[0] == 401
    assert call(base_url + "/v1/ops/invoice.preview", "POST", PREVIEW, CTL)[0] == 401


def test_operation_success_error_and_unknown(base_url):
    status, body = call(base_url + "/v1/ops/invoice.preview", "POST", PREVIEW, OPS)
    assert status == 200 and body["ok"] is True and body["mode"] == "vulnerable"
    assert "INV-2026-0142" in body["result"]["html"] and isinstance(body["elapsed_ms"], int)
    bad = {"params": {**PREVIEW["params"], "customer_note": "{% if %}"}}
    status, body = call(base_url + "/v1/ops/invoice.preview", "POST", bad, OPS)
    assert status == 422 and body["ok"] is False and body["error"].startswith("Template error:")
    assert call(base_url + "/v1/ops/invoice.delete", "POST", PREVIEW, OPS) == (404, {"ok": False, "error": "Unknown operation."})
    assert call(base_url + "/nothing")[0] == 404


def test_control_api_needs_this_workers_key(base_url):
    for path in ("/v1/control/status", "/v1/control/info"):
        assert call(base_url + path)[0] == 401
        assert call(base_url + path, headers={"X-Worker-Control-Key": "nexaflow-local-wk-render-mail"})[0] == 401
        assert call(base_url + path, headers=OPS | {"X-Worker-Control-Key": SERVICE_KEY})[0] == 401
    assert call(base_url + "/v1/control/mode", "POST", {"mode": "secure"})[0] == 401
    assert call(base_url + "/v1/control/reset", "POST", {"seed": {}})[0] == 401


def test_mode_switch_and_reset(base_url):
    status, body = call(base_url + "/v1/control/mode", "POST", {"mode": "secure"}, CTL)
    assert status == 200 and body["mode"] == "secure"
    assert call(base_url + "/v1/control/mode", "POST", {"mode": "off"}, CTL)[0] == 400
    assert call(base_url + "/v1/ops/invoice.preview", "POST", PREVIEW, OPS)[1]["mode"] == "secure"
    assert call(base_url + "/v1/control/reset", "POST", {"seed": {"node_token": "not hex!"}}, CTL)[0] == 400
    status, body = call(base_url + "/v1/control/reset", "POST", {"seed": {"node_token": TOKEN, "values": {}}}, CTL)
    assert status == 200 and body["seeded"] is True and body["mode"] == "secure" and body["operations"] == 0
    token_file = os.path.join(STATE_DIR, "secrets", "node-token")
    assert open(token_file).read() == TOKEN
    assert stat.S_IMODE(os.stat(token_file).st_mode) == 0o400
    status, body = call(base_url + "/v1/control/status", headers=CTL)
    assert status == 200 and set(body) >= {"lab_id", "worker", "mode", "seeded", "last_reset_at", "operations", "executor"}


def test_isolation_self_report(base_url):
    status, body = call(base_url + "/v1/control/info", headers=CTL)
    assert status == 200
    for key in ("worker", "runtime", "uid", "gid", "read_only_root", "cap_eff", "no_new_privs", "seccomp",
                "pids_max", "memory_max", "cpu_max", "docker_socket", "internet_reachable", "metadata_reachable",
                "host_reachable", "external_dns"):
        assert key in body
    if os.getuid() == 10001:       # inside the hardened container
        assert body["uid"] == 10001 and body["docker_socket"] is False
        assert body["internet_reachable"] is False and body["metadata_reachable"] is False
        assert body["external_dns"] is False


def test_fresh_worker_is_unseeded_with_its_own_token(tmp_path):
    worker = Worker("render-invoice", "invoice_note", tmp_path)
    status = worker.status()
    assert status["seeded"] is False and status["mode"] == "vulnerable"
    token = (tmp_path / "secrets" / "node-token").read_text()
    assert len(token) == 32 and token != TOKEN
