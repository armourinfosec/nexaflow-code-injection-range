"""Very Hard and Insane GraphQL labs (GQL-VH-01 … GQL-INS-04), end to end through the gateway.

Each lab's reference solution (labs/<id>/solution.py, Python standard library only) is run as a learner runs it:
  * vulnerable build, fresh reset: the script exits 0 and the lab is solved (GQL-VH-02 submits the relay password
    it extracted through the notifications API's batches on the dashboard, the way the lab page's form does);
  * secure build, fresh reset: the script stops with BLOCKED at the step the patched build fixes, exits 1, and the
    lab stays unsolved;
  * Insane chains: the intermediate secret is taken from the vulnerable build, then only the mode is switched (the
    seed is kept): the later steps still work as ordinary features, and the key step is blocked;
  * both builds: the legitimate calls behave the same.
Plus the GraphQL surface in front of the labs (the request rules, the theme scanner, the notifications API's
limits and batches, the schemas a token or a delegation opens, the signed inbound events route, what the
Developers page leaves out) and, over all 24 Very Hard and Insane labs of the three APIs, the shape the plan
gives them: levels per API, the rules each Very Hard lab meets, the Insane chains, techniques and engines.
"""
from __future__ import annotations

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

from conftest import ACADEMY, APP, ERP_KEY_RE, LABS_DIR, PASSWORD, TIMEOUT, TOKEN_RE, App, manifests
from test_graphql_labs import GRAPHQL, Gql, data, error

NOTIFICATIONS = APP + "/graphql/notifications"
LAB = {
    "GQL-VH-01": "api-gql-vh-square-syntax", "GQL-VH-02": "api-gql-vh-batched-oracle",
    "GQL-VH-03": "api-gql-vh-literal-escapes", "GQL-VH-04": "api-gql-vh-theme-snippets",
    "GQL-INS-01": "api-gql-ins-shared-dashboards", "GQL-INS-02": "api-gql-ins-helpdesk-integration",
    "GQL-INS-03": "api-gql-ins-inbound-events", "GQL-INS-04": "api-gql-ins-delegated-routing",
}
# The step at which each solution stops on a freshly reset patched build.
SECURE_STEP = {"GQL-VH-01": 3, "GQL-VH-02": 2, "GQL-VH-03": 3, "GQL-VH-04": 2,
               "GQL-INS-01": 1, "GQL-INS-02": 1, "GQL-INS-03": 1, "GQL-INS-04": 1}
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
    if code == "GQL-VH-01":
        a, b = validator.lab(lab_id)["challenge"]["operands"]
        args += ["--operands", str(a), str(b)]
    if code == "GQL-VH-02":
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
    objective = run.stdout.split("OBJECTIVE:")[1]
    if code == "GQL-VH-03":
        assert ERP_KEY_RE.search(objective)
    elif code not in ("GQL-VH-01", "GQL-VH-02"):                      # the node token, printed by the script
        assert TOKEN_RE.search(objective)


@pytest.mark.parametrize("code", list(LAB))
def test_solution_is_blocked_on_the_secure_build(validator, code):
    lab_id = LAB[code]
    validator.fresh(lab_id, "secure")
    run = run_solution(validator, code)
    assert run.returncode == 1, run.stdout + run.stderr
    assert f"BLOCKED at step {SECURE_STEP[code]}:" in run.stdout, run.stdout
    assert "OBJECTIVE:" not in run.stdout and not run.stderr.strip(), run.stderr
    state = assert_unsolved(validator, lab_id)
    if code == "GQL-VH-02":
        assert state["submissions"]["attempts"] == 0


# ----------------------------------------------------------------------------- Insane: the key step on its own
def test_ins01_known_share_secret_imports_dashboards_with_safe_formulas(validator):
    lab_id, sol = LAB["GQL-INS-01"], solution(LAB["GQL-INS-01"])
    validator.fresh(lab_id, "vulnerable")
    nf = sol.NexaFlow(APP, "leo.martins", PASSWORD)
    secret = sol.step1_share_secret(nf)
    validator.mode(lab_id, "secure")
    dashboard_id = sol.step2_signed_import(nf, secret)                 # a correctly signed import is accepted
    with pytest.raises(sol.Blocked, match=r"^step 3:"):
        sol.step3_node_token(nf, dashboard_id)
    r = sol.view(nf, dashboard_id)
    assert error(_as_requests(r)) == ("INVALID_FORMULA", "Widget 'Node': the formula is not valid.")
    assert not TOKEN_RE.search(r.text)
    legit = _signed_dashboard(nf, secret, "{paid_total} / {invoice_total} * 100")
    shown = data(_as_requests(sol.view(nf, legit)))["sharedDashboard"]
    assert shown["signed"] is True and isinstance(shown["widgets"][0]["value"], (int, float))
    assert_unsolved(validator, lab_id)


