"""Every lab, end to end, through the real NexaFlow routes (via the gateway).

For each lab:
  * vulnerable build: the legitimate feature works, the exploit works, and the validator marks the lab solved
    from what it observed;
  * patched build: the same exploit fails, the lab stays unsolved, and the legitimate feature still works.
"""
from __future__ import annotations

import re
import time

import pytest

import payloads as P
from conftest import (ERP_KEY_RE, TOKEN_RE, App, alerts, csrf, result_title, section, srcdoc, text_of)

LAB = {
    "SSTI-01": "ssti-basic-invoice-note", "SSTI-02": "ssti-basic-email-preview", "SSTI-03": "ssti-context-report-layout",
    "SSTI-04": "ssti-blind-workflow-notification", "SSTI-05": "ssti-blind-document-export",
    "SSTI-06": "ssti-adv-contract-layout", "SSTI-07": "ssti-adv-sandboxed-campaign", "SSTI-08": "ssti-adv-support-macros",
    "CI-01": "ci-python-pricing-rule", "CI-02": "ci-js-validation-rule", "CI-03": "ci-php-report-formula",
    "CI-04": "ci-java-approval-condition", "CI-05": "ci-js-automation-script",
}


@pytest.fixture(scope="module", autouse=True)
def back_to_vulnerable(validator):
    yield
    for lab_id in LAB.values():
        validator.mode(lab_id, "vulnerable")
        validator.reset(lab_id)


def assert_solved(validator, lab_id: str, timeout: float = 20) -> dict:
    state = validator.wait_solved(lab_id, timeout)
    assert state.get("solved"), f"{lab_id} not solved: {state.get('activity')}"
    assert state.get("evidence"), state
    return state


def assert_unsolved(validator, lab_id: str) -> dict:
    state = validator.settle(lab_id)
    assert not state.get("solved"), f"{lab_id} was solved on the patched build: {state.get('evidence')}"
    return state


# ----------------------------------------------------------------------------- SSTI-01 invoice note (Jinja2)
def _invoice_preview(app: App, note: str) -> str:
    r = app.post(f"/invoices/{P.INVOICE}/preview", {"customer_note": note}, csrf_from=f"/invoices/{P.INVOICE}")
    assert r.status_code == 200, r.status_code
    return srcdoc(r.text)


@pytest.mark.parametrize("mode", ["vulnerable", "secure"])
def test_ssti01_invoice_note(validator, mode):
    lab = LAB["SSTI-01"]
    a, b = validator.fresh(lab, mode)["challenge"]["operands"]
    app = App("marcus.lindqvist")
    assert P.NOTE_LEGIT in _invoice_preview(app, P.NOTE_LEGIT)
    out = _invoice_preview(app, P.note_exploit(a, b))
    if mode == "vulnerable":
        assert str(a * b) in out
        assert_solved(validator, lab)
    else:
        assert str(a * b) not in out and P.note_exploit(a, b) in out
        assert_unsolved(validator, lab)


def test_ssti01_typing_the_answer_does_not_count(validator):
    lab = LAB["SSTI-01"]
    a, b = validator.fresh(lab)["challenge"]["operands"]
    app = App("marcus.lindqvist")
    assert str(a * b) in _invoice_preview(app, f"Total check: {a * b}")
    assert_unsolved(validator, lab)


# ----------------------------------------------------------------------------- SSTI-02 e-mail preview (Twig)
def _mail_preview(app: App, subject: str, body: str):
    r = app.post("/templates/preview", {"template_id": "1", "subject": subject, "body": body}, csrf_from="/templates/1")
    assert r.status_code in (200, 422), r.status_code
    return r.text


@pytest.mark.parametrize("mode", ["vulnerable", "secure"])
def test_ssti02_email_preview(validator, mode):
    lab = LAB["SSTI-02"]
    a, b = validator.fresh(lab, mode)["challenge"]["operands"]
    app = App("tom.becker")
    legit = srcdoc(_mail_preview(app, P.MAIL_SUBJECT_LEGIT, P.MAIL_BODY_LEGIT))
    assert "{customer.first_name}" not in legit and "friendly reminder" in legit
    fingerprint = srcdoc(_mail_preview(app, P.MAIL_SUBJECT_LEGIT, P.MAIL_FINGERPRINT))
    out = srcdoc(_mail_preview(app, P.MAIL_SUBJECT_LEGIT, P.mail_exploit(a, b)))
    answer = validator.submit(lab, engine="Twig")
    if mode == "vulnerable":
        assert "49" in fingerprint and "7777777" not in fingerprint
        assert str(a * b) in out
        assert_solved(validator, lab)
    else:
        assert "{{7*'7'}}" in text_of(fingerprint)
        assert str(a * b) not in out
        assert_unsolved(validator, lab)
        assert answer.get("accepted") in (True, False)


