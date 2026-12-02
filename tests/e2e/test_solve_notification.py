"""Solve notification end to end (templates/solve-notification.md), through the real gateway.

* /__solve/ answers the same on NexaFlow's origin and the academy's origin;
* NexaFlow's HTML pages end with the shared script, their Content-Security-Policy is unchanged, JSON is not
  touched, and the app itself (reached directly, as the validator and workers reach it) never gets the tag;
* a real solve reaches /__solve/events with no academy page open, for an observed lab and for a lab whose
  completion is an answer submitted to the validator.
"""
from __future__ import annotations

import hashlib
import json
import os
import queue
import re
import threading
import time

import pytest
import requests

import payloads as P
from conftest import ACADEMY, APP, TIMEOUT, App, manifests, srcdoc

NOTIFY_SHA256 = {
    "notify.js": "018f1ba786dbdccce6cf6cb3b19c01d88e86242e78377171a55fd3aa28f40353",
    "notify-worker.js": "97b7ce59b12ccea525d2e997b9c9140bde80375817f9ffe52469717a2e057527",
    "notify.css": "30e2dd8e1f4d5ea42e90a3015691dff5fcc66545225e95f551b790e581d9e852",
}
TAG = '<script src="/__solve/notify.js" data-surface="app" defer></script>'
WEB_DIRECT = os.environ.get("WEB_DIRECT_URL", "http://web:8000")
ACADEMY_PORT = os.environ.get("PUBLIC_ACADEMY_PORT", "8590")
ISO_Z = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ")


def assert_no_cookie_or_cors(resp) -> None:
    assert "Set-Cookie" not in resp.headers, dict(resp.headers)
    assert not [h for h in resp.headers if h.lower().startswith("access-control-")], dict(resp.headers)


def host_of(url: str) -> str:
    return url.split("://", 1)[1].split("/", 1)[0]


class Stream:
    """An open /__solve/events connection, parsed into (event, data) pairs on a background thread."""

    def __init__(self, base: str):
        self.events: queue.Queue = queue.Queue()
        self.resp = requests.get(f"{base}/__solve/events", stream=True, timeout=(5, 60),
                                 headers={"Accept": "text/event-stream", "Origin": "http://elsewhere.example"})
        assert self.resp.status_code == 200
        assert_no_cookie_or_cors(self.resp)
        assert self.resp.headers["Content-Type"].startswith("text/event-stream")
        self.thread = threading.Thread(target=self._read, daemon=True)
        self.thread.start()

    def _read(self):
        name = None
        try:
            for line in self.resp.iter_lines(decode_unicode=True):
                if line is None:
                    continue
                if line.startswith("event: "):
                    name = line[7:]
                elif line.startswith("data: ") and name:
                    self.events.put((name, json.loads(line[6:])))
                    name = None
        except (requests.RequestException, AttributeError, ValueError):
            pass

    def wait_for(self, predicate, timeout: float = 20) -> tuple[str, dict]:
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                item = self.events.get(timeout=max(0.1, deadline - time.time()))
            except queue.Empty:
                break
            if predicate(*item):
                return item
        raise AssertionError("expected event did not arrive")

    def close(self):
        self.resp.close()


@pytest.fixture(autouse=True)
def switch_back_on():
    yield
    requests.post(f"{ACADEMY}/__solve/settings", json={"in_app": True}, timeout=TIMEOUT)


# ----------------------------------------------------------------------------- the contract on both origins
@pytest.mark.parametrize("base", [APP, ACADEMY], ids=["nexaflow-origin", "academy-origin"])
def test_shared_files_are_served_unchanged(base):
    for name, digest in NOTIFY_SHA256.items():
        r = requests.get(f"{base}/__solve/{name}", timeout=TIMEOUT)
        assert r.status_code == 200
        assert hashlib.sha256(r.content).hexdigest() == digest, f"{name} is not the shared file"
        assert r.headers["Cache-Control"] == "max-age=3600"
        kind = "text/javascript" if name.endswith(".js") else "text/css"
        assert r.headers["Content-Type"].startswith(kind)
        assert_no_cookie_or_cors(r)


