"""SSTI-03: Django report header/footer rendered with service objects (vulnerable) or a view model (secure)."""
from __future__ import annotations

from conftest import run
from payloads import (REPORT, REPORT_DISCOVER, REPORT_EXPLOIT, REPORT_FOOTER_LEGIT, REPORT_HEADER_LEGIT,
                      REPORT_PROBE_ARITHMETIC, REPORT_PROBE_FILTER, REPORT_PROBE_UNDERSCORE)

OP = "report_layout.preview"
ERP_KEY = "erp-3c9d1f0a7e25b8c46d2e91f7"


def params(header: str, footer: str = REPORT_FOOTER_LEGIT) -> dict:
    return {"header_template": header, "footer_template": footer, "report": REPORT}


def worker(make_worker, mode):
    return make_worker("report_layout", mode, {"erp_api_key": ERP_KEY})


def test_legitimate_layout_renders_the_same_in_both_modes(make_worker):
    vulnerable = run(worker(make_worker, "vulnerable"), OP, params(REPORT_HEADER_LEGIT))
    secure = run(worker(make_worker, "secure"), OP, params(REPORT_HEADER_LEGIT))
    assert vulnerable[0] == secure[0] == 200
    assert vulnerable[1]["result"] == secure[1]["result"]
    assert "Accounts receivable ageing" in vulnerable[1]["result"]["header_html"]
    assert "Kestrel Ridge Distribution Ltd" in vulnerable[1]["result"]["header_html"]
    assert "Leo Martins" in vulnerable[1]["result"]["footer_html"]


def test_fingerprints_identify_django(make_worker):
    w = worker(make_worker, "vulnerable")
    status, body = run(w, OP, params(REPORT_PROBE_ARITHMETIC))
    assert status == 422 and "Could not parse the remainder" in body["error"]
    status, body = run(w, OP, params(REPORT_PROBE_FILTER))
    assert status == 200 and body["result"]["header_html"] == "14"
    status, body = run(w, OP, params(REPORT_PROBE_UNDERSCORE))
    assert status == 422 and "may not begin with underscores" in body["error"]


def test_context_exploration_discloses_the_erp_key_when_vulnerable(make_worker):
    w = worker(make_worker, "vulnerable")
    status, body = run(w, OP, params(REPORT_DISCOVER))
    assert status == 200 and "ErpConnection: SAP S/4HANA Cloud (connected)" in body["result"]["header_html"]
    status, body = run(w, OP, params(REPORT_EXPLOIT))
    assert status == 200 and body["result"]["header_html"] == ERP_KEY


def test_secure_view_model_exposes_nothing_secret(make_worker):
    w = worker(make_worker, "secure")
    for payload in (REPORT_DISCOVER, REPORT_EXPLOIT):
        status, body = run(w, OP, params(payload))
        assert status == 200
        assert ERP_KEY not in body["result"]["header_html"]
        assert "ErpConnection" not in body["result"]["header_html"]
    status, body = run(w, OP, params(REPORT_PROBE_ARITHMETIC))
    assert status == 422 and body["error"] == "The template could not be rendered."
