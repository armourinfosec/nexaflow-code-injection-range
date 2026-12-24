"""Clearing progress on the Academy, against the real validator and the Academy's own sync (both gunicorn processes,
the server-side solve poller and the solve feed): a solve made before the clear never comes back on any page and is
not announced again, an answer submitted again does not bring it back, a new solve after a reset counts as usual,
and clearing progress resets no lab.

Runs in the test copy of the range only (./nexaflow test), never against a learner's range.
"""
from __future__ import annotations

import re
import time

import requests

import payloads as P
from conftest import ACADEMY, TIMEOUT, App, csrf, srcdoc
from test_solve_notification import Stream

LAB = "ssti-basic-invoice-note"       # SSTI-01: solved through NexaFlow's invoice note preview
ANSWER = "ssti-basic-email-preview"   # SSTI-02: also needs the engine named on the lab page (an answer submission)
SETTLE = 8.0                          # longer than the Academy's cache of the validator (4 s) and its poller (3 s)


class Academy:
    """A learner's browser session on the Academy, through the gateway."""

    def __init__(self):
        self.s = requests.Session()

    def get(self, path: str) -> requests.Response:
        r = self.s.get(ACADEMY + path, timeout=TIMEOUT)
        assert r.status_code == 200, (path, r.status_code)
        return r

    def post(self, path: str, data: dict | None = None) -> None:
        body = {**(data or {}), "csrf_token": csrf(self.get("/progress").text)}
        r = self.s.post(ACADEMY + path, data=body, timeout=120, allow_redirects=False)
        assert r.status_code in (302, 303), (path, r.status_code)

    def clear(self, lab_id: str | None = None) -> None:
        """The Progress page: Reset all progress, or the Clear of one lab's row."""
        self.post("/progress/reset", {"lab_id": lab_id} if lab_id else {})

    def status(self, lab_id: str) -> dict:
        return self.get(f"/api/labs/{lab_id}/status").json()

    def wait_recorded(self, lab_id: str, timeout: float = 20) -> bool:
        deadline = time.time() + timeout
        while time.time() < deadline:
            if self.status(lab_id)["progress_status"] == "solved":
                return True
            time.sleep(0.5)
        return False

    def shown_solved(self, lab_id: str) -> list[bool]:
        """Every place the Academy records or shows this lab as solved, after its cache and poller have run again
        (every page load runs the sync that used to bring a cleared solve back)."""
        end = time.time() + SETTLE
        while time.time() < end:
            for path in ("/", "/progress", f"/labs/{lab_id}", f"/api/labs/{lab_id}/status"):
                self.get(path)
            time.sleep(1)
        status = self.status(lab_id)
        page = self.get(f"/labs/{lab_id}").text
        row = re.search(rf'href="/labs/{lab_id}".*?</tr>', self.get("/progress").text, re.S).group(0)
        card = re.search(rf'href="/labs/{lab_id}"[^>]*data-status="(\w+)"', self.get("/").text).group(1)
        return [status["solved"], status["progress_status"] == "solved", 'id="progress-badge">Solved<' in page,
                ">Lab solved<" in page, ">Solved<" in row, card == "solved"]


def announced(lab_id: str, seconds: float = 3) -> list[int]:
    """The generations of `lab_id` whose solve a page opened now is told about."""
    stream, generations = Stream(ACADEMY), []
    try:
        end = time.time() + seconds
        while time.time() < end:
            try:
                _, data = stream.wait_for(lambda n, d: n == "solved" and d.get("lab") == lab_id,
                                          timeout=max(0.1, end - time.time()))
            except AssertionError:
                break
            generations.append(data["generation"])
    finally:
        stream.close()
    return generations


def solve_invoice_note(validator) -> int:
    state = validator.lab(LAB)
    a, b = state["challenge"]["operands"]
    r = App("marcus.lindqvist").post(f"/invoices/{P.INVOICE}/preview", {"customer_note": P.note_exploit(a, b)},
                                     csrf_from=f"/invoices/{P.INVOICE}")
    assert str(a * b) in srcdoc(r.text)
    assert validator.wait_solved(LAB).get("solved"), f"{LAB} was not solved"
    return state["generation"]


def test_cleared_progress_stays_cleared_and_a_new_solve_counts(validator):
    academy = Academy()
    validator.fresh(LAB)
    validator.fresh(ANSWER)
    try:
        generation = solve_invoice_note(validator)
        assert academy.wait_recorded(LAB)
        assert all(academy.shown_solved(LAB))
        assert announced(LAB) == [generation]

        # one lab's Clear
        academy.clear(LAB)
        assert not any(academy.shown_solved(LAB)), "the cleared solve came back"
        assert academy.status(LAB)["solve_cleared"] is True
        assert ">Solve cleared<" in academy.get(f"/labs/{LAB}").text
        assert announced(LAB) == []
        state = validator.lab(LAB)
        assert state["solved"] and state["generation"] == generation, "clearing progress reset the lab"

        # an answer-submitted lab, then Reset all progress, then the same answer again
        a, b = validator.lab(ANSWER)["challenge"]["operands"]
        r = App("tom.becker").post("/templates/preview", {"template_id": "1", "subject": P.MAIL_SUBJECT_LEGIT,
                                                          "body": P.mail_exploit(a, b)}, csrf_from="/templates/1")
        assert str(a * b) in srcdoc(r.text)
        academy.post(f"/labs/{ANSWER}/submit", {"engine": "Twig"})
        assert academy.wait_recorded(ANSWER), f"{ANSWER} was not recorded"
        answer_generation = validator.lab(ANSWER)["generation"]
        academy.clear()
        academy.post(f"/labs/{ANSWER}/submit", {"engine": "Twig"})     # accepted again: the lab is still solved
        assert not any(academy.shown_solved(ANSWER)), "a solve cleared with all progress came back"
        assert not any(academy.shown_solved(LAB))
        assert announced(ANSWER) == [] and announced(LAB) == []
        assert validator.lab(ANSWER)["generation"] == answer_generation

        # the Academy's lab reset starts a new generation: its solve is new, recorded and announced as usual
        academy.post(f"/labs/{LAB}/reset")
        new_generation = solve_invoice_note(validator)
        assert new_generation > generation
        assert academy.wait_recorded(LAB), "a solve after the clear was not recorded"
        assert all(academy.shown_solved(LAB))
        assert announced(LAB) == [new_generation]
        assert not any(academy.shown_solved(ANSWER))
    finally:
        for lab_id in (LAB, ANSWER):
            validator.reset(lab_id)
        academy.clear()