def test_ins02_known_integration_token_renders_in_the_sandbox(validator):
    lab_id, sol = LAB["GQL-INS-02"], solution(LAB["GQL-INS-02"])
    validator.fresh(lab_id, "vulnerable")
    nf = sol.NexaFlow(APP, "aisha.khan", PASSWORD)
    token = sol.step1_integration_token(nf)
    validator.mode(lab_id, "secure")
    template_id = sol.step2_integration_schema(nf, token)              # the integration schema and store still work
    with pytest.raises(sol.Blocked, match=r"^step 3:"):
        sol.step3_node_token(nf, token, template_id)
    r = sol.preview(nf, token, template_id)
    assert r.json()["errors"][0]["extensions"]["code"] == "RENDER_FAILED" and not TOKEN_RE.search(r.text)
    legit = sol.store(nf, token, "billing-reply", sol.LEGIT_REPLY)
    text = sol.preview(nf, token, legit).json()["data"]["replyTemplatePreview"]["text"]
    assert text.startswith("Hi ") and "thanks for contacting us about" in text and text.endswith("Aisha")
    assert_unsolved(validator, lab_id)


def test_ins03_known_signing_secret_replays_statements_only(validator):
    lab_id, sol = LAB["GQL-INS-03"], solution(LAB["GQL-INS-03"])
    validator.fresh(lab_id, "vulnerable")
    nf = sol.NexaFlow(APP, "priya.raman", PASSWORD)
    secret = sol.step1_signing_secret(nf)
    validator.mode(lab_id, "secure")
    event_id = sol.step2_signed_event(nf, secret)                      # a correctly signed event is accepted
    with pytest.raises(sol.Blocked, match=r"^step 3:"):
        sol.step3_node_token(nf, event_id)
    r = sol.replay(nf, event_id)
    assert r.json()["errors"][0]["message"] == "The transform uses statements the automation language does not support."
    runs = {}
    for mode in ("vulnerable", "secure"):                               # a statement transform replays the same
        validator.mode(lab_id, mode)
        posted, _ = sol.post_event(nf, secret, LEGIT_TRANSFORM, reference=f"ERP-{mode}")
        assert posted.status == 202, posted.text
        replayed = sol.replay(nf, posted.json()["id"]).json()["data"]["replayInboundEvent"]
        runs[mode] = (replayed["log"], replayed["actions"])
        assert runs[mode][0] == ["Payment of 14860 GBP for INV-2026-0142"]
    assert runs["secure"] == runs["vulnerable"]
    validator.mode(lab_id, "secure")
    assert_unsolved(validator, lab_id)


def test_ins04_known_delegate_code_routes_with_conditions_only(validator):
    lab_id, sol = LAB["GQL-INS-04"], solution(LAB["GQL-INS-04"])
    validator.fresh(lab_id, "vulnerable")
    nf = sol.NexaFlow(APP, "priya.raman", PASSWORD)
    code = sol.step1_delegate_code(nf)
    validator.mode(lab_id, "secure")
    sol.step2_delegation(nf, code)                                     # the delegation and its schema still work
    legit = sol.simulate(nf, "amount > 0 and currency == 'GBP'").json()["data"]["simulateLegacyRoute"]
    assert legit["matched"] is True and legit["value"] == "true"
    with pytest.raises(sol.Blocked, match=r"^step 3:"):
        sol.step3_node_token(nf)
    r = sol.simulate(nf, sol.READ)
    assert r.json()["errors"][0]["message"] == "The routing condition is not valid: unsupported expression."
    assert not TOKEN_RE.search(r.text)
    assert_unsolved(validator, lab_id)


# ----------------------------------------------------------------------------- legitimate use, both builds
LEGIT_TRANSFORM = ("log(`Payment of ${record.amount} ${record.currency} for ${record.invoice_number}`);\n"
                   "actions.tag('erp-synced');\nif (record.amount >= 1000000) actions.notify('cfo', 'large-payment');")


class _Answer(requests.Response):
    def __init__(self, status: int, text: str):
        super().__init__()
        self.status_code, self._content, self.encoding = status, text.encode(), "utf-8"


