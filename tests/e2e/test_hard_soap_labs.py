"""Very Hard and Insane SOAP labs (SOAP-VH-01 … SOAP-INS-04), end to end through the gateway.

Each lab's reference solution (labs/<id>/solution.py, Python standard library only) is run as a learner runs it:
  * vulnerable build, fresh reset: the script exits 0 and the lab is solved (SOAP-VH-03 submits the password it
    extracted with the timing oracle on the dashboard, the way the lab page's form does);
  * secure build, fresh reset: the script stops with BLOCKED at the step the patched build fixes, exits 1, and the
    lab stays unsolved;
  * Insane chains: the intermediate secret is taken from the vulnerable build, then only the mode is switched (the
    seed is kept): the later steps still work as ordinary features, and the key step is blocked;
  * both builds: the legitimate calls behave the same.
Plus the SOAP surface in front of the labs: the XML firewall's rules and faults, MTOM packages, request encodings,
the operations only the WSDLs list, the bridge account's WS-Security, and what the Developers page leaves out.
"""
from __future__ import annotations

import hashlib
import hmac
import importlib.util
import re
import subprocess
import sys
import time

import pytest
import requests
from defusedxml import ElementTree as ET

from conftest import ACADEMY, APP, LABS_DIR, PASSWORD, TIMEOUT, TOKEN_RE, App
from test_soap_labs import SOAP, WSDL_NS, Soap, envelope, fault, result, wsse

LAB = {
    "SOAP-VH-01": "api-soap-vh-mtom-cover-note", "SOAP-VH-02": "api-soap-vh-utf16-footer",
    "SOAP-VH-03": "api-soap-vh-digest-timing", "SOAP-VH-04": "api-soap-vh-rating-nfkc",
    "SOAP-INS-01": "api-soap-ins-countersigned", "SOAP-INS-02": "api-soap-ins-approval-bridge",
    "SOAP-INS-03": "api-soap-ins-rate-cards", "SOAP-INS-04": "api-soap-ins-partner-triggers",
}
# The step at which each solution stops on a freshly reset patched build.
SECURE_STEP = {"SOAP-VH-01": 3, "SOAP-VH-02": 3, "SOAP-VH-03": 2, "SOAP-VH-04": 3,
               "SOAP-INS-01": 2, "SOAP-INS-02": 2, "SOAP-INS-03": 2, "SOAP-INS-04": 2}
NS = {"documents": "urn:nexaflow:documents:v2", "reports": "urn:nexaflow:reports:v2",
      "templates": "urn:nexaflow:templates:v2", "rating2": "urn:nexaflow:rating:v2", "rating": "urn:nexaflow:rating",
      "contracts": "urn:nexaflow:contracts", "approvals": "urn:nexaflow:approvals",
      "automation": "urn:nexaflow:automation"}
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
    if code == "SOAP-VH-01":
        a, b = validator.lab(lab_id)["challenge"]["operands"]
        args += ["--operands", str(a), str(b)]
    if code == "SOAP-VH-03":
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
    if code not in ("SOAP-VH-01", "SOAP-VH-02", "SOAP-VH-03"):         # the node token, printed by the script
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
    if code == "SOAP-VH-03":
        assert state["submissions"]["attempts"] == 0


# ----------------------------------------------------------------------------- Insane: the key step on its own
def test_ins01_known_countersign_key_still_prints_in_the_template_language(validator):
    lab_id, sol = LAB["SOAP-INS-01"], solution(LAB["SOAP-INS-01"])
    validator.fresh(lab_id, "vulnerable")
    nf = sol.NexaFlow(APP, "tom.becker", PASSWORD)
    key = sol.step2_countersign_key(nf)
    validator.mode(lab_id, "secure")
    layout_id = sol.step3_countersigned_layout(nf, key)               # a correctly countersigned upload is accepted
    with pytest.raises(sol.Blocked, match=r"^step 4:"):
        sol.step4_node_token(nf, layout_id)
    r = sol.render(nf, layout_id)
    assert r.fault == "The layout could not be rendered (line 1)." and not TOKEN_RE.search(r.text)
    legit = _countersigned(nf, key, LEGIT_LAYOUT)
    printed = sol.render(nf, legit)
    assert printed.value("countersigned") == "true" and "Agreement MSA-10053-26 for Alder" in printed.value("html")
    assert_unsolved(validator, lab_id)