def test_settings_contract_and_one_switch_for_both_origins():
    for base in (APP, ACADEMY):
        r = requests.get(f"{base}/__solve/settings", timeout=TIMEOUT, headers={"Origin": "http://elsewhere.example"})
        assert r.json() == {"in_app": True}
        assert_no_cookie_or_cors(r)
        assert requests.post(f"{base}/__solve/settings", data={"in_app": "false"}, timeout=TIMEOUT).status_code == 415
        assert requests.post(f"{base}/__solve/settings", json={"in_app": "no"}, timeout=TIMEOUT).status_code == 400
        assert requests.get(f"{base}/__solve/nope", timeout=TIMEOUT).status_code == 404
    assert requests.get(f"{APP}/__solve/settings", timeout=TIMEOUT).json() == {"in_app": True}
    # flipped from the app's pill (first launch) or the academy: one switch for both origins
    assert requests.post(f"{APP}/__solve/settings", json={"in_app": False}, timeout=TIMEOUT).status_code == 204
    assert requests.get(f"{ACADEMY}/__solve/settings", timeout=TIMEOUT).json() == {"in_app": False}
    assert requests.post(f"{ACADEMY}/__solve/settings", json={"in_app": True}, timeout=TIMEOUT).status_code == 204
    assert requests.get(f"{APP}/__solve/settings", timeout=TIMEOUT).json() == {"in_app": True}


def test_a_switch_change_reaches_open_streams_within_a_second():
    streams = [Stream(APP), Stream(ACADEMY)]
    try:
        for s in streams:
            assert s.wait_for(lambda n, d: n == "settings") == ("settings", {"in_app": True})
        started = time.time()
        assert requests.post(f"{ACADEMY}/__solve/settings", json={"in_app": False}, timeout=TIMEOUT).status_code == 204
        for s in streams:
            s.wait_for(lambda n, d: n == "settings" and d == {"in_app": False}, timeout=5)
        assert time.time() - started < 3
    finally:
        for s in streams:
            s.close()


# ----------------------------------------------------------------------------- NexaFlow's pages
def test_nexaflow_html_gets_the_script_and_keeps_its_csp():
    app = App("marcus.lindqvist")
    direct = requests.Session()
    for path in ("/login", "/dashboard", f"/invoices/{P.INVOICE}"):
        through_gateway = app.get(path)
        assert through_gateway.headers["Content-Type"].startswith("text/html")
        assert re.search(re.escape(TAG) + r"</body>\s*</html>\s*$", through_gateway.text), path
        assert through_gateway.text.count("/__solve/notify.js") == 1
        reference = direct.get(f"{WEB_DIRECT}/login", timeout=TIMEOUT)
        assert through_gateway.headers["Content-Security-Policy"] == reference.headers["Content-Security-Policy"]
    # the app itself (as the validator and the workers reach it) never carries the tag
    assert "__solve" not in direct.get(f"{WEB_DIRECT}/login", timeout=TIMEOUT).text


def test_json_responses_are_not_touched():
    r = requests.get(f"{APP}/healthz", timeout=TIMEOUT)
    assert r.headers["Content-Type"].startswith("application/json")
    assert "__solve" not in r.text
    r.json()


# ----------------------------------------------------------------------------- real solves
def _check_event(data: dict, lab_id: str, generation: int, academy_base: str) -> None:
    assert set(data) == {"lab", "title", "generation", "solved_at", "academy_url"}, data
    assert data["lab"] == lab_id and data["generation"] == generation
    assert data["title"] == manifests()[lab_id]["title"]
    assert ISO_Z.fullmatch(data["solved_at"]), data["solved_at"]
    assert data["academy_url"] == f"{academy_base}/labs/{lab_id}"


def test_an_observed_solve_reaches_the_stream_with_no_academy_page_open(validator):
    lab_id = "ssti-basic-invoice-note"
    state = validator.fresh(lab_id)
    generation = state["generation"]
    a, b = state["challenge"]["operands"]
    streams = {APP: Stream(APP), ACADEMY: Stream(ACADEMY)}
    try:
        app = App("marcus.lindqvist")      # NexaFlow only: no academy page is requested from here on
        r = app.post(f"/invoices/{P.INVOICE}/preview", {"customer_note": P.note_exploit(a, b)},
                     csrf_from=f"/invoices/{P.INVOICE}")
        assert str(a * b) in srcdoc(r.text)
        started = time.time()
        for base, stream in streams.items():
            _, data = stream.wait_for(lambda n, d: n == "solved" and d.get("lab") == lab_id
                                      and d.get("generation") == generation, timeout=15)
            academy_base = (f"http://{host_of(APP).split(':')[0]}:{ACADEMY_PORT}" if base == APP
                            else f"http://{host_of(ACADEMY)}")
            _check_event(data, lab_id, generation, academy_base)
        assert time.time() - started < 10
    finally:
        for s in streams.values():
            s.close()
        validator.reset(lab_id)