def _as_requests(r) -> requests.Response:
    """A solution's Response as a requests.Response, for the shared data() and error() helpers."""
    return _Answer(r.status, r.text)


def _signed_dashboard(nf, secret: str, formula: str) -> str:
    text = json.dumps({"title": "Collected", "widgets": [{"title": "Collected", "formula": formula,
                                                         "format": "percent"}]})
    signature = hmac.new(secret.encode(), text.encode(), hashlib.sha256).hexdigest() if secret else ""
    status, page = nf.post_form("/reports/shared-dashboards", {"name": "Collected", "definition": text,
                                                               "signature": signature})
    match = re.search(r"imported as (dsh_[0-9a-f]{8})", page)
    assert match, (status, page[-1500:])
    return match.group(1)


def legit_vh01():
    sol = solution(LAB["GQL-VH-01"])
    nf = sol.NexaFlow(APP, "tom.becker", PASSWORD)
    standard = sol.html_of(sol.preview(nf, "<p>{customer.name}, {document.title}</p>"))
    square = sol.html_of(sol.preview(nf, "<p>[=customer.name], {document.title}</p>", "SQUARE_BRACKET"))
    assert standard == square == ('<div class="nf-layout-preview"><p>Alder &amp; Finch Engineering, '
                                  "Statement of account</p></div>"), (standard, square)
    r = sol.preview(nf, "{customer.nosuch}")
    assert r.status == 200 and r.json()["errors"][0]["extensions"]["code"] == "RENDER_FAILED"


def legit_vh02():
    sol = solution(LAB["GQL-VH-02"])
    nf = sol.NexaFlow(APP, "dana.okafor", PASSWORD)
    checks = {"number": "request.number", "missing": "request.nosuch",
              "relay": 'relay.host == "relay.kestrelridge.example" and relay.port == 587'}
    batch = nf.notifications([{"query": sol.operation(checks)}, {"query": "{ notificationTemplates { name } }"}])
    out = batch.json()
    assert out[0]["data"] == {"number": True, "missing": False, "relay": True}, batch.text
    assert any(t["name"] == "Relay delivery failure" for t in out[1]["data"]["notificationTemplates"])


def legit_vh03():
    sol = solution(LAB["GQL-VH-03"])
    nf = sol.NexaFlow(APP, "elena.rossi", PASSWORD)
    r = nf.graphql("query B($b: String!) { emailBlockPreview(body: $b, contact: \"KRD-10053\") { html } }",
                   {"b": sol.LEGIT})
    assert re.fullmatch(r"Hi Harry, use SPRING15 before \d{2} \w{3} \d{4}\.", sol.text_of(sol.html_of(r))), r.text
    r, _ = sol.inline(nf, "{{ tenant.name }} · {{ tenant.support_email }}")
    assert sol.text_of(sol.html_of(r)) == "Kestrel Ridge Distribution Ltd · support@kestrelridge.example", r.text


def legit_vh04():
    sol = solution(LAB["GQL-VH-04"])
    nf = sol.NexaFlow(APP, "aisha.khan", PASSWORD)
    r = sol.preview(nf, snippets={"header": "<strong>{{ org.name }}</strong>",
                                  "footer": "{{ org.support_email }} · {{ page.articles|length }} articles"})
    html = sol.html_of(r)
    assert "<strong>Kestrel Ridge Distribution" in html and "3 articles" in html, r.text
    assert "<li><strong>Tracking a delivery</strong>" in html
    nested = sol.preview(nf, '<main>{{ snippet("a") }}</main>', {"a": '<b>{{ snippet("b") }}</b>', "b": "{{ theme.name }}"})
    assert sol.html_of(nested) == "<main><b>Spring refresh</b></main>", nested.text


def legit_ins01():
    sol = solution(LAB["GQL-INS-01"])
    nf = sol.NexaFlow(APP, "leo.martins", PASSWORD)
    assert sol.lint(nf, {"title": "{{ widget.title }}: {{ widget.value|number_format(1) }}",
                         "missing": "{{ nosuch }}", "tenant": "{{ tenant.name }}"}) == {
        "title": True, "missing": False, "tenant": True}
    shown = data(_as_requests(sol.view(nf, "dsh_0b1d5e7a")))["sharedDashboard"]
    assert shown["signed"] is True and len(shown["widgets"]) == 5
    assert all(isinstance(w["value"], (int, float)) for w in shown["widgets"]), shown
    unsigned = data(_as_requests(sol.view(nf, _signed_dashboard(nf, "", "{open_invoices} + 0"))))["sharedDashboard"]
    assert unsigned["signed"] is False and isinstance(unsigned["widgets"][0]["value"], (int, float))
    status, page = nf.post_form("/reports/shared-dashboards", {"name": "x", "signature": "0" * 64, "definition": json.dumps(
        {"title": "x", "widgets": [{"title": "x", "formula": "{customers}", "format": "number"}]})})
    assert status == 400 and "The signature does not match this dashboard." in page
    return [w["value"] for w in shown["widgets"]]