def test_ins02_known_bridge_password_routes_with_conditions_only(validator):
    lab_id, sol = LAB["SOAP-INS-02"], solution(LAB["SOAP-INS-02"])
    validator.fresh(lab_id, "vulnerable")
    nf = sol.NexaFlow(APP, "priya.raman", PASSWORD)
    password = sol.step2_bridge_password(nf)
    validator.mode(lab_id, "secure")
    legit = sol.route(nf, password, "amount > 0")                      # the bridge account still works
    assert legit.fault is None and legit.value("matched") == "true", legit.text
    with pytest.raises(sol.Blocked, match=r"^step 3:"):
        sol.step3_node_token(nf, password)
    r = sol.route(nf, password, sol.ESCAPE)
    assert r.fault is not None and not TOKEN_RE.search(r.text)
    assert_unsolved(validator, lab_id)


def test_ins03_known_partner_key_imports_cards_with_safe_formulas(validator):
    lab_id, sol = LAB["SOAP-INS-03"], solution(LAB["SOAP-INS-03"])
    validator.fresh(lab_id, "vulnerable")
    nf = sol.NexaFlow(APP, "marcus.lindqvist", PASSWORD)
    key = sol.step2_partner_key(nf)
    validator.mode(lab_id, "secure")
    card_id = sol.step3_import(nf, key)                               # a card with the partner's key is accepted
    with pytest.raises(sol.Blocked, match=r"^step 4:"):
        sol.step4_node_token(nf, card_id)
    r = sol.quote(nf, card_id)
    assert r.fault == "The formula is not valid: unsupported expression." and not TOKEN_RE.search(r.text)
    legit = _import_card(nf, sol.rate_card_csv(key, "subtotal * 0.04"))
    quoted = sol.quote(nf, legit)
    assert quoted.value("tier") == "Volume" and quoted.value("discount") == "500.0", quoted.text
    assert_unsolved(validator, lab_id)


def test_ins04_known_webhook_secret_runs_statements_only(validator):
    lab_id, sol = LAB["SOAP-INS-04"], solution(LAB["SOAP-INS-04"])
    validator.fresh(lab_id, "vulnerable")
    nf = sol.NexaFlow(APP, "priya.raman", PASSWORD)
    secret = sol.step2_webhook_secret(nf)
    legit = _registered(nf, LEGIT_TRIGGER, secret)
    runs = {}
    for mode in ("vulnerable", "secure"):                             # a verified statement trigger runs the same
        validator.mode(lab_id, mode)
        r = sol.fire(nf, legit)
        assert r.fault is None and r.value("verified") == "true", r.text
        runs[mode] = ([e.text for e in r.element.iter("entry")], [a.text for a in r.element.iter("action")])
        assert runs[mode][1] == ["tag erp-paid"] and runs[mode][0][0].startswith("Payment of ")
    assert runs["secure"] == runs["vulnerable"]
    trigger_id = sol.step3_verified_trigger(nf, secret)               # a correctly verified registration is accepted
    with pytest.raises(sol.Blocked, match=r"^step 4:"):
        sol.step4_node_token(nf, trigger_id)
    r = sol.fire(nf, trigger_id)
    assert r.fault == "The trigger uses statements the automation language does not support."
    assert_unsolved(validator, lab_id)


# ----------------------------------------------------------------------------- legitimate use, both builds
LEGIT_LAYOUT = "<h1>Agreement ${contract.number} for ${customer.name}</h1><p>${contract.term_months} months</p>"
LEGIT_TRIGGER = ("log(`Payment of ${record.amount} ${record.currency} received for ${record.invoice_number}`);\n"
                 "actions.tag('erp-paid');\nif (record.amount >= 1000000) actions.notify('cfo', 'large-payment');")


def _countersigned(nf, key: str | None, body: str) -> str:
    signature = hmac.new(key.encode(), body.encode(), hashlib.sha256).hexdigest() if key else ""
    status, page = nf.post_form("/contracts/layouts", {"name": "Standard MSA", "body": body,
                                                       "countersignature": signature})
    match = re.search(r"uploaded as (cl_[0-9a-f]{8})", page)
    assert match, (status, page[-1500:])
    return match.group(1)


