"""Very Hard and Insane REST API labs (REST-VH-01 … REST-INS-04), end to end through the gateway.

Each lab's reference solution (labs/<id>/solution.py, Python standard library only) is run as a learner runs it:
  * vulnerable build, fresh reset: the script exits 0 and the lab is solved (REST-VH-02 submits the password it
    extracted on the dashboard, the way the lab page's form does);
  * secure build, fresh reset: the script stops with BLOCKED at the step the patched build fixes, exits 1, and the
    lab stays unsolved;
  * Insane chains: the intermediate secret is taken from the vulnerable build, then only the mode is switched (the
    seed is kept): the later steps still work as ordinary features, and the key step is blocked;
  * both builds: the legitimate calls behave the same.
Plus the API surface in front of the labs: the firewall's rules and answers, content types, the OPTIONS and Link
headers, the partner and service-account authentication, and what the documents and the Developers page leave out.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import importlib.util
import json
import re
import subprocess
import sys
import time

import pytest
import requests

from conftest import ACADEMY, APP, LABS_DIR, PASSWORD, TIMEOUT, App
from test_api_labs import Api

API = APP + "/api"
LAB = {
    "REST-VH-01": "api-rest-vh-legacy-dialect", "REST-VH-02": "api-rest-vh-status-oracle",
    "REST-VH-03": "api-rest-vh-routing-reflection", "REST-VH-04": "api-rest-vh-automation-import",
    "REST-INS-01": "api-rest-ins-partner-pricing", "REST-INS-02": "api-rest-ins-signed-exports",
    "REST-INS-03": "api-rest-ins-ledger-session", "REST-INS-04": "api-rest-ins-signed-automation",
}
# The step at which each solution stops on a freshly reset patched build.
SECURE_STEP = {"REST-VH-01": 3, "REST-VH-02": 3, "REST-VH-03": 3, "REST-VH-04": 2,
               "REST-INS-01": 1, "REST-INS-02": 2, "REST-INS-03": 1, "REST-INS-04": 2}
TOKEN_RE = re.compile(r"\b[0-9a-f]{32}\b")
_SOLUTIONS: dict[str, object] = {}


@pytest.fixture(scope="module", autouse=True)
def back_to_vulnerable(validator):
    yield
    for lab_id in LAB.values():
        validator.mode(lab_id, "vulnerable")
        validator.reset(lab_id)


def assert_solved(validator, lab_id: str, timeout: float = 20) -> dict:
    state = validator.wait_solved(lab_id, timeout)
    assert state.get("solved"), f"{lab_id} not solved: {state.get('activity')}"
    return state


def assert_unsolved(validator, lab_id: str) -> dict:
    state = validator.settle(lab_id)
    assert not state.get("solved"), f"{lab_id} was solved on the patched build: {state.get('evidence')}"
    return state


def solution(lab_id: str):
    """The lab's solution.py as a module, to run single steps of a chain."""
    if lab_id not in _SOLUTIONS:
        spec = importlib.util.spec_from_file_location(f"solution_{lab_id.replace('-', '_')}",
                                                      LABS_DIR / lab_id / "solution.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _SOLUTIONS[lab_id] = module
    return _SOLUTIONS[lab_id]


def run_solution(validator, code: str) -> subprocess.CompletedProcess:
    lab_id = LAB[code]
    args = [sys.executable, str(LABS_DIR / lab_id / "solution.py"), "--app", APP]
    if code == "REST-VH-01":
        a, b = validator.lab(lab_id)["challenge"]["operands"]
        args += ["--operands", str(a), str(b)]
    if code == "REST-VH-02":
        args += ["--academy", ACADEMY]
    started = time.time()
    run = subprocess.run(args, capture_output=True, text=True, timeout=300, stdin=subprocess.DEVNULL)
    assert time.time() - started < 300
    return run


# ----------------------------------------------------------------------------- the reference solutions
@pytest.mark.parametrize("code", list(LAB))
def test_solution_solves_the_vulnerable_build(validator, code):
    lab_id = LAB[code]
    validator.fresh(lab_id, "vulnerable")
    run = run_solution(validator, code)
    assert run.returncode == 0, run.stdout + run.stderr
    assert "OBJECTIVE:" in run.stdout and "BLOCKED" not in run.stdout
    state = assert_solved(validator, lab_id)
    assert state["mode"] == "vulnerable"
    if code not in ("REST-VH-01", "REST-VH-02"):                       # the node token, printed by the script
        assert TOKEN_RE.search(run.stdout.split("OBJECTIVE:")[1])


@pytest.mark.parametrize("code", list(LAB))
def test_solution_is_blocked_on_the_secure_build(validator, code):
    lab_id = LAB[code]
    validator.fresh(lab_id, "secure")
    run = run_solution(validator, code)
    assert run.returncode == 1, run.stdout + run.stderr
    assert f"BLOCKED at step {SECURE_STEP[code]}:" in run.stdout, run.stdout
    assert "OBJECTIVE:" not in run.stdout and not run.stderr.strip(), run.stderr
    state = assert_unsolved(validator, lab_id)
    if code == "REST-VH-02":
        assert state["submissions"]["attempts"] == 0


# ----------------------------------------------------------------------------- Insane: the key step on its own
def test_ins01_known_client_secret_still_meets_a_safe_formula(validator):
    lab_id, sol = LAB["REST-INS-01"], solution(LAB["REST-INS-01"])
    validator.fresh(lab_id, "vulnerable")
    secret = sol.step1_client_secret(sol.NexaFlow(APP, "elena.rossi", PASSWORD))
    validator.mode(lab_id, "secure")
    token = sol.step2_access_token(APP, secret)                       # the OAuth grant is an ordinary feature
    path = sol.step3_partner_document(APP, token)
    legit = sol.simulate(APP, token, path, "subtotal * 0.06 if quantity >= 100 else subtotal * 0.04")
    assert legit.status == 200 and legit.json()["discount"] == pytest.approx(legit.json()["subtotal"] * 0.06, abs=0.01)
    with pytest.raises(sol.Blocked, match=r"^step 4:"):
        sol.step4_node_token(APP, token, path)
    assert_unsolved(validator, lab_id)


def test_ins02_known_signing_key_still_renders_in_the_sandbox(validator):
    lab_id, sol = LAB["REST-INS-02"], solution(LAB["REST-INS-02"])
    validator.fresh(lab_id, "vulnerable")
    nf = sol.NexaFlow(APP, "leo.martins", PASSWORD)
    key = sol.step2_signing_key(nf, sol.step1_validate_route(nf))
    validator.mode(lab_id, "secure")
    template_id = sol.step3_signed_template(nf, key)                  # a correctly signed upload is accepted
    with pytest.raises(sol.Blocked, match=r"^step 4:"):
        sol.step4_node_token(nf, template_id)
    r = sol.render(nf, template_id)
    assert r.status == 422 and not TOKEN_RE.search(r.text)
    assert_unsolved(validator, lab_id)


def test_ins03_known_service_password_cannot_store_php(validator):
    lab_id, sol = LAB["REST-INS-03"], solution(LAB["REST-INS-03"])
    validator.fresh(lab_id, "vulnerable")
    nf = sol.NexaFlow(APP, "marcus.lindqvist", PASSWORD)
    password = sol.step1_service_password(nf)
    validator.mode(lab_id, "secure")
    session = sol.step2_session(nf, password)                         # service sessions are an ordinary feature
    with pytest.raises(sol.Blocked, match=r"^step 3: column audit"):
        sol.step3_store_columns(nf, session)
    view = nf.api("GET", "/api/v2/ledger/views/custom?limit=3")
    assert view.status == 200 and [c["name"] for c in view.json()["columns"]] == ["monthly_interest"]
    assert all("audit" not in row for row in view.json()["rows"])
    with pytest.raises(sol.Blocked, match=r"^step 4:"):
        sol.step4_node_token(nf)
    assert_unsolved(validator, lab_id)


def test_ins04_known_signing_key_runs_statements_only(validator):
    lab_id, sol = LAB["REST-INS-04"], solution(LAB["REST-INS-04"])
    validator.fresh(lab_id, "vulnerable")
    nf = sol.NexaFlow(APP, "priya.raman", PASSWORD)
    key = sol.step2_signing_key(nf, sol.step1_rule_test_route(nf))
    legit = _import_signed(nf, key, LEGIT_AUTOMATION)
    runs = {}
    for mode in ("vulnerable", "secure"):                             # a signed automation runs the same in both
        validator.mode(lab_id, mode)
        run = nf.api("POST", f"/api/v2/automations/{legit}/dry-run", {})
        assert run.status == 200 and run.json()["actions"] == LEGIT_ACTIONS, run.text
        assert len(run.json()["log"]) == 1 and run.json()["log"][0].startswith("Payment of "), run.text
        runs[mode] = {k: v for k, v in run.json().items() if k in ("log", "actions", "signed")}
    assert runs["secure"] == runs["vulnerable"]
    automation_id = sol.step3_import_signed(nf, key)                  # a correctly signed import is accepted
    with pytest.raises(sol.Blocked, match=r"^step 4:"):
        sol.step4_node_token(nf, automation_id)
    assert_unsolved(validator, lab_id)


# ----------------------------------------------------------------------------- legitimate use, both builds
LEGIT_AUTOMATION = ("log(`Payment of ${record.amount} ${record.currency} received for ${record.invoice_number}`);\n"
                    "actions.tag('partner-paid');\nif (record.amount >= 1000000) actions.notify('cfo', 'large-payment');")
LEGIT_ACTIONS = [{"type": "tag", "tag": "partner-paid"}]


def _import_signed(nf, key: str, script: str) -> str:
    signature = hmac.new(key.encode(), script.encode(), hashlib.sha256).hexdigest()
    status, page = nf.post_form("/automation/partner-automations", {
        "name": "Partner paid", "event": "invoice.paid", "script": script, "signature": signature})
    match = re.search(r"imported as (sig_[0-9a-f]{8})", page)
    assert match, (status, page[-2000:])
    return match.group(1)


def _dry_run(api: Api, body, content_type: str = "application/merge-patch+json") -> requests.Response:
    while True:
        r = api.post("/v3/notifications/dry-run", data=json.dumps(body), headers={"Content-Type": content_type})
        if r.status_code != 429:
            return r
        time.sleep(int(r.headers.get("Retry-After") or 5))


def _export(steps: list[dict], name: str = "Close paid invoices") -> dict:
    bundle = {"name": name, "event": "invoice.paid", "steps": steps}
    return {"format": "nexaflow.automation-export", "version": 2,
            "bundle": base64.b64encode(json.dumps(bundle).encode()).decode()}


def legit_vh01():
    api = Api("tom.becker")
    standard = api.post("/v3/partner/messages/render", json={
        "template": "invoice-issued", "body": "Hi {customer.first_name}, invoice {invoice.number} is ready."})
    assert standard.status_code == 200 and standard.json()["dialect"] == "standard"
    first = re.search(r"<p>Hi (\w+), invoice INV-2026-\d+ is ready\.</p>", standard.json()["html"])
    assert first, standard.json()["html"]
    for kw in ({"json": {"template": "invoice-issued", "body": "Hi [[ customer.first_name ]]"}},
               {"data": "<message><template>invoice-issued</template><body>Hi [[ customer.first_name ]]</body>"
                        "</message>", "headers": {"Content-Type": "application/xml"}}):
        headers = {"X-Template-Dialect": "legacy", **kw.pop("headers", {})}
        legacy = api.post("/v3/partner/messages/render", headers=headers, **kw)
        assert legacy.status_code == 200 and legacy.json()["dialect"] == "legacy", legacy.text
        assert f"<p>Hi {first.group(1)}</p>" in legacy.json()["html"]


def legit_vh02():
    api = Api("priya.raman")
    saved = _dry_run(api, {})
    assert saved.status_code == 204 and saved.content == b"" and saved.headers.get("X-RateLimit-Limit") == "120"
    subject = _dry_run(api, {"subject": "Approval needed: {{ request.number }}", "body": None})
    assert subject.status_code == 204
    empty = _dry_run(api, {"body": "{% if request.amount > 1000000000 %}Escalate{% endif %}"})
    assert empty.status_code == 422 and empty.content == b""


def legit_vh03():
    api = Api("priya.raman")
    r = api.post("/v3/routing/rules:test", json={"request": "PR-2026-0042", "when": {"all": [
        {"expr": "amount > 25000"}, {"expr": "costCenter matches 'FIN-.*' or department == 'Finance'"}]}})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["request"] == "PR-2026-0042" and body["combinator"] == "all"
    assert [c["path"] for c in body["conditions"]] == ["when.all[0].expr", "when.all[1].expr"]
    assert all(isinstance(c["value"], bool) and c["met"] == c["value"] for c in body["conditions"])
    assert body["matched"] == all(c["value"] for c in body["conditions"])


def legit_vh04():
    api = Api("priya.raman")
    imported = api.post("/v2/automations/import", json=_export([
        {"type": "set", "field": "collection_status", "value": "closed"}, {"type": "tag", "tag": "paid-in-full"}]))
    assert imported.status_code == 201 and imported.json()["id"].startswith("imp_"), imported.text
    run = api.post(f"/v2/automations/{imported.json()['id']}/dry-run", json={})
    assert run.status_code == 200 and run.json()["actions"] == [
        {"type": "set", "field": "collection_status", "value": "closed"}, {"type": "tag", "tag": "paid-in-full"}]
    assert run.json()["record"]["collection_status"] == "closed"


def legit_ins01():
    sol = solution(LAB["REST-INS-01"])
    nf = sol.NexaFlow(APP, "elena.rossi", PASSWORD)
    welcome = sol.preview(nf, "Welcome {{ partner.contact_name }} to the {{ portal.name }}. "
                              "Client {{ portal.oauth.client_id }} at {{ portal.oauth.token_url }}.")
    assert "to the Kestrel Ridge Partner Portal." in welcome and "Client kr-partner-portal at /api/v2/oauth/token" \
        in welcome, welcome
    index = requests.get(API + "/v2/partner", timeout=TIMEOUT)
    assert index.status_code == 200 and "/api/v2/oauth/token" in index.json()["authentication"]
    wrong = requests.post(API + "/v2/oauth/token", data={"grant_type": "client_credentials",
                                                         "client_id": "kr-partner-portal", "client_secret": "0" * 24},
                          timeout=TIMEOUT)
    assert wrong.status_code == 401 and wrong.json()["error"] == "invalid_client"


def legit_ins02():
    api = Api("leo.martins")
    exports = api.get("/v2/exports")
    assert exports.status_code == 200 and "patterns:validate" in exports.headers.get("Link", "")
    assert exports.json()["settings"]["signing_key"] == "********"
    assert api.post("/v2/exports/patterns:validate", json={
        "pattern": "{{ report.slug }}-{{ period }}.{{ exports.format }}"}).status_code == 200
    assert api.post("/v2/exports/patterns:validate", json={"pattern": "{{ report.name }}.csv"}).status_code == 422
    templates = api.get("/v2/exports/templates")
    assert templates.status_code == 200
    published = next(t for t in templates.json()["templates"] if t["id"] == "et_0c5a71e2")
    assert published["signed"] is True
    r = api.post("/v2/exports/et_0c5a71e2/render", json={"report": 1})
    assert r.status_code == 200 and r.json()["signed"] is True, r.text
    assert r.json()["content"].startswith("invoice_number,customer,issue_date,due_date,status,total\nINV-2026-")


def legit_ins03():
    sol = solution(LAB["REST-INS-03"])
    nf = sol.NexaFlow(APP, "marcus.lindqvist", PASSWORD)
    letter = sol.letter(nf, "Dear {{ customer.contact_name }}, invoice {{ invoice.number }} is overdue. "
                            "Ledger {{ tenant.settings.ledger_service.status }}.")
    assert "invoice INV-2026-" in letter and "Ledger connected." in letter, letter
    view = Api("marcus.lindqvist").get("/v2/ledger/views/custom", params={"limit": 5})
    assert view.status_code == 200 and len(view.json()["rows"]) == 5
    assert all(row["invoice_number"].startswith("INV-2026-") for row in view.json()["rows"])


def legit_ins04():
    api = Api("priya.raman")
    rules = api.get("/v2/forms/1/rules")
    assert rules.status_code == 200 and rules.json()["form"]["integration"]["signingKey"] == "********"
    for rule, value, valid in (("value.startsWith('GB') && value.length === 22", "GB29NWBK60161331926819", True),
                               ("value.startsWith('GB') && value.length === 22", "FR7630006000011234567890189", False),
                               ("matches(value, 'IBAN')", "GB29NWBK60161331926819", True),
                               ("value.trim().length >= 3", " a ", False)):
        r = api.post("/v2/forms/1/rules:test", json={"rule": rule, "value": value})
        assert r.status_code == 200 and r.json() == {"valid": valid}, (rule, value, r.text)


LEGIT = {"REST-VH-01": legit_vh01, "REST-VH-02": legit_vh02, "REST-VH-03": legit_vh03, "REST-VH-04": legit_vh04,
         "REST-INS-01": legit_ins01, "REST-INS-02": legit_ins02, "REST-INS-03": legit_ins03,
         "REST-INS-04": legit_ins04}


@pytest.mark.parametrize("mode", ["vulnerable", "secure"])
@pytest.mark.parametrize("code", list(LAB))
def test_legitimate_use_works_on_both_builds(validator, code, mode):
    lab_id = LAB[code]
    validator.fresh(lab_id, mode)
    LEGIT[code]()
    assert_unsolved(validator, lab_id)


# ----------------------------------------------------------------------------- the API surface in front of the labs
def _blocked(r: requests.Response, rule: str) -> None:
    assert r.status_code == 403 and r.headers.get("X-Firewall-Rule") == rule, (r.status_code, r.text)
    assert r.json()["error"] == {"code": "request_blocked", "rule": rule,
                                 "message": f"The request was blocked by the API firewall (rule {rule})."}


@pytest.mark.parametrize("body, rule", [
    ("{{ 7*7 }}", "PM-1001"), ("{% if 1 %}x{% endif %}", "PM-1002"), ("{# note #}", "PM-1003"),
    ("｛｛ 7*7 ｝｝", "PM-1001"), ("x" * 241, "PM-LEN")])
def test_v3_partner_firewall(body, rule):
    api = Api("tom.becker")
    _blocked(api.post("/v3/partner/messages/render", json={"template": "invoice-issued", "body": body}), rule)
    _blocked(api.post("/v3/partner/messages/render", json={"template": "invoice-issued", "nested": {"a": [body]}}),
             rule)


def test_v3_partner_firewall_reads_every_format():
    api = Api("tom.becker")
    xml = "<message><template>invoice-issued</template><body>&#123;&#123; 7*7 }}</body></message>"
    _blocked(api.post("/v3/partner/messages/render", data=xml, headers={"Content-Type": "application/xml"}),
             "PM-1001")
    _blocked(api.post("/v3/partner/messages/render", data={"template": "invoice-issued", "body": "{{ 7*7 }}"}),
             "PM-1001")
    _blocked(api.post("/v1/partner/messages/render", json={"template": "invoice-issued", "body": "{{ 7*7 }}"}),
             "PM-1001")
    bad = api.post("/v3/partner/messages/render", json={"template": "invoice-issued", "body": "x"},
                   headers={"X-Template-Dialect": "jinja"})
    assert bad.status_code == 400 and bad.json()["error"]["field"] == "X-Template-Dialect"


def test_the_dialect_header_is_documented_only_in_v1():
    v1 = requests.get(API + "/v1/openapi.json", timeout=TIMEOUT).json()
    header = v1["paths"]["/partner/messages/render"]["post"]["parameters"][0]
    assert header["name"] == "X-Template-Dialect" and header["schema"]["enum"] == ["standard", "legacy"]
    for doc in ("/v3/openapi.json", "/openapi.json"):
        assert "X-Template-Dialect" not in requests.get(API + doc, timeout=TIMEOUT).text
    v1_route = Api("tom.becker").post("/v1/partner/messages/render", json={"template": "invoice-issued"})
    assert v1_route.status_code == 200 and v1_route.headers.get("Deprecation") == "true"
    assert "/api/v3/partner/messages/render" in v1_route.headers.get("Link", "")


@pytest.mark.parametrize("body, rule", [
    ("{{ tenant.mail_relay.password }}", "NF-2001"), ("{{ tenant.mail_RELAY }}", "NF-2002"),
    ("{{ tenant['x'] }}", "NF-2003"), ("{{ tenant.__class__ }}", "NF-2004"), ("x" * 201, "NF-LEN")])
def test_v3_dry_run_firewall(body, rule):
    _blocked(_dry_run(Api("priya.raman"), {"body": body}), rule)


def test_v3_dry_run_takes_merge_patches_only():
    api = Api("priya.raman")
    r = _dry_run(api, {"body": "Hello"}, "application/json")
    assert r.status_code == 415 and "application/merge-patch+json" in r.json()["error"]["message"]
    for content_type in ("application/x-www-form-urlencoded", "text/plain"):
        assert _dry_run(api, {"body": "Hello"}, content_type).status_code == 415
    other = _dry_run(api, {"recipients": "everyone"})
    assert other.status_code == 400 and other.json()["error"]["field"] == "recipients"
    wrong = _dry_run(api, {"body": 7})
    assert wrong.status_code == 400 and wrong.json()["error"]["field"] == "body"


@pytest.mark.parametrize("expr, rule", [
    ("T(java.lang.Math).max(1, 2)", "RT-3001"), ("t (java.lang.Math).max(1, 2)", "RT-3001"),
    ("''.getClass().forName('java.lang.Math')", "RT-3002"), ("'Run time'.length()", "RT-3003"),
    ("'process builder'.length()", "RT-3004"), ("'EXEC'.length()", "RT-3005"), ("new java.io.File('/')", "RT-3006"),
    ("amount > " + "1" * 500, "RT-LEN")])
def test_v3_routing_firewall(expr, rule):
    _blocked(Api("priya.raman").post("/v3/routing/rules:test", json={"when": {"any": [{"expr": expr}]}}), rule)


def test_v3_routing_rule_shape():
    api = Api("priya.raman")
    for when in ({"expr": "amount > 1"}, {"all": []}, {"all": [{"expr": "amount > 1"}], "any": []},
                 {"none": [{"expr": "amount > 1"}]}, {"all": [{"expr": "x", "extra": 1}]}):
        r = api.post("/v3/routing/rules:test", json={"when": when})
        assert r.status_code == 400, (when, r.text)
    missing = api.post("/v3/routing/rules:test", json={"request": "PR-1999-0001", "when": {"all": [{"expr": "true"}]}})
    assert missing.status_code == 404


def test_automation_import_checks_the_export_file():
    api = Api("priya.raman")
    for body, field in (({"format": "zip", "version": 2, "bundle": "e30="}, "format"),
                        ({"format": "nexaflow.automation-export", "version": 3, "bundle": "e30="}, "version"),
                        ({"format": "nexaflow.automation-export", "version": 2, "bundle": "%%%"}, "bundle"),
                        (_export([{"type": "shell", "command": "x"}]), "bundle.steps[0]")):
        r = api.post("/v2/automations/import", json=body)
        assert r.status_code == 400 and r.json()["error"]["field"] == field, (body, r.text)
    assert api.post("/v2/automations/imp_00000000/dry-run", json={}).status_code == 422
    assert api.post("/v2/automations/wf_1/dry-run", json={}).status_code == 404
    assert Api("leo.martins").post("/v2/automations/import", json=_export([{"type": "tag", "tag": "x"}])) \
        .status_code == 403


def test_partner_api_takes_partner_tokens_only():
    doc = requests.get(API + "/v2/partner/openapi.json", timeout=TIMEOUT)
    assert doc.status_code == 401 and doc.headers.get("WWW-Authenticate", "").startswith("Bearer")
    keyed = Api("elena.rossi").get("/v2/partner/openapi.json")
    assert keyed.status_code == 403 and keyed.json()["error"]["code"] == "partner_token_required"
    bogus = requests.post(API + "/v2/partner/quotes:simulate", headers={"Authorization": "Bearer nfp_" + "0" * 32},
                          json={"customer": "KRD-10053", "lines": [{"sku": "KR-1001", "quantity": 1}]}, timeout=TIMEOUT)
    assert bogus.status_code == 401 and bogus.json()["error"]["code"] == "invalid_token"
    for doc in ("/openapi.json", "/v3/openapi.json", "/v1/openapi.json"):
        text = requests.get(API + doc, timeout=TIMEOUT).text
        assert "quotes:simulate" not in text and "/oauth/token" not in text, doc


def test_ledger_service_routes_are_v1_only():
    v1 = requests.get(API + "/v1/openapi.json", timeout=TIMEOUT).json()
    assert {"/service-sessions", "/ledger/columns"} <= set(v1["paths"])
    v2 = requests.get(API + "/openapi.json", timeout=TIMEOUT).json()
    assert "/service-sessions" not in v2["paths"] and "/ledger/columns" not in v2["paths"]
    wrong = requests.post(API + "/v1/service-sessions", json={"account": "svc-ledger", "password": "0" * 20},
                          timeout=TIMEOUT)
    assert wrong.status_code == 401 and wrong.json()["error"]["code"] == "invalid_credentials"
    column = {"name": "interest", "formula": "{balance} * 0.02"}
    put = requests.put(API + "/v1/ledger/columns", json=column, timeout=TIMEOUT)
    assert put.status_code == 405 and put.headers.get("Allow") == "GET, POST"
    no_session = requests.post(API + "/v1/ledger/columns", json=column, timeout=TIMEOUT,
                               headers={"X-HTTP-Method-Override": "PUT"})
    assert no_session.status_code == 401 and "service-sessions" in no_session.json()["error"]["message"]
    bad_session = requests.post(API + "/v1/ledger/columns", json=column, timeout=TIMEOUT,
                                headers={"X-HTTP-Method-Override": "PUT", "X-Service-Session": "lss_" + "0" * 32})
    assert bad_session.status_code == 401 and bad_session.json()["error"]["code"] == "invalid_session"


def test_undocumented_routes_are_announced_by_headers_only():
    exports = Api("leo.martins").get("/v2/exports")
    assert exports.headers["Link"] == ('</api/v2/exports/patterns:validate>; '
                                       'rel="https://api.nexaflow.example/rels/validate-pattern"')
    options = Api("priya.raman").request("OPTIONS", "/v2/forms/1/rules")
    assert options.status_code == 204 and options.headers.get("Allow") == "GET"
    assert options.headers["Link"].startswith('</api/v2/forms/1/rules:test>; '
                                              'rel="https://api.nexaflow.example/rels/rule-test"')
    assert "Link" not in Api("priya.raman").request("OPTIONS", "/v2/forms").headers
    for doc in ("/openapi.json", "/v3/openapi.json", "/v1/openapi.json"):
        text = requests.get(API + doc, timeout=TIMEOUT).text
        assert "patterns:validate" not in text and "/rules:test" not in text.replace("/routing/rules:test", ""), doc


def test_developers_page_lists_no_way_in():
    page = App("priya.raman").get("/developers").text
    for hidden in ("X-Template-Dialect", "patterns:validate", "quotes:simulate", "/api/v2/partner", "oauth",
                   "service-sessions", "ledger/columns", "X-Service-Session", "signingKey", "signing_key"):
        assert hidden not in page, hidden
    assert not re.search(r"forms/[^\s<]*rules:test", page)
