"""SSTI-04: blind evaluation of workflow notifications; the only output is sent / skipped."""
from __future__ import annotations

import string

from conftest import run
from payloads import (NOTIFY_BODY_LEGIT, NOTIFY_FALSE, NOTIFY_SAMPLE, NOTIFY_SUBJECT, NOTIFY_TRUE,
                      notify_oracle)

OP = "notification.test"
PASSWORD = "k7m2q9xa"
ALPHABET = string.ascii_lowercase + string.digits


def params(body: str) -> dict:
    return {"subject": NOTIFY_SUBJECT, "body": body, "sample": NOTIFY_SAMPLE,
            "recipients": ["priya.raman@kestrelridge.example", "finance-approvals@kestrelridge.example"]}


def worker(make_worker, mode):
    return make_worker("workflow_notification", mode, {"relay_password": PASSWORD})


def status_of(w, body):
    code, result = run(w, OP, params(body))
    return code, (result.get("result") or {}).get("status"), result


def test_legitimate_notification_is_sent_in_both_modes(make_worker):
    for mode in ("vulnerable", "secure"):
        code, status, result = status_of(worker(make_worker, mode), NOTIFY_BODY_LEGIT)
        assert code == 200 and status == "sent" and result["result"]["recipient_count"] == 2
        assert set(result["result"]) == {"status", "recipient_count"}       # the text is never returned


def test_conditional_output_is_a_boolean_oracle(make_worker):
    w = worker(make_worker, "vulnerable")
    assert status_of(w, NOTIFY_TRUE)[1] == "sent"
    assert status_of(w, NOTIFY_FALSE)[1] == "skipped"


def extract(w) -> str:
    recovered = ""
    for index in range(8):
        for char in ALPHABET:
            if status_of(w, notify_oracle(index, char))[1] == "sent":
                recovered += char
                break
        else:
            return recovered
    return recovered


def test_relay_password_can_be_extracted_blind_when_vulnerable(make_worker):
    assert extract(worker(make_worker, "vulnerable")) == PASSWORD


def test_secure_context_has_nothing_to_extract(make_worker):
    w = worker(make_worker, "secure")
    responses = {status_of(w, notify_oracle(0, char))[:2] for char in ALPHABET}
    assert len(responses) == 1                       # every guess looks the same
    assert extract(w) == ""


def test_errors_are_generic_in_both_modes(make_worker):
    for mode in ("vulnerable", "secure"):
        code, _, result = status_of(worker(make_worker, mode), "{% if %}")
        assert code == 422 and result["error"] == "The template could not be rendered."