def _import_card(nf, csv_text: str) -> str:
    status, page = nf.post_form("/pricing/rate-cards", {"name": "Nordvik list", "csv": csv_text})
    match = re.search(r"imported as (rc_[0-9a-f]{8})", page)
    assert match, (status, page[-1500:])
    return match.group(1)


def _registered(nf, script: str, secret: str = "") -> str:
    status, page = nf.post_form("/automation/partner-triggers", {"name": "Brightline paid", "event": "invoice.paid",
                                                                 "script": script, "secret": secret})
    match = re.search(r"registered as (trg_[0-9a-f]{8})", page)
    assert match, (status, page[-1500:])
    return match.group(1)


def legit_vh01():
    sol = solution(LAB["SOAP-VH-01"])
    nf = sol.NexaFlow(APP, "aisha.khan", PASSWORD)
    note = "Please find your statement enclosed."
    plain = nf.post(sol.SERVICE, sol.envelope(sol.cover_note(note)).encode(),
                    {"Content-Type": "text/xml; charset=utf-8", "SOAPAction": f'"{sol.NS}#RenderCoverNote"'})
    packaged = sol.send_mtom(nf, note)
    for r in (plain, packaged):
        assert r.fault is None and re.fullmatch(r"KRD-10053/C\d{6}", r.value("reference")), r.text
        assert f"<p>{note}</p>" in r.value("coverNoteHtml") and "Dear Harry Robertson," in r.value("coverNoteHtml")
    assert plain.value("coverNoteHtml") == packaged.value("coverNoteHtml")


def legit_vh02():
    sol = solution(LAB["SOAP-VH-02"])
    nf = sol.NexaFlow(APP, "leo.martins", PASSWORD)
    for encoding in ("utf-8", "utf-16"):
        r = sol.call(nf, "RenderFooter", sol.footer_request("1", "{report.title} · {report.period} · Confidential")
                     .replace("<footer>", "<period>Q3 2026</period><footer>"), encoding=encoding)
        assert r.fault is None and r.value("title") == "Aged receivables", r.text
        assert re.sub("<[^>]+>", "", r.value("footerHtml")) == "Aged receivables · Q3 2026 · Confidential"


def legit_vh03():
    sol = solution(LAB["SOAP-VH-03"])
    nf = sol.NexaFlow(APP, "priya.raman", PASSWORD)
    schedule = nf.soap("GetDigestSchedule", f'<t:GetDigestSchedule xmlns:t="{sol.NS}"/>')
    assert schedule.value("frequency") == "daily" and int(schedule.value("pendingRequests")) > 0
    for body in ("{{ approvals|length }} requests are waiting for {{ approver.full_name }}.",
                 "{% for a in approvals %}{{ a.number }} {% endfor %}", "{{ approvals|nosuchfilter }}"):
        answer, seconds = sol.queue(nf, body)
        assert answer.value("accepted") == "true" and answer.value("reference").startswith("DG-"), answer.text
        assert seconds < 2


def legit_vh04():
    sol = solution(LAB["SOAP-VH-04"])
    nf = sol.NexaFlow(APP, "marcus.lindqvist", PASSWORD)
    for formula, discount in (("subtotal * 0.05 if customer.segment == 'Gold' else 0", "625.0"),
                              ("subtotal * 0.04 if quantity &gt;= 50 else 0", "500.0")):
        r = sol.quote(nf, formula)
        assert r.fault is None and r.value("discount") == discount and r.value("numeric") == "true", r.text


