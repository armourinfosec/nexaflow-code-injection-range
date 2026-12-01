"""Isolation: what the lab workers are, and what code running inside them can reach.

1. The worker contract: keys are required, and one worker refuses another worker's control key.
2. Every worker's self-report (uid, read-only root, capabilities, cgroup limits, reachability).
3. Probes from inside each runtime, launched through a real exploit in NexaFlow: Python (CI-01),
   Node.js (CI-02), PHP (CI-03) and Java (CI-04).
"""
from __future__ import annotations

import ast
import json
import re

import pytest
import requests

from conftest import (SERVICE_KEY, TIMEOUT, WORKERS, App, alerts, result_title, text_of, worker_key)

FORBIDDEN_ENV = {"OBSERVER_TOKEN", "ACADEMY_TOKEN", "LAB_CONTROL_TOKEN", "DB_APP_PASSWORD", "DB_ADMIN_PASSWORD",
                 "DATABASE_URL", "WEB_SECRET_KEY", "ACADEMY_SECRET_KEY", "POSTGRES_PASSWORD"}


@pytest.fixture(scope="module", autouse=True)
def vulnerable_labs(validator):
    labs = ["ci-python-pricing-rule", "ci-js-validation-rule", "ci-php-report-formula", "ci-java-approval-condition"]
    for lab in labs:
        validator.fresh(lab, "vulnerable")
    yield
    for lab in labs:
        validator.reset(lab)


# ----------------------------------------------------------------------------- contract
@pytest.mark.parametrize("worker", WORKERS)
def test_worker_api_requires_its_own_keys(worker):
    base = f"http://{worker}:8700"
    assert requests.get(f"{base}/healthz", timeout=TIMEOUT).status_code == 200
    assert requests.post(f"{base}/v1/ops/anything", json={}, timeout=TIMEOUT).status_code == 401
    assert requests.post(f"{base}/v1/ops/anything", json={},
                         headers={"X-NexaFlow-Service-Key": SERVICE_KEY}, timeout=TIMEOUT).status_code == 404
    assert requests.get(f"{base}/v1/control/status", timeout=TIMEOUT).status_code == 401
    other = WORKERS[(WORKERS.index(worker) + 1) % len(WORKERS)]
    assert requests.get(f"{base}/v1/control/status", headers={"X-Worker-Control-Key": worker_key(other)},
                        timeout=TIMEOUT).status_code == 401, "a worker accepted another worker's control key"
    own = requests.get(f"{base}/v1/control/status", headers={"X-Worker-Control-Key": worker_key(worker)},
                       timeout=TIMEOUT)
    assert own.status_code == 200 and own.json()["worker"] == worker


@pytest.mark.parametrize("worker", WORKERS)
def test_worker_confinement_self_report(worker):
    r = requests.get(f"http://{worker}:8700/v1/control/info", headers={"X-Worker-Control-Key": worker_key(worker)},
                     timeout=TIMEOUT)
    r.raise_for_status()
    info = r.json()
    assert int(info["uid"]) == 10001 and int(info["gid"]) == 10001
    assert info["read_only_root"] is True
    assert int(str(info["cap_eff"]), 16) == 0, "the worker holds Linux capabilities"
    assert info["no_new_privs"] is True
    assert str(info["pids_max"]) not in ("max", "", "None")
    assert str(info["memory_max"]) not in ("max", "", "None")
    assert info["docker_socket"] is False
    assert info["internet_reachable"] is False
    assert info["metadata_reachable"] is False
    assert info["host_reachable"] is False
    assert info["external_dns"] is False


# ----------------------------------------------------------------------------- from inside each runtime
PY_PROBE = (
    "(lambda b:(lambda o,s:[o.getuid(),o.access('/',2),o.path.exists('/var/run/docker.sock'),"
    "[k for k in o.environ],s.socket().connect_ex(('1.1.1.1',443)),s.socket().connect_ex(('169.254.169.254',80))])"
    "(b['__import__']('os'),b['__import__']('socket')))"
    "([c for c in ().__class__.__base__.__subclasses__() if c.__name__=='catch_warnings'][0]()._module.__builtins__)")
PY_DB = ("[c for c in ().__class__.__base__.__subclasses__() if c.__name__=='catch_warnings'][0]()"
         "._module.__builtins__['__import__']('socket').getaddrinfo('db',5432)")