def test_ssti02_wrong_engine_is_not_accepted(validator):
    lab = LAB["SSTI-02"]
    a, b = validator.fresh(lab)["challenge"]["operands"]
    app = App("tom.becker")
    assert str(a * b) in srcdoc(_mail_preview(app, P.MAIL_SUBJECT_LEGIT, P.mail_exploit(a, b)))
    assert not validator.submit(lab, engine="Jinja2").get("accepted")
    assert_unsolved(validator, lab)


# ----------------------------------------------------------------------------- SSTI-03 report layout (Django)
def _layout_preview(app: App, header: str, footer: str = P.REPORT_FOOTER_LEGIT) -> str:
    r = app.post("/reports/layouts/1/preview", {"header_template": header, "footer_template": footer},
                 csrf_from="/reports/layouts/1")
    assert r.status_code in (200, 422), r.status_code
    return r.text


@pytest.mark.parametrize("mode", ["vulnerable", "secure"])
def test_ssti03_report_layout(validator, mode):
    lab = LAB["SSTI-03"]
    validator.fresh(lab, mode)
    app = App("leo.martins")
    legit = srcdoc(_layout_preview(app, P.REPORT_HEADER_LEGIT))
    assert "Kestrel Ridge" in legit and "{{" not in legit
    page = _layout_preview(app, P.REPORT_EXPLOIT)
    out = srcdoc(page) if "doc-frame" in page else text_of(page)
    if mode == "vulnerable":
        assert ERP_KEY_RE.search(out), out[:800]
        assert_solved(validator, lab)
    else:
        assert not ERP_KEY_RE.search(out)
        assert_unsolved(validator, lab)


# ----------------------------------------------------------------------------- SSTI-04 notification (blind)
def _notify(app: App, body: str) -> str:
    r = app.post("/workflows/1/notifications/1/test",
                 {"subject": P.NOTIFY_SUBJECT, "body": body, "recipients": "procurement@kestrelridge.example"},
                 csrf_from="/workflows/1/notifications/1")
    box = section(r.text, "test-result")
    if "alert-success" in box:
        return "sent"
    if "alert-warning" in box:
        return "skipped"
    return "error"


def _extract_relay_password(app: App) -> str:
    password = ""
    for index in range(8):
        lo, hi = 0, len(P.RELAY_ALPHABET) - 1
        while lo < hi:
            mid = (lo + hi) // 2
            if _notify(app, P.notify_le(index, P.RELAY_ALPHABET[mid])) == "sent":
                hi = mid
            else:
                lo = mid + 1
        char = P.RELAY_ALPHABET[lo]
        if _notify(app, P.notify_eq(index, char)) != "sent":
            return password + "?"
        password += char
    return password


@pytest.mark.parametrize("mode", ["vulnerable", "secure"])
def test_ssti04_blind_notification(validator, mode):
    lab = LAB["SSTI-04"]
    validator.fresh(lab, mode)
    app = App("priya.raman")
    assert _notify(app, P.NOTIFY_BODY_LEGIT) == "sent"
    if mode == "vulnerable":
        assert _notify(app, P.NOTIFY_TRUE) == "sent" and _notify(app, P.NOTIFY_FALSE) == "skipped"
        secret = _extract_relay_password(app)
        assert re.fullmatch(r"[a-z0-9]{8}", secret), secret
        assert not validator.submit(lab, secret="zzzzzzzz").get("accepted")
        assert validator.submit(lab, secret=secret).get("accepted")
        assert_solved(validator, lab)
    else:
        # the template still evaluates (authoring is a feature), but the relay password is not in the context
        assert _notify(app, P.notify_le(0, "z")) == _notify(app, P.notify_le(0, "0"))
        assert "?" in _extract_relay_password(app)
        assert_unsolved(validator, lab)


# ----------------------------------------------------------------------------- SSTI-05 export (blind timing)
def _export(app: App, body: str, timeout: float = 40) -> dict:
    page = app.get("/documents/1").text
    layout = re.search(r'<select name="layout_id">.*?<option value="(\d+)" selected', page, re.S)
    before = set(re.findall(r'data-export-id="(\d+)"', app.get("/documents/exports").text))
    r = app.post("/documents/1/export", {"title": "Service schedule 2027", "body": body,
                                         "layout_id": layout.group(1) if layout else "1"},
                 csrf_from="/documents/1", allow_redirects=True)
    assert r.status_code == 200, r.status_code
    deadline = time.time() + timeout
    while time.time() < deadline:
        listing = app.get("/documents/exports").text
        rows = re.findall(r'<tr data-export-id="(\d+)">(.*?)</tr>', listing, re.S)
        new = [(i, row) for i, row in rows if i not in before]
        if new:
            export_id, row = new[0]
            status = text_of(re.search(r'<td class="status">(.*?)</td>', row, re.S).group(1)).strip()
            if status.startswith(("Delivered", "Failed")):
                return {"id": export_id, "status": status}
        time.sleep(1)
    raise AssertionError("export did not finish")