def legit_ins01():
    sol = solution(LAB["SOAP-INS-01"])
    nf = sol.NexaFlow(APP, "tom.becker", PASSWORD)
    office = nf.soap("GetContractsOffice", f'<c:GetContractsOffice xmlns:c="{sol.NS}"/>').element.find("office")
    assert office.findtext("countersignKey") == "********" and office.findtext("approvalLimit") == "250000.00"
    assert sol.approved(nf, "office.approvalLimit == 250000 and contract.termMonths == 24 and contract.value > 0")
    assert not sol.approved(nf, "contract.termMonths > 36 or customer.segment == 'Bronze'")
    r = sol.check(nf, "contract.value >")
    assert r.fault and r.fault.startswith("The condition could not be evaluated")
    draft = _countersigned(nf, None, LEGIT_LAYOUT)
    printed = sol.render(nf, draft)
    assert printed.value("countersigned") == "false", printed.text
    html = printed.value("html")
    assert "<h1>Agreement MSA-10053-26 for Alder" in html and "<p>24 months</p>" in html


def legit_ins02():
    sol = solution(LAB["SOAP-INS-02"])
    nf = sol.NexaFlow(APP, "priya.raman", PASSWORD)
    r = sol.preview(nf, "Request ${notice.request.number} from ${notice.request.department} for "
                        "${notice.request.currency} (${notice.channel})")
    assert r.fault is None and re.fullmatch(r"Request PR-2026-\d{4} from .+ for [A-Z]{3} \(email\)", r.value("html")), \
        r.text
    page = nf.page("/approvals/integrations")
    assert "approvals-bridge" in page and "/soap/ApprovalService" in page
    wrong = sol.route(nf, "0" * 20, "amount > 0")
    assert wrong.fault == "The security token could not be authenticated or authorized."


def legit_ins03():
    sol = solution(LAB["SOAP-INS-03"])
    nf = sol.NexaFlow(APP, "marcus.lindqvist", PASSWORD)
    r = sol.validate(nf, "{{ partner.name }} {{ card.tier }} prices")
    assert r.fault is None and r.value("valid") == "true", r.text
    assert sol.validate(nf, "{{ 1 // 0 }}").fault == "The description is not valid: ZeroDivisionError"
    status, page = nf.post_form("/pricing/rate-cards", {"name": "Nordvik list",
                                                        "csv": sol.rate_card_csv("0" * 16, "subtotal * 0.04")})
    assert status == 400 and "Row 2: the partner key does not match KRP-NORD." in page


def legit_ins04():
    sol = solution(LAB["SOAP-INS-04"])
    nf = sol.NexaFlow(APP, "priya.raman", PASSWORD)
    r = sol.describe(nf, sol.LEGIT_DESCRIPTION)
    assert r.fault is None, r.text
    assert re.fullmatch(r"Invoice INV-2026-\d{4} paid by [^()]+ \(Brightline ERP, invoice\.paid\)", r.value("text"))
    fired = sol.fire(nf, _registered(nf, LEGIT_TRIGGER))
    assert fired.fault is None and fired.value("verified") == "false", fired.text
    assert [a.text for a in fired.element.iter("action")] == ["tag erp-paid"]
    assert [e.text for e in fired.element.iter("entry")][0].startswith("Payment of ")


LEGIT = {"SOAP-VH-01": legit_vh01, "SOAP-VH-02": legit_vh02, "SOAP-VH-03": legit_vh03, "SOAP-VH-04": legit_vh04,
         "SOAP-INS-01": legit_ins01, "SOAP-INS-02": legit_ins02, "SOAP-INS-03": legit_ins03,
         "SOAP-INS-04": legit_ins04}


@pytest.mark.parametrize("mode", ["vulnerable", "secure"])
@pytest.mark.parametrize("code", list(LAB))
def test_legitimate_use_works_on_both_builds(validator, code, mode):
    lab_id = LAB[code]
    validator.fresh(lab_id, mode)
    LEGIT[code]()
    assert_unsolved(validator, lab_id)


# ----------------------------------------------------------------------------- the SOAP surface in front of the labs
def _blocked(r: requests.Response, rule: str) -> None:
    assert r.status_code == 500 and r.headers.get("X-Firewall-Rule") == rule, (r.status_code, r.text[:600])
    assert fault(r) == ("soap:Client", f"The request was blocked by the XML firewall (rule {rule}).")
    error = ET.fromstring(r.content).find(".//{urn:nexaflow:faults}error")
    assert error.findtext("{urn:nexaflow:faults}code") == "request_blocked"
    assert error.findtext("{urn:nexaflow:faults}rule") == rule


