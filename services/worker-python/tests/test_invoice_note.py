"""SSTI-01: the invoice note is spliced into the Jinja2 layout source (vulnerable) or passed as data (secure)."""
from __future__ import annotations

import html
import time

from conftest import run
from payloads import (INVOICE, INVOICE_NOTE_EXPLOIT, INVOICE_NOTE_EXPLOIT_VALUE, INVOICE_NOTE_LEGIT,
                      INVOICE_NOTE_LOOP, INVOICE_NOTE_PROBE, ORG)

OP = "invoice.preview"


def params(note: str) -> dict:
    return {"invoice": INVOICE, "customer_note": note, "org": ORG}


def test_legitimate_note_renders_the_same_in_both_modes(make_worker):
    vulnerable = run(make_worker("invoice_note", "vulnerable"), OP, params(INVOICE_NOTE_LEGIT))
    secure = run(make_worker("invoice_note", "secure"), OP, params(INVOICE_NOTE_LEGIT))
    assert vulnerable[0] == secure[0] == 200
    assert html.unescape(vulnerable[1]["result"]["html"]) == html.unescape(secure[1]["result"]["html"])
    page = vulnerable[1]["result"]["html"]
    for text in ("INV-2026-0142", "Halden Marine Supplies AS", "Kestrel Ridge Distribution Ltd", "14,976.00",
                 INVOICE_NOTE_LEGIT):
        assert text in html.unescape(page)


def test_probe_is_evaluated_only_by_the_vulnerable_build(make_worker):
    vulnerable = run(make_worker("invoice_note", "vulnerable"), OP, params(INVOICE_NOTE_PROBE))[1]["result"]["html"]
    secure = run(make_worker("invoice_note", "secure"), OP, params(INVOICE_NOTE_PROBE))[1]["result"]["html"]
    assert ">49</div>" in vulnerable
    assert "{{7*7}}" in secure and ">49</div>" not in secure


def test_designated_value_is_computed_by_the_vulnerable_build(make_worker):
    status, body = run(make_worker("invoice_note", "vulnerable"), OP, params(INVOICE_NOTE_EXPLOIT))
    assert status == 200 and INVOICE_NOTE_EXPLOIT_VALUE in body["result"]["html"]
    assert INVOICE_NOTE_EXPLOIT_VALUE not in INVOICE_NOTE_EXPLOIT


def test_designated_value_is_not_computed_by_the_secure_build(make_worker):
    status, body = run(make_worker("invoice_note", "secure"), OP, params(INVOICE_NOTE_EXPLOIT))
    assert status == 200
    assert INVOICE_NOTE_EXPLOIT_VALUE not in body["result"]["html"]
    assert INVOICE_NOTE_EXPLOIT in body["result"]["html"]


def test_syntax_errors_surface_the_engine_message_only_when_vulnerable(make_worker):
    status, body = run(make_worker("invoice_note", "vulnerable"), OP, params("{{ 1 + }}"))
    assert status == 422 and body["error"].startswith("Template error:")
    status, body = run(make_worker("invoice_note", "secure"), OP, params("{{ 1 + }}"))
    assert status == 200 and "{{ 1 + }}" in body["result"]["html"]


def test_endless_loop_is_killed_at_the_budget_and_the_worker_recovers(make_worker):
    worker = make_worker("invoice_note", "vulnerable")
    started = time.monotonic()
    status, body = run(worker, OP, params(INVOICE_NOTE_LOOP))
    elapsed = time.monotonic() - started
    assert status == 504 and body["timeout"] is True
    assert 4.5 <= elapsed < 9
    assert worker.status()["executor"]["restarts"] >= 1
    assert run(worker, OP, params(INVOICE_NOTE_LEGIT))[0] == 200