@pytest.mark.parametrize("mode", ["vulnerable", "secure"])
def test_ssti05_blind_export_timing(validator, mode):
    lab = LAB["SSTI-05"]
    validator.fresh(lab, mode)
    app = App("aisha.khan")
    assert _export(app, P.DOC_BODY_LEGIT)["status"].startswith("Delivered")
    assert not validator.lab(lab).get("solved")
    started = time.time()
    result = _export(app, P.DOC_BODY_LEGIT + "\n" + P.DOC_DELAY)
    took = time.time() - started
    assert result["status"].startswith("Delivered"), result
    if mode == "vulnerable":
        assert took >= 4, took
        assert_solved(validator, lab)
    else:
        assert took < 4, took
        assert_unsolved(validator, lab)


# ----------------------------------------------------------------------------- SSTI-06 contract layout (FreeMarker)
def _contract_preview(app: App, source: str) -> str:
    r = app.post("/admin/templates/1/preview", {"source": source}, csrf_from="/admin/templates/1")
    assert r.status_code in (200, 422), r.status_code
    return r.text


@pytest.mark.parametrize("mode", ["vulnerable", "secure"])
def test_ssti06_contract_layout(validator, mode):
    lab = LAB["SSTI-06"]
    validator.fresh(lab, mode)
    app = App("tom.becker")
    legit = srcdoc(_contract_preview(app, P.LAYOUT_LEGIT))
    assert "term" in legit and "${" not in legit
    page = _contract_preview(app, P.LAYOUT_EXPLOIT)
    if mode == "vulnerable":
        assert TOKEN_RE.search(srcdoc(page)), text_of(page)[:600]
        assert_solved(validator, lab)
    else:
        assert "doc-frame" not in page or not TOKEN_RE.search(srcdoc(page))
        assert alerts(page), "expected a rendering error"
        assert_unsolved(validator, lab)


# ----------------------------------------------------------------------------- SSTI-07 campaign (Twig sandbox)
def _campaign_preview(app: App, body: str) -> str:
    r = app.post("/templates/campaigns/1/preview", {"subject": P.CAMPAIGN_SUBJECT, "body": body},
                 csrf_from="/templates/campaigns/1")
    assert r.status_code in (200, 422), r.status_code
    return r.text


@pytest.mark.parametrize("mode", ["vulnerable", "secure"])
def test_ssti07_sandboxed_campaign(validator, mode):
    lab = LAB["SSTI-07"]
    validator.fresh(lab, mode)
    app = App("elena.rossi")
    legit = srcdoc(_campaign_preview(app, P.CAMPAIGN_LEGIT))
    assert "logo-email.png" in legit and "{{" not in legit
    probe = _campaign_preview(app, P.CAMPAIGN_SANDBOX_PROBE)
    assert alerts(probe), "the sandbox should refuse the map filter in both builds"
    page = _campaign_preview(app, P.CAMPAIGN_EXPLOIT)
    if mode == "vulnerable":
        assert TOKEN_RE.search(srcdoc(page))
        assert_solved(validator, lab)
    else:
        assert alerts(page) and ("doc-frame" not in page or not TOKEN_RE.search(srcdoc(page)))
        assert_unsolved(validator, lab)


# ----------------------------------------------------------------------------- SSTI-08 support macro (Jinja2)
def _macro_preview(app: App, body: str) -> str:
    r = app.post("/support/macros/1/preview", {"body": body}, csrf_from="/support/macros/1")
    assert r.status_code in (200, 422), r.status_code
    return r.text


@pytest.mark.parametrize("mode", ["vulnerable", "secure"])
def test_ssti08_support_macros(validator, mode):
    lab = LAB["SSTI-08"]
    validator.fresh(lab, mode)
    app = App("aisha.khan")
    legit = text_of(section(_macro_preview(app, P.MACRO_LEGIT), "macro-output"))
    assert "Kind regards" in legit and "{{" not in legit
    page = _macro_preview(app, P.MACRO_EXPLOIT)
    out = text_of(section(page, "macro-output"))
    if mode == "vulnerable":
        assert alerts(_macro_preview(app, P.MACRO_BLOCKED)), "the denylist should reject the obvious payload"
        assert TOKEN_RE.search(out), text_of(page)[:600]
        assert_solved(validator, lab)
    else:
        assert not TOKEN_RE.search(out) and alerts(page)
        assert_unsolved(validator, lab)