def _cover_note(note: str) -> str:
    return (f'<d:RenderCoverNote xmlns:d="{NS["documents"]}"><customerAccount>KRD-10053</customerAccount>'
            f"<subject>Statement</subject><note>{note}</note></d:RenderCoverNote>")


@pytest.mark.parametrize("service, body, rule", [
    ("v2/DocumentService", _cover_note("{{ 7*7 }}"), "DS-1101"),
    ("v2/DocumentService", _cover_note("&#123;&#37; if 1 %}x"), "DS-1102"),
    ("v2/DocumentService", _cover_note("｛｛ 7*7 ｝｝"), "DS-1101"),
    ("v2/ReportService", f'<r:RenderFooter xmlns:r="{NS["reports"]}"><reportId>1</reportId><footer>'
                         "<![CDATA[{{ org.name }}]]></footer></r:RenderFooter>", "RF-2101"),
    ("v2/ReportService", f'<r:RenderFooter xmlns:r="{NS["reports"]}"><reportId>1</reportId><footer>'
                         "{report.title} &#111;rg</footer></r:RenderFooter>", "RF-2102"),
    ("v2/TemplateService", f'<t:QueueDigest xmlns:t="{NS["templates"]}"><subject>x</subject><body>'
                           "{{ tenant.mail_relay.password }}</body></t:QueueDigest>", "TS-3101"),
    ("v2/TemplateService", f'<t:QueueDigest xmlns:t="{NS["templates"]}"><subject>x</subject><body>'
                           "{{ tenant['mail_' ~ 'relay'] }}</body></t:QueueDigest>", "TS-3103"),
    ("v2/RatingService", f'<q:QuoteDiscountV2 xmlns:q="{NS["rating2"]}"><customerAccount>KRD-10053</customerAccount>'
                         "<subtotal>1</subtotal><quantity>1</quantity><formula>().&#95;_class__</formula>"
                         "</q:QuoteDiscountV2>", "RT2-4101"),
])
def test_xml_firewall_faults(service, body, rule):
    user = {"v2/DocumentService": "aisha.khan", "v2/ReportService": "leo.martins",
            "v2/TemplateService": "priya.raman", "v2/RatingService": "marcus.lindqvist"}[service]
    _blocked(Soap(user).call(service, body), rule)


def test_encodings_reach_the_firewalls_differently():
    footer = (f'<r:RenderFooter xmlns:r="{NS["reports"]}"><reportId>1</reportId><footer>{{report.title}} · '
              "organisation copy</footer></r:RenderFooter>")
    utf16 = envelope(footer).replace('encoding="utf-8"', 'encoding="UTF-16"').encode("utf-16")
    headers = {"X-API-Key": Soap("leo.martins").key, "Content-Type": "text/xml; charset=utf-16"}
    r = requests.post(f"{SOAP}/v2/ReportService", data=utf16, headers=headers, timeout=TIMEOUT)
    assert result(r, "RenderFooter", NS["reports"]).findtext("reportId") == "1"         # raw rules: not read
    _blocked(Soap("leo.martins").call("v2/ReportService", footer), "RF-2102")
    note = envelope(_cover_note("{{ 7*7 }}")).replace('encoding="utf-8"', 'encoding="UTF-16"').encode("utf-16")
    headers["X-API-Key"] = Soap("aisha.khan").key
    _blocked(requests.post(f"{SOAP}/v2/DocumentService", data=note, headers=headers, timeout=TIMEOUT), "DS-1101")


def _package(root: str, parts: list[tuple[str, bytes]]) -> tuple[bytes, dict]:
    boundary = "MIMEBoundary_e2e"
    chunks = [f'--{boundary}\r\nContent-Type: application/xop+xml; charset=UTF-8; type="text/xml"\r\n'
              f"Content-ID: <root@e2e>\r\n\r\n{root}".encode()]
    chunks += [f"--{boundary}\r\nContent-Type: text/plain; charset=UTF-8\r\nContent-ID: <{cid}>\r\n\r\n".encode() + data
               for cid, data in parts]
    body = b"\r\n".join(chunks) + f"\r\n--{boundary}--\r\n".encode()
    return body, {"Content-Type": f'multipart/related; type="application/xop+xml"; start="<root@e2e>"; '
                                  f'start-info="text/xml"; boundary="{boundary}"',
                  "SOAPAction": f'"{NS["documents"]}#RenderCoverNote"', "X-API-Key": Soap("aisha.khan").key}