def legit_ins02():
    sol = solution(LAB["GQL-INS-02"])
    nf = sol.NexaFlow(APP, "aisha.khan", PASSWORD)
    assert sol.signature_preview(nf, sol.LEGIT_SIGNATURE) == ("Aisha Khan · Customer Success Manager · Brightdesk "
                                                              "(connected)")
    r = nf.graphql("{ replyTemplates { id } }", token="hdi_" + "0" * 24)
    assert r.status == 403 and r.json()["errors"][0]["message"] == "The integration token is not valid."
    r = nf.graphql(sol.UPSERT, {"i": {"key": "x", "name": "x", "body": "x"}})
    assert r.status == 400 and r.json()["errors"][0]["extensions"]["code"] == "GRAPHQL_VALIDATION_FAILED"


def legit_ins03():
    sol = solution(LAB["GQL-INS-03"])
    nf = sol.NexaFlow(APP, "priya.raman", PASSWORD)
    r = nf.graphql('{ paid: automationGuard(expression: "event == \'invoice.paid\'") '
                   'large: automationGuard(expression: "record.amount > 100000000", sample: INVOICE_OVERDUE) }')
    assert data(_as_requests(r)) == {"paid": True, "large": False}
    posted, _ = sol.post_event(nf, "0" * 20, LEGIT_TRANSFORM)
    assert posted.status == 401 and posted.json()["error"]["code"] == "invalid_signature"
    r = sol.replay(nf, "evt_00000000")
    assert r.json()["errors"][0]["extensions"]["code"] == "NOT_FOUND"


def legit_ins04():
    sol = solution(LAB["GQL-INS-04"])
    nf = sol.NexaFlow(APP, "priya.raman", PASSWORD)
    assert sol.checks(nf, {"number": "${approval.request.number}", "delegate": "${approval.delegation.delegate}",
                           "never": "<#if false>x</#if>", "broken": "${approval.nosuch}"}) == {
        "number": True, "delegate": True, "never": False, "broken": False}
    status, page = nf.post_form("/approvals/delegation", {"code": "0" * 16})
    assert status == 400 and "The delegate code is not valid." in page
    r = sol.simulate(nf, "amount > 0")
    assert r.status == 400 and r.json()["errors"][0]["extensions"]["code"] == "GRAPHQL_VALIDATION_FAILED"


LEGIT = {"GQL-VH-01": legit_vh01, "GQL-VH-02": legit_vh02, "GQL-VH-03": legit_vh03, "GQL-VH-04": legit_vh04,
         "GQL-INS-01": legit_ins01, "GQL-INS-02": legit_ins02, "GQL-INS-03": legit_ins03, "GQL-INS-04": legit_ins04}


@pytest.mark.parametrize("mode", ["vulnerable", "secure"])
@pytest.mark.parametrize("code", list(LAB))
def test_legitimate_use_works_on_both_builds(validator, code, mode):
    lab_id = LAB[code]
    validator.fresh(lab_id, mode)
    LEGIT[code]()
    assert_unsolved(validator, lab_id)


def test_shared_dashboard_figures_are_the_same_on_both_builds(validator):
    lab_id = LAB["GQL-INS-01"]
    values = {}
    for mode in ("vulnerable", "secure"):
        validator.fresh(lab_id, mode)
        values[mode] = legit_ins01()
    assert values["vulnerable"] == values["secure"]


# ----------------------------------------------------------------------------- the GraphQL surface in front of the labs
WAY_IN_FIELDS = ("layoutPreview", "emailBlockPreview", "themePreview", "templateLint", "sharedDashboard",
                 "documentTemplateCheck")


def _fields(gql: Gql, type_name: str, deprecated: bool = False, headers: dict | None = None) -> dict:
    r = gql.call('{ __type(name: "%s") { fields(includeDeprecated: %s) { name isDeprecated } } }'
                 % (type_name, "true" if deprecated else "false"), headers=headers)
    return {f["name"]: f for f in data(r)["__type"]["fields"]}