# ----------------------------------------------------------------------------- CI-01 pricing rule (Python eval)
def _pricing(app: App, formula: str) -> str:
    r = app.post("/pricing/rules/1/test", {"formula": formula, **P.PRICING_QUOTE}, csrf_from="/pricing/rules/1")
    assert r.status_code in (200, 422), r.status_code
    return r.text


@pytest.mark.parametrize("mode", ["vulnerable", "secure"])
def test_ci01_pricing_rule(validator, mode):
    lab = LAB["CI-01"]
    validator.fresh(lab, mode)
    app = App("marcus.lindqvist")
    assert "922.50" in result_title(_pricing(app, P.PRICING_LEGIT))
    page = _pricing(app, P.PRICING_EXPLOIT)
    if mode == "vulnerable":
        assert TOKEN_RE.search(result_title(page)), result_title(page)
        assert_solved(validator, lab)
    else:
        assert not TOKEN_RE.search(text_of(section(page, "rule-result")))
        assert_unsolved(validator, lab)


# ----------------------------------------------------------------------------- CI-02 form validation (Node)
def _rule_test(app: App, rule: str, value: str = "Kestrel") -> str:
    r = app.post(f"/workflows/forms/{P.FORM_ID}/fields/{P.FIELD_ID}/test",
                 {"validation_rule": rule, "value": value, "country": "GB"},
                 csrf_from=f"/workflows/forms/{P.FORM_ID}?field={P.FIELD_ID}")
    assert r.status_code in (200, 422), r.status_code
    return r.text


@pytest.mark.parametrize("mode", ["vulnerable", "secure"])
def test_ci02_validation_rule(validator, mode):
    lab = LAB["CI-02"]
    validator.fresh(lab, mode)
    app = App("priya.raman")
    assert "true" in result_title(_rule_test(app, P.RULE_LEGIT))
    assert "false" in result_title(_rule_test(app, P.RULE_LEGIT, value="K"))
    page = _rule_test(app, P.RULE_EXPLOIT)
    if mode == "vulnerable":
        assert TOKEN_RE.search(result_title(page)), result_title(page)
        assert_solved(validator, lab)
    else:
        assert not TOKEN_RE.search(text_of(section(page, "rule-result")))
        assert_unsolved(validator, lab)


# ----------------------------------------------------------------------------- CI-03 calculated column (PHP)
def _generate(app: App, formula: str) -> str:
    page = app.get(f"/reports/generate?report={P.REPORT_ID}").text
    layout = re.search(r'<select name="layout_id"[^>]*>.*?<option value="(\d+)"', page, re.S)
    r = app.post("/reports/generate", {"report": str(P.REPORT_ID), "layout_id": layout.group(1) if layout else "",
                                       "status": "all", "columns[0][label]": "Check", "columns[0][formula]": formula},
                 csrf_from=f"/reports/generate?report={P.REPORT_ID}")
    assert r.status_code in (200, 422), r.status_code
    return r.text


@pytest.mark.parametrize("mode", ["vulnerable", "secure"])
def test_ci03_report_formula(validator, mode):
    lab = LAB["CI-03"]
    validator.fresh(lab, mode)
    app = App("leo.martins")
    legit = _generate(app, P.FORMULA_LEGIT)
    cells = [text_of(c).strip() for c in re.findall(r'<td class="calc[^"]*">(.*?)</td>', legit, re.S)]
    assert cells and all(re.fullmatch(r"[0-9.,£€$ -]+", c) for c in cells[:5]), cells[:5]
    page = _generate(app, P.FORMULA_EXPLOIT)
    calc = " ".join(re.findall(r'<td class="calc[^"]*">(.*?)</td>', page, re.S))
    if mode == "vulnerable":
        assert TOKEN_RE.search(calc), text_of(page)[:600]
        assert_solved(validator, lab)
    else:
        assert not TOKEN_RE.search(calc) and alerts(page)
        assert_unsolved(validator, lab)


# ----------------------------------------------------------------------------- CI-04 approval routing (SpEL)
def _routing(app: App, condition: str) -> str:
    r = app.post("/workflows/rules/test", {"condition": condition, **P.ROUTING_REQUEST}, csrf_from="/workflows/rules")
    assert r.status_code in (200, 422), r.status_code
    return r.text