def test_mtom_packages_through_the_gateway():
    include = '<xop:Include xmlns:xop="http://www.w3.org/2004/08/xop/include" href="cid:{}"/>'
    body, headers = _package(envelope(_cover_note(include.format("note"))), [("note", "Kind regards".encode())])
    r = requests.post(f"{SOAP}/v2/DocumentService", data=body, headers=headers, timeout=TIMEOUT)
    assert "<p>Kind regards</p>" in result(r, "RenderCoverNote", NS["documents"]).findtext("coverNoteHtml")
    body, headers = _package(envelope(_cover_note(include.format("other"))), [("note", b"x")])
    r = requests.post(f"{SOAP}/v2/DocumentService", data=body, headers=headers, timeout=TIMEOUT)
    assert fault(r) == ("soap:Client", "The attachment cid:other is not part of this message.")
    for service in ("DocumentService", "v2/ReportService"):                     # MTOM is a version 4.0 feature
        r = requests.post(f"{SOAP}/{service}", data=body, headers=headers, timeout=TIMEOUT)
        assert r.status_code == 415 and fault(r)[0] == "soap:Client", service


WSDL_ONLY = {"ContractService": ["CheckApprovalCondition", "RenderCountersigned"],
             "ApprovalService": ["PreviewNotice", "EvaluateRouting"], "RatingService": ["ValidateRateCard"],
             "AutomationService": ["DescribeTrigger"]}


def test_way_in_operations_are_listed_by_the_wsdls_only():
    developers = App("dana.okafor").get("/developers").text
    for service, operations in WSDL_ONLY.items():
        wsdl = requests.get(f"{SOAP}/{service}?wsdl", timeout=TIMEOUT)
        listed = {o.get("name") for o in ET.fromstring(wsdl.content).iter(f"{{{WSDL_NS}}}operation")}
        assert set(operations) <= listed, service
        assert f"/soap/{service}?wsdl" in developers
        for operation in operations:
            assert operation not in developers, operation
    for name in ("v2/DocumentService", "v2/ReportService", "v2/TemplateService", "v2/RatingService"):
        assert f"/soap/{name}?wsdl" in developers, name
    mtom = requests.get(f"{SOAP}/v2/DocumentService?wsdl", timeout=TIMEOUT).text
    assert "OptimizedMimeSerialization" in mtom


def test_bridge_operation_takes_the_service_account_only():
    route = (f'<a:EvaluateRouting xmlns:a="{NS["approvals"]}"><condition>amount &gt; 0</condition>'
             "</a:EvaluateRouting>")
    priya = Soap("priya.raman")
    r = priya.call("ApprovalService", route)
    assert fault(r)[0] == "wsse:InvalidSecurity"
    for name, password in (("approvals-bridge", priya.key), ("priya.raman", priya.key), ("approvals-bridge", "0" * 20)):
        r = Soap().call("ApprovalService", route, header=wsse(name, password))
        assert r.status_code == 500 and fault(r) == ("wsse:FailedAuthentication",
                                                     "The security token could not be authenticated or authorized.")
    preview = (f'<a:PreviewNotice xmlns:a="{NS["approvals"]}"><template>x</template></a:PreviewNotice>')
    assert Soap().call("ApprovalService", preview, header=wsse("approvals-bridge", "0" * 20)).status_code == 401
    listed = result(priya.call("ApprovalService", f'<a:ListApprovals xmlns:a="{NS["approvals"]}"/>'),
                    "ListApprovals", NS["approvals"])
    assert listed.findall("approval")


def test_developers_page_lists_no_way_in():
    page = App("priya.raman").get("/developers").text
    for hidden in ("CheckApprovalCondition", "RenderCountersigned", "PreviewNotice", "EvaluateRouting",
                   "approvals-bridge", "ServiceAccountPolicy", "ValidateRateCard", "DescribeTrigger", "webhookSecret",
                   "countersignKey", "partner_key", "MTOM", "xop", "multipart", "UTF-16"):
        assert hidden not in page, hidden