def test_an_answer_submitted_solve_is_announced_the_same_way(validator):
    lab_id = "ssti-basic-email-preview"
    state = validator.fresh(lab_id)
    generation = state["generation"]
    a, b = state["challenge"]["operands"]
    stream = Stream(APP)
    try:
        app = App("tom.becker")
        r = app.post("/templates/preview", {"template_id": "1", "subject": P.MAIL_SUBJECT_LEGIT,
                                            "body": P.mail_exploit(a, b)}, csrf_from="/templates/1")
        assert str(a * b) in srcdoc(r.text)
        assert validator.submit(lab_id, engine="Twig").get("accepted")
        _, data = stream.wait_for(lambda n, d: n == "solved" and d.get("lab") == lab_id
                                  and d.get("generation") == generation, timeout=15)
        _check_event(data, lab_id, generation, f"http://{host_of(APP).split(':')[0]}:{ACADEMY_PORT}")
    finally:
        stream.close()
        validator.reset(lab_id)


def test_a_reset_and_new_solve_gets_a_higher_generation(validator):
    lab_id = "ssti-basic-invoice-note"
    first = validator.fresh(lab_id)["generation"]
    second = validator.reset(lab_id)["generation"]
    assert second > first


def test_after_a_reset_a_replay_no_longer_includes_that_labs_earlier_solve(validator):
    lab_id = "ssti-basic-invoice-note"
    state = validator.fresh(lab_id)
    a, b = state["challenge"]["operands"]
    app = App("marcus.lindqvist")
    app.post(f"/invoices/{P.INVOICE}/preview", {"customer_note": P.note_exploit(a, b)},
             csrf_from=f"/invoices/{P.INVOICE}")
    before = Stream(APP)
    try:
        before.wait_for(lambda n, d: n == "solved" and d.get("lab") == lab_id
                        and d.get("generation") == state["generation"], timeout=15)
    finally:
        before.close()
    # a page opened now still hears about it...
    replay = Stream(ACADEMY)
    try:
        replay.wait_for(lambda n, d: n == "solved" and d.get("lab") == lab_id, timeout=5)
    finally:
        replay.close()
    # ...but not once the lab has been reset (the feed sees the new generation within one 3 s poll)
    after_reset = validator.reset(lab_id)
    assert after_reset["generation"] > state["generation"]
    time.sleep(4)
    for base in (APP, ACADEMY):
        stream = Stream(base)
        try:
            with pytest.raises(AssertionError):
                stream.wait_for(lambda n, d: n == "solved" and d.get("lab") == lab_id, timeout=3)
        finally:
            stream.close()


def test_sixteen_open_streams_do_not_starve_the_pages():
    streams = [Stream(APP if i % 2 else ACADEMY) for i in range(16)]
    try:
        for s in streams:
            s.wait_for(lambda n, d: n == "settings", timeout=10)
        started = time.time()
        for url in (f"{ACADEMY}/", f"{ACADEMY}/labs/ssti-basic-invoice-note", f"{ACADEMY}/progress",
                    f"{APP}/login", f"{ACADEMY}/__solve/settings"):
            r = requests.get(url, timeout=10)
            assert r.status_code == 200, url
        assert time.time() - started < 10
        # and a switch change still reaches every one of them
        assert requests.post(f"{APP}/__solve/settings", json={"in_app": False}, timeout=TIMEOUT).status_code == 204
        for s in streams:
            s.wait_for(lambda n, d: n == "settings" and d == {"in_app": False}, timeout=5)
    finally:
        for s in streams:
            s.close()


def test_the_gateway_caps_open_streams_per_client():
    streams = [Stream(APP if i % 2 else ACADEMY) for i in range(20)]
    try:
        for s in streams:
            s.wait_for(lambda n, d: n == "settings", timeout=10)
        extra = requests.get(f"{APP}/__solve/events", stream=True, timeout=(5, 10))
        try:
            assert extra.status_code == 503
        finally:
            extra.close()
        assert requests.get(f"{APP}/__solve/settings", timeout=TIMEOUT).status_code == 200   # only streams are capped
    finally:
        for s in streams:
            s.close()