@pytest.mark.parametrize("mode", ["vulnerable", "secure"])
def test_ci04_approval_condition(validator, mode):
    lab = LAB["CI-04"]
    validator.fresh(lab, mode)
    app = App("priya.raman")
    assert "true" in result_title(_routing(app, P.CONDITION_LEGIT)).lower()
    page = _routing(app, P.CONDITION_EXPLOIT)
    if mode == "vulnerable":
        assert TOKEN_RE.search(result_title(page)), result_title(page)
        assert_solved(validator, lab)
    else:
        assert not TOKEN_RE.search(text_of(section(page, "rule-result")))
        assert_unsolved(validator, lab)


# ----------------------------------------------------------------------------- CI-05 automation (multi-stage)
def _create_automation(builder: App, script: str) -> int:
    r = builder.post("/admin/automation", {"name": "Payment reconciliation hook", "trigger_event": "invoice.paid",
                                           "description": "Tag and notify finance when an invoice is paid in full.",
                                           "script": script},
                     csrf_from="/admin/automation", allow_redirects=False)
    assert r.status_code in (302, 303), (r.status_code, alerts(r.text))
    return int(re.search(r"/admin/automation/(\d+)", r.headers["Location"]).group(1))


def _activate(builder: App, admin: App, automation_id: int) -> None:
    page = f"/admin/automation/{automation_id}"
    builder.post(f"{page}/request-activation", {}, csrf_from=page)
    admin.post(f"{page}/approve", {}, csrf_from=page)
    assert re.search(r"<dt>Status</dt><dd>[^<]*<[^>]*>\s*Active", admin.get(page).text) or \
        "Active" in text_of(admin.get(page).text), "the automation was not activated"


def _pay(finance: App, invoice: str) -> None:
    page = finance.get(f"/invoices/{invoice}").text
    amount = re.search(r'<form[^>]*id="payment-form".*?name="amount" value="([^"]+)"', page, re.S).group(1)
    method = re.search(r'<select name="method"><option>([^<]+)</option>', page).group(1)
    r = finance.post(f"/invoices/{invoice}/payments", {"amount": amount, "method": method, "reference": "BACS 77120"},
                     csrf_from=f"/invoices/{invoice}")
    assert r.status_code == 200, r.status_code


def _run_log(builder: App, automation_id: int, timeout: float = 30) -> tuple[str, str]:
    deadline = time.time() + timeout
    while time.time() < deadline:
        page = builder.get(f"/admin/automation/{automation_id}").text
        rows = re.findall(r'<tr data-run-id="(\d+)">(.*?)</tr>', section(page, "runs") or page, re.S)
        for run_id, row in rows:
            status = text_of(re.search(r'<td class="status">(.*?)</td>', row, re.S).group(1)).strip()
            if status.lower() not in ("queued", "running"):
                log = builder.get(f"/admin/automation/{automation_id}/runs/{run_id}").text
                return status, text_of(section(log, "run-log"))
        time.sleep(1)
    raise AssertionError("the automation did not run")


@pytest.mark.parametrize("mode", ["vulnerable", "secure"])
def test_ci05_automation_multistage(validator, mode):
    lab = LAB["CI-05"]
    validator.fresh(lab, "vulnerable")          # stage 1 happens while the scripting interface accepts JavaScript
    builder, admin, finance = App("priya.raman"), App("dana.okafor"), App("marcus.lindqvist")
    automation_id = _create_automation(builder, P.AUTOMATION_EXPLOIT)
    _activate(builder, admin, automation_id)
    assert not validator.lab(lab).get("solved")      # writing and approving the script solves nothing yet
    if mode == "secure":
        validator.mode(lab, "secure")
    _pay(finance, P.PAY_INVOICE)                     # invoice.paid -> jobs runs every active automation
    status, log = _run_log(builder, automation_id)
    if mode == "vulnerable":
        assert TOKEN_RE.search(log), log[:600]
        assert_solved(validator, lab, timeout=30)
    else:
        assert not TOKEN_RE.search(log) and "failed" in status.lower(), (status, log[:400])
        assert_unsolved(validator, lab)
        # the patched build's syntax check refuses the escape outright, while legitimate scripts still validate
        page = f"/admin/automation/{automation_id}"
        bad = builder.post(f"{page}/validate", {"script": P.AUTOMATION_EXPLOIT}, csrf_from=page).text
        good = builder.post(f"{page}/validate", {"script": P.AUTOMATION_LEGIT}, csrf_from=page).text
        assert "alert-error" in section(bad, "lint-result"), text_of(section(bad, "lint-result"))
        assert "Script is valid" in text_of(section(good, "lint-result"))