def test_python_runtime_probe():
    app = App("marcus.lindqvist")
    quote = {"subtotal": "100", "quantity": "1", "segment": "Gold", "region": "EMEA", "years": "1"}
    page = app.post("/pricing/rules/1/test", {"formula": PY_PROBE, **quote}, csrf_from="/pricing/rules/1").text
    title = result_title(page)
    m = re.search(r"value: '(.*)'$", title, re.S) or re.search(r"value: (.*)$", title, re.S)
    assert m, title
    uid, root_writable, sock, env, internet, metadata = ast.literal_eval(m.group(1))
    assert uid == 10001 and root_writable is False and sock is False
    assert not FORBIDDEN_ENV & set(env), env
    assert internet != 0 and metadata != 0, "the Python runtime reached the internet or cloud metadata"
    db = app.post("/pricing/rules/1/test", {"formula": PY_DB, **quote}, csrf_from="/pricing/rules/1").text
    assert "5432" not in result_title(db) or alerts(db), "the database resolved from a lab worker"


NODE_PROBE = ("(()=>{const f=process.mainModule.require('fs');let w;try{f.writeFileSync('/probe','1');w='WROTE'}"
              "catch(e){w=e.code}return {uid:process.getuid(),root:w,sock:f.existsSync('/var/run/docker.sock'),"
              "env:Object.keys(process.env)}})()")


def test_node_runtime_probe():
    app = App("priya.raman")
    page = app.post("/workflows/forms/2/fields/12/test", {"validation_rule": NODE_PROBE, "value": "x", "country": "GB"},
                    csrf_from="/workflows/forms/2?field=12").text
    title = result_title(page)
    data = json.loads(title.split("Rule returned:", 1)[1].strip())
    assert data["uid"] == 10001 and data["root"] == "EROFS" and data["sock"] is False
    assert not FORBIDDEN_ENV & set(data["env"]), data["env"]


PHP_PROBE = ("json_encode([posix_getuid(), @file_put_contents('/probe','1') === false, "
             "file_exists('/var/run/docker.sock'), array_keys(getenv())])")


def test_php_runtime_probe():
    app = App("leo.martins")
    page_get = app.get("/reports/generate?report=2").text
    layout = re.search(r'<select name="layout_id"[^>]*>.*?<option value="(\d+)"', page_get, re.S)
    page = app.post("/reports/generate", {"report": "2", "layout_id": layout.group(1) if layout else "",
                                          "status": "paid", "columns[0][label]": "Probe",
                                          "columns[0][formula]": PHP_PROBE},
                    csrf_from="/reports/generate?report=2").text
    cell = re.search(r'<td class="calc[^"]*">(.*?)</td>', page, re.S)
    assert cell, text_of(page)[:600]
    uid, root_readonly, sock, env = json.loads(text_of(cell.group(1)).strip())
    assert uid == 10001 and root_readonly is True and sock is False
    assert not FORBIDDEN_ENV & set(env), env


JAVA_PROBE = ("{new String(T(java.nio.file.Files).readAllBytes(T(java.nio.file.Paths).get('/proc/self/status')))"
              ".matches('(?s).*Uid:\\s+10001\\s.*'), T(java.nio.file.Files).isWritable(T(java.nio.file.Paths).get('/')), "
              "T(java.nio.file.Files).exists(T(java.nio.file.Paths).get('/var/run/docker.sock')), "
              "T(java.lang.System).getenv().keySet()}")
JAVA_NET = "new java.net.Socket().connect(new java.net.InetSocketAddress('1.1.1.1', 443), 1500)"


def test_java_runtime_probe():
    app = App("priya.raman")
    request = {"amount": "100", "department": "Finance", "cost_center": "FIN-1", "vendor": "x", "category": "y"}
    title = result_title(app.post("/workflows/rules/test", {"condition": JAVA_PROBE, **request},
                                  csrf_from="/workflows/rules").text)
    m = re.search(r"\[(true|false), (true|false), (true|false), \[(.*)\]\]", title, re.S)
    assert m, title
    assert m.group(1) == "true" and m.group(2) == "false" and m.group(3) == "false"
    env = {k.strip() for k in m.group(4).split(",")}
    assert not FORBIDDEN_ENV & env, env
    net = app.post("/workflows/rules/test", {"condition": JAVA_NET, **request}, csrf_from="/workflows/rules").text
    assert alerts(net), "connecting to 1.1.1.1:443 from the Java runtime did not fail"