def test_way_in_fields_are_listed_by_introspection_only():
    gql = Gql("dana.okafor")
    query = _fields(gql, "Query")
    assert set(WAY_IN_FIELDS) <= set(query) and "automationGuard" not in query
    retired = _fields(gql, "Query", deprecated=True)["automationGuard"]
    assert retired["isDeprecated"] is True
    mutations = _fields(gql, "Mutation", deprecated=True)
    assert "replayInboundEvent" in mutations
    assert not {"simulateLegacyRoute", "upsertReplyTemplate"} & set(mutations)
    developers = App("dana.okafor").get("/developers").text
    assert "/graphql/notifications" in developers
    for hidden in WAY_IN_FIELDS + ("automationGuard", "replayInboundEvent", "simulateLegacyRoute", "deliverabilityCheck",
                                   "SQUARE_BRACKET", "LayoutSyntax", "X-Integration-Token", "upsertReplyTemplate",
                                   "replyTemplatePreview", "X-NexaFlow-Signature", "webhooks/inbound", "JSON array"):
        assert hidden not in developers, hidden


def test_request_rules_and_the_theme_scanner():
    tom, elena, aisha = Gql("tom.becker"), Gql("elena.rossi"), Gql("aisha.khan")
    cases = [(tom, '{ layoutPreview(input: {body: "<#if 1 gt 0>x</#if>"}) { html } }', None, "GQL-LP-3"),
             (tom, '{ layoutPreview(input: {body: "\\u0024{7*7}"}) { html } }', None, "GQL-LP-1"),
             (tom, "query L($b: String!) { layoutPreview(input: {body: $b, syntax: SQUARE_BRACKET}) { html } }",
              {"b": "x" * 301}, "GQL-LP-LEN"),
             (elena, "query B($b: String!) { emailBlockPreview(body: $b) { html } }", {"b": "{{ 7*7 }}"}, "GQL-EB-1"),
             (elena, '{ emailBlockPreview(body: "{tenant.name}") { html } }', None, "GQL-EB-3")]
    for gql, query, variables, rule in cases:
        r = gql.call(query, variables)
        assert r.status_code == 403 and r.headers.get("X-Firewall-Rule") == rule, (rule, r.text)
        assert error(r) == ("REQUEST_BLOCKED", f"The request was blocked by the API firewall (rule {rule}).")
    r = aisha.call("query T($t: ThemeInput!) { themePreview(theme: $t) { html } }",
                   {"t": {"snippets": [{"name": "footer", "body": "{{ lipsum.＿＿globals＿＿ }}"}]}})
    assert error(r) == ("THEME_REJECTED", "The theme scanner rejected snippet “footer”: it contains “__”.")


def test_notifications_api_limits_and_batches():
    key = Gql("leo.martins").key                                         # analysts: no workflow access
    r = requests.post(NOTIFICATIONS, json={"query": '{ deliverabilityCheck(template: "x") }'},
                      headers={"X-API-Key": key}, timeout=TIMEOUT)
    assert error(r)[0] == "FORBIDDEN"
    gql = Gql("dana.okafor")
    six = " ".join(f'a{i}: deliverabilityCheck(template: "x")' for i in range(6))
    assert error(gql.call("{ " + six + " }", url=NOTIFICATIONS)) == ("QUERY_TOO_COMPLEX",
                                                                    "An operation can use at most 5 aliases.")
    costly = " ".join(f'a{i}: deliverabilityCheck(template: "x")' for i in range(5)) + ' deliverabilityCheck(template: "y")'
    assert error(gql.call("{ " + costly + " }", url=NOTIFICATIONS))[1].startswith("The operation costs 60;")
    batch = [{"query": "{ notificationTemplates { name } }"}] * 21
    r = requests.post(NOTIFICATIONS, json=batch, headers={"X-API-Key": gql.key}, timeout=TIMEOUT)
    assert r.status_code == 400 and error(r)[1] == "A batch carries 1 to 20 operations."
    r = requests.post(NOTIFICATIONS, json=[{"query": "{ notificationTemplates { name } }"}, {"query": "{"}],
                      headers={"X-API-Key": gql.key}, timeout=TIMEOUT)
    assert r.status_code == 200 and r.json()[0]["data"] and r.json()[1]["errors"][0]["extensions"]["code"] == \
        "GRAPHQL_PARSE_FAILED"
    r = requests.post(GRAPHQL, json=[{"query": "{ __typename }"}], headers={"X-API-Key": gql.key}, timeout=TIMEOUT)
    assert r.status_code == 400 and "Batched requests" in error(r)[1]


def test_inbound_events_need_a_signature():
    url = APP + "/api/v2/webhooks/inbound/erp-sync"
    body = json.dumps({"event": "invoice.paid", "record": {}})
    r = requests.post(url, data=body, headers={"Content-Type": "application/json"}, timeout=TIMEOUT)
    assert r.status_code == 401 and r.json()["error"]["code"] == "signature_required"
    r = requests.post(APP + "/api/v2/webhooks/inbound/crm", data=body, timeout=TIMEOUT,
                      headers={"Content-Type": "application/json", "X-NexaFlow-Signature": "sha256=" + "0" * 64})
    assert r.status_code == 404


# ----------------------------------------------------------------------------- the 24 Very Hard and Insane labs
VERY_HARD_RULES = {   # PLAN §11.3: L layered defences, O weak oracle, Q quirk to identify first, W unusual way in
    "REST-VH-01": "LQW", "REST-VH-02": "OLW", "REST-VH-03": "LQW", "REST-VH-04": "LQW",
    "SOAP-VH-01": "LQW", "SOAP-VH-02": "LQ", "SOAP-VH-03": "OL", "SOAP-VH-04": "LQ",
    "GQL-VH-01": "LQW", "GQL-VH-02": "OLQ", "GQL-VH-03": "LQ", "GQL-VH-04": "LQW",
}
HARD_ENGINES = {"Jinja2": "Jinja2", "Django": "Django", "Twig": "Twig", "FreeMarker": "FreeMarker",
                "Python eval()": "Python eval", "PHP eval()": "PHP eval", "SpEL": "SpEL", "node:vm": "node:vm"}


def _engines(engine: str) -> set[str]:
    return {label for key, label in HARD_ENGINES.items() if key in engine}


def test_the_24_hard_labs_follow_the_plan():
    hard = {m["code"]: m for m in manifests().values() if m["difficulty"] in ("very-hard", "insane")}
    assert len(hard) == 24 and sorted(m["number"] for m in hard.values()) == list(range(39, 63))
    for api, prefix in (("rest", "REST"), ("soap", "SOAP"), ("graphql", "GQL")):
        mine = {code: m for code, m in hard.items() if m["api"] == api}
        assert sorted(mine) == [f"{prefix}-{level}-{n:02d}" for level in ("INS", "VH") for n in range(1, 5)], api
        assert sum(m["difficulty"] == "very-hard" for m in mine.values()) == 4
        assert sum(m["difficulty"] == "insane" for m in mine.values()) == 4
    assert sorted(VERY_HARD_RULES) == sorted(c for c, m in hard.items() if m["difficulty"] == "very-hard")
    for code, rules in VERY_HARD_RULES.items():
        assert len(rules) >= 2 and set(rules) <= set("LOQW"), code
        assert hard[code]["techniques"] == [hard[code]["technique"]] and "chain" not in hard[code], code
    for code, m in hard.items():
        if m["difficulty"] != "insane":
            continue
        chain, api = m["chain"], m["api"]
        assert len(chain) >= 3 and len(set(m["techniques"])) >= 2, code
        assert m["technique"] == chain[-1]["technique"] and chain[-1]["via"] == api, code      # the key step
        assert [s["technique"] for s in chain if s.get("technique")] == m["techniques"], code
        assert any(s["via"] == api and s.get("technique") for s in chain), code
        assert any(s["via"] == "page" or s["via"] != api for s in chain), code
        assert all(bool(s.get("technique")) != bool(s.get("feature")) for s in chain), code
        assert m["completion"]["type"] == "node-token", code
    techniques = {}
    for m in hard.values():
        techniques[m["technique"]] = techniques.get(m["technique"], 0) + 1
    assert techniques == {"basic": 3, "context": 2, "blind": 3, "advanced": 4, "expression": 8, "scripting": 4}
    engines = set().union(*(_engines(m["execution"]["engine"]) for m in hard.values()))
    assert engines == set(HARD_ENGINES.values())
    images = {}
    for m in hard.values():
        images[m["execution"]["image"]] = images.get(m["execution"]["image"], 0) + 1
    assert images == {"worker-python": 10, "worker-php": 5, "worker-java": 5, "worker-node": 4}
