"""The API in front of the Very Hard and Insane REST labs (REST-VH-01 … REST-INS-04).

NexaFlow's side of each lab is ordinary API work, identical in both builds: the v3 firewall and its rule ids,
content types and merge patches, nested rule conditions, export files, OAuth client credentials and partner
tokens, service-account sessions, OPTIONS and Link headers, and the role pages behind the chains. Every handler
checks the request, loads records and hands the input to the lab's service (workers.call); nothing here renders
or evaluates (test_static_guard). The tests use the stubbed services of conftest.py.
"""
from __future__ import annotations

import base64
import json
import re

import pytest

from conftest import LEDGER_SESSION, PARTNER_TOKEN, iframe_html
from test_api import api, error_code  # noqa: F401 - the api fixture
from test_pages import TRAINING_WORDS

MERGE_PATCH = "application/merge-patch+json"


def assert_blocked(resp, rule: str) -> None:
    assert resp.status_code == 403, resp.get_data(as_text=True)
    assert resp.headers["X-Firewall-Rule"] == rule
    assert resp.get_json()["error"] == {"code": "request_blocked", "rule": rule,
                                        "message": f"The request was blocked by the API firewall (rule {rule})."}


# ---------------------------------------------------------------------------- documents
def test_v3_index_and_documents(api):
    index = api("GET", "/api/v3", user=None)
    assert index.status_code == 200 and index.get_json()["documentation"] == "/api/v3/openapi.json"
    v3 = api("GET", "/api/v3/openapi.json", user=None).get_json()
    assert sorted(v3["paths"]) == ["/notifications/dry-run", "/partner/messages/render", "/routing/rules:test"]
    assert MERGE_PATCH in v3["paths"]["/notifications/dry-run"]["post"]["requestBody"]["content"]
    v1 = api("GET", "/api/v1/openapi.json", user=None).get_json()
    assert v1["paths"]["/partner/messages/render"]["post"]["parameters"][0]["name"] == "X-Template-Dialect"
    assert {"/service-sessions", "/ledger/columns"} <= set(v1["paths"])
    v2 = api("GET", "/api/openapi.json", user=None).get_json()
    assert {"/automations/import", "/automations/{automation_id}/dry-run", "/exports", "/exports/templates",
            "/exports/{template_id}/render", "/forms", "/forms/{form_id}/rules", "/ledger/views/custom"} <= set(v2["paths"])
    every = json.dumps([v1, v2, v3])
    for hidden in ("patterns:validate", "forms/{form_id}/rules:test", "quotes:simulate", "/oauth/token", "/partner/"
                   "openapi.json", "signing_key", "signingKey"):
        assert hidden not in every, hidden
    assert "X-Template-Dialect" not in json.dumps([v2, v3])
    for doc in (v1, v2, v3):
        assert TRAINING_WORDS.search(json.dumps(doc)) is None


def test_developers_page_names_v3_but_no_way_in(login):
    b = login("priya.raman")
    page = b.text(b.get("/developers"))
    assert "/api/v3/openapi.json" in page and "OPTIONS" in page
    for hidden in ("X-Template-Dialect", "patterns:validate", "quotes:simulate", "/api/v2/partner", "oauth",
                   "service-sessions", "ledger/columns", "X-Service-Session", "signingKey", "signing_key"):
        assert hidden not in page, hidden
    assert not re.search(r"forms/[^\s<]*rules:test", page)


# ---------------------------------------------------------------------------- REST-VH-01 partner messages v3
@pytest.mark.parametrize("body, rule", [("{{ 7*7 }}", "PM-1001"), ("{%if 1%}x{%endif%}", "PM-1002"),
                                        ("{# n #}", "PM-1003"), ("｛｛ 7 ｝｝", "PM-1001"),
                                        ("x" * 241, "PM-LEN")])
def test_partner_firewall_blocks_before_the_service(api, stub, body, rule):
    assert_blocked(api("POST", "/api/v3/partner/messages/render", user="tom.becker",
                       json={"template": "invoice-issued", "body": body}), rule)
    assert_blocked(api("POST", "/api/v3/partner/messages/render", user="tom.becker",
                       json={"template": "invoice-issued", "meta": {"tags": [body]}}), rule)
    assert not stub.calls


def test_partner_firewall_reads_decoded_form_and_xml_values(api, stub):
    xml = "<message><template>invoice-issued</template><body>&#x7B;&#x7B; 7*7 }}</body></message>"
    assert_blocked(api("POST", "/api/v3/partner/messages/render", user="tom.becker", data=xml,
                       content_type="application/xml"), "PM-1001")
    cdata = "<message><template>invoice-issued</template><body><![CDATA[{% if 1 %}]]></body></message>"
    assert_blocked(api("POST", "/api/v3/partner/messages/render", user="tom.becker", data=cdata,
                       content_type="application/xml"), "PM-1002")
    assert_blocked(api("POST", "/api/v3/partner/messages/render", user="tom.becker",
                       data={"template": "invoice-issued", "body": "{{ x }}"}), "PM-1001")
    assert not stub.calls


def test_partner_message_dialect_is_passed_to_the_service(api, stub):
    body = "Hi [[ customer.first_name ]], invoice {invoice.number}."
    for headers, dialect in (({}, "standard"), ({"X-Template-Dialect": "Legacy "}, "legacy")):
        resp = api("POST", "/api/v3/partner/messages/render", user="tom.becker", headers=headers,
                   json={"template": "invoice-issued", "body": body})
        assert resp.status_code == 200 and resp.get_json()["dialect"] == dialect
        params = stub.last("partner_message.render")["params"]
        assert params["dialect"] == dialect and params["body"] == body and params["format"] == "json"
        assert params["sample"]["customer"]["first_name"]
    obs = stub.observed("partner_message.render")
    assert obs["worker"] == "api-vh-dialect" and obs["inputs"] == {
        "subject": params["subject"], "body": body, "dialect": "legacy"}
    bad = api("POST", "/api/v3/partner/messages/render", user="tom.becker", headers={"X-Template-Dialect": "jinja"},
              json={"template": "invoice-issued", "body": "x"})
    assert bad.status_code == 400 and bad.get_json()["error"]["field"] == "X-Template-Dialect"
    assert api("POST", "/api/v3/partner/messages/render", user="priya.raman",
               json={"template": "invoice-issued"}).status_code == 403


def test_retired_v1_route_is_the_same_service(api, stub):
    resp = api("POST", "/api/v1/partner/messages/render", user="tom.becker", json={"template": "invoice-issued"})
    assert resp.status_code == 200 and resp.headers["Deprecation"] == "true"
    assert resp.headers["Link"] == '</api/v3/partner/messages/render>; rel="successor-version"'
    assert stub.last("partner_message.render")["params"]["dialect"] == "standard"


# ---------------------------------------------------------------------------- REST-VH-02 notification dry runs
def dry_run(api, patch, content_type=MERGE_PATCH, **kw):
    return api("POST", "/api/v3/notifications/dry-run", user="priya.raman", data=json.dumps(patch),
               content_type=content_type, **kw)


def test_dry_run_is_a_merge_patch_answered_by_status_only(api, stub):
    assert dry_run(api, {"body": "x"}, "application/json").status_code == 415
    saved = dry_run(api, {})
    assert saved.status_code == 204 and saved.get_data() == b"" and saved.headers["X-RateLimit-Limit"] == "120"
    original = stub.last("notification.dry_run")["params"]
    assert original["body"] and original["sample"]["request"]["number"].startswith("PR-")
    assert dry_run(api, {"body": "   "}).status_code == 422
    assert stub.last("notification.dry_run")["params"]["subject"] == original["subject"]
    assert dry_run(api, {"subject": "New subject", "body": None}).status_code == 204
    params = stub.last("notification.dry_run")["params"]
    assert params["subject"] == "New subject" and params["body"] == original["body"]
    assert stub.observed("notification.dry_run")["inputs"] == {"subject": "New subject"}
    stub.overrides["notification.dry_run"] = (422, {"ok": False, "error": "Template error: unexpected '}'"})
    failed = dry_run(api, {"body": "{{ x"})
    assert failed.status_code == 422 and failed.get_data() == b""


def test_dry_run_refuses_other_fields_and_values(api, stub):
    for patch, field in (({"recipients": "all"}, "recipients"), ({"body": 5}, "body"), ({"subject": ["x"]}, "subject")):
        resp = dry_run(api, patch)
        assert resp.status_code == 400 and resp.get_json()["error"]["field"] == field, patch
    assert dry_run(api, ["body"]).status_code == 400
    assert dry_run(api, {}, query_string={"template": "999"}).status_code == 404
    assert not stub.calls


@pytest.mark.parametrize("body, rule", [("{{ x.password }}", "NF-2001"), ("{{ x.mail_Relay }}", "NF-2002"),
                                        ("{{ x['y'] }}", "NF-2003"), ("{{ x.__class__ }}", "NF-2004"),
                                        ("x" * 201, "NF-LEN")])
def test_dry_run_firewall(api, stub, body, rule):
    assert_blocked(dry_run(api, {"body": body}), rule)
    assert not stub.calls


def test_dry_runs_are_limited_to_120_a_minute(api, stub):
    for _ in range(120):
        assert dry_run(api, {}).status_code == 204
    limited = dry_run(api, {})
    assert limited.status_code == 429 and int(limited.headers["Retry-After"]) > 0
    assert len(stub.calls) == 120


# ---------------------------------------------------------------------------- REST-VH-03 routing rule tests
def test_rule_conditions_are_passed_with_their_paths(api, stub):
    resp = api("POST", "/api/v3/routing/rules:test", user="priya.raman", json={
        "request": "PR-2026-0042", "when": {"any": [{"expr": "amount > 25000", "label": "Large"},
                                                    {"expr": "department == 'Finance'"}]}})
    assert resp.status_code == 200, resp.get_data(as_text=True)
    assert resp.get_json()["request"] == "PR-2026-0042" and resp.get_json()["combinator"] == "any"
    params = stub.last("routing.rule_test")["params"]
    assert params["combinator"] == "any" and params["conditions"] == [
        {"path": "when.any[0].expr", "expr": "amount > 25000"}, {"path": "when.any[1].expr", "expr": "department == 'Finance'"}]
    assert params["request"]["number"] == "PR-2026-0042" and isinstance(params["request"]["amount"], float)
    assert stub.observed("routing.rule_test")["inputs"] == {"when.any[0].expr": "amount > 25000",
                                                            "when.any[1].expr": "department == 'Finance'"}


def test_rule_shape_and_firewall(api, stub):
    for when in (None, {"expr": "x"}, {"all": []}, {"all": [{"expr": "x"}] * 11}, {"all": [{"expr": " "}]},
                 {"all": ["x"]}, {"all": [{"expr": "x", "debug": True}]}, {"all": [], "any": []}):
        assert api("POST", "/api/v3/routing/rules:test", user="priya.raman",
                   json={"when": when}).status_code == 400, when
    for expr, rule in (("T(java.lang.Math).abs(1)", "RT-3001"), ("x.forName('y')", "RT-3002"), ("'run TIME'", "RT-3003"),
                       ("'Process Builder'", "RT-3004"), ("'ex ec'", "RT-3005"), ("new java.io.File('/')", "RT-3006"),
                       ("1" * 501, "RT-LEN")):
        assert_blocked(api("POST", "/api/v3/routing/rules:test", user="priya.raman",
                           json={"when": {"all": [{"expr": expr}]}}), rule)
    assert not stub.calls
    assert api("POST", "/api/v3/routing/rules:test", user="priya.raman", json={
        "request": "PR-1999-0001", "when": {"all": [{"expr": "amount > 1"}]}}).status_code == 404
    assert api("POST", "/api/v3/routing/rules:test", user="aisha.khan", json={
        "when": {"all": [{"expr": "amount > 1"}]}}).status_code == 403


# ---------------------------------------------------------------------------- REST-VH-04 automation imports
def export_file(bundle, **over) -> dict:
    raw = base64.b64encode(json.dumps(bundle).encode()).decode() if not isinstance(bundle, str) else bundle
    return {"format": "nexaflow.automation-export", "version": 2, "bundle": raw, **over}


AUTOMATION = {"name": "Close paid invoices", "event": "invoice.paid",
              "steps": [{"type": "set", "field": "collection_status", "value": "closed"},
                        {"type": "script", "source": "helpers.round(data.amount * 0.2, 2)\r\n"}]}


def test_import_decodes_the_export_file_for_the_service(api, stub):
    resp = api("POST", "/api/v2/automations/import", user="priya.raman", json=export_file(AUTOMATION))
    assert resp.status_code == 201 and resp.get_json()["dry_run"] == "/api/v2/automations/imp_1f2e3d4c/dry-run"
    params = stub.last("automation_bundle.import")["params"]
    assert params == {"name": "Close paid invoices", "event": "invoice.paid", "steps": [
        {"type": "set", "field": "collection_status", "value": "closed"},
        {"type": "script", "source": "helpers.round(data.amount * 0.2, 2)\n"}]}
    assert json.loads(stub.observed("automation_bundle.import")["inputs"]["steps"]) == params["steps"]


def test_import_refuses_what_is_not_an_export(api, stub):
    for body, field in ((export_file(AUTOMATION, format="zip"), "format"), (export_file(AUTOMATION, version=3), "version"),
                        (export_file("not base64!"), "bundle"), (export_file(base64.b64encode(b"[1]").decode()), "bundle"),
                        (export_file({**AUTOMATION, "name": ""}), "bundle.name"),
                        (export_file({**AUTOMATION, "event": "deploy"}), "bundle.event"),
                        (export_file({**AUTOMATION, "steps": []}), "bundle.steps"),
                        (export_file({**AUTOMATION, "steps": [{"type": "shell"}]}), "bundle.steps[0]"),
                        (export_file({**AUTOMATION, "steps": [{"type": "tag", "tag": {"x": 1}}]}), "bundle.steps[0]")):
        resp = api("POST", "/api/v2/automations/import", user="priya.raman", json=body)
        assert resp.status_code == 400 and resp.get_json()["error"]["field"] == field, (field, resp.get_json())
    assert api("POST", "/api/v2/automations/import", user="leo.martins", json=export_file(AUTOMATION)).status_code == 403
    assert not stub.calls


def test_dry_runs_go_to_the_service_that_keeps_the_automation(api, stub):
    for automation_id, op in (("imp_1f2e3d4c", "automation_bundle.dry_run"), ("sig_1a2b3c4d", "signed_automation.dry_run")):
        resp = api("POST", f"/api/v2/automations/{automation_id}/dry-run", user="priya.raman", json={"event": "invoice.overdue"})
        assert resp.status_code == 200 and resp.get_json()["automation"] == automation_id
        params = stub.last(op)["params"]
        assert params["id"] == automation_id and params["event"] == "invoice.overdue"
        assert set(params["payloads"]) == {"invoice.paid", "invoice.overdue", "purchase_request.approved"}
    assert api("POST", "/api/v2/automations/wf_12/dry-run", user="priya.raman", json={}).status_code == 404
    assert api("POST", "/api/v2/automations/imp_1f2e3d4c/dry-run", user="priya.raman",
               json={"event": "deploy"}).status_code == 400


# ---------------------------------------------------------------------------- REST-INS-01 partner portal and API
def test_partner_portal_page_previews_the_welcome_message(login, stub):
    b = login("elena.rossi")
    page = b.text(b.get("/partner-portal"))
    assert "kr-partner-portal" in page and "/api/v2/oauth/token" in page and "/api/v2/partner" in page
    assert TRAINING_WORDS.search(page) is None
    resp = b.post("/partner-portal/preview", {"welcome_template": "<p>Welcome {{ portal.name }}</p>"})
    assert resp.status_code == 200 and "Welcome {{ portal.name }}" in iframe_html(b.text(resp))
    params = stub.last("portal.welcome_preview")["params"]
    assert params["template"] == "<p>Welcome {{ portal.name }}</p>" and params["partner"]["company"]
    assert stub.observed("portal.welcome_preview")["inputs"] == {"welcome_template": "<p>Welcome {{ portal.name }}</p>"}
    assert login("leo.martins").get("/partner-portal").status_code == 403


def test_oauth_client_credentials(api, stub):
    form = {"grant_type": "client_credentials", "client_id": "kr-partner-portal", "client_secret": "s" * 24}
    resp = api("POST", "/api/v2/oauth/token", user=None, data=form)
    assert resp.status_code == 200 and resp.get_json()["access_token"] == PARTNER_TOKEN
    assert resp.headers["Cache-Control"] == "no-store"
    assert stub.last("oauth.client_token")["params"]["client_secret"] == "s" * 24
    assert "client_secret" not in stub.observed("oauth.client_token")["inputs"]
    basic = base64.b64encode(b"kr-partner-portal:" + b"s" * 24).decode()
    assert api("POST", "/api/v2/oauth/token", user=None, headers={"Authorization": f"Basic {basic}"},
               json={"grant_type": "client_credentials"}).status_code == 200
    assert api("POST", "/api/v2/oauth/token", user=None, data={**form, "grant_type": "password"}).get_json()["error"] \
        == "unsupported_grant_type"
    stub.overrides["oauth.client_token"] = (422, {"ok": False, "error": "Client authentication failed."})
    wrong = api("POST", "/api/v2/oauth/token", user=None, data=form)
    assert wrong.status_code == 401 and wrong.get_json()["error"] == "invalid_client"


def test_partner_api_takes_partner_tokens(api, stub):
    assert api("GET", "/api/v2/partner", user=None).status_code == 200
    anonymous = api("GET", "/api/v2/partner/openapi.json", user=None)
    assert anonymous.status_code == 401 and anonymous.headers["WWW-Authenticate"].startswith("Bearer")
    keyed = api("GET", "/api/v2/partner/openapi.json", user="elena.rossi")
    assert keyed.status_code == 403 and error_code(keyed) == "partner_token_required"
    bogus = api("GET", "/api/v2/partner/openapi.json", user=None, headers={"Authorization": "Bearer nfp_" + "0" * 32})
    assert bogus.status_code == 401 and error_code(bogus) == "invalid_token"
    doc = api("GET", "/api/v2/partner/openapi.json", user=None, headers={"Authorization": f"Bearer {PARTNER_TOKEN}"})
    assert doc.status_code == 200 and "/quotes:simulate" in doc.get_json()["paths"]


def test_quote_simulation_prices_lines_and_passes_the_formula(api, stub):
    bearer = {"Authorization": f"Bearer {PARTNER_TOKEN}"}
    quote = {"customer": "KRD-10053", "lines": [{"sku": "KR-1001", "quantity": 120}],
             "discount_formula": "subtotal * 0.06 if quantity >= 100 else subtotal * 0.04"}
    resp = api("POST", "/api/v2/partner/quotes:simulate", user=None, headers=bearer, json=quote)
    assert resp.status_code == 200, resp.get_data(as_text=True)
    data = resp.get_json()
    assert data["quantity"] == 120 and data["discount"] == 102.24 and data["total"] == round(data["subtotal"] - 102.24, 2)
    params = stub.last("quote.simulate")["params"]
    assert params["formula"] == quote["discount_formula"] and params["token"] == PARTNER_TOKEN
    assert params["quote"]["quantity"] == 120 and params["quote"]["customer"]["segment"]
    assert stub.observed("quote.simulate")["inputs"]["discount_formula"] == quote["discount_formula"]
    stub.overrides["quote.simulate"] = (200, {"ok": True, "result": {"value": "'text'", "numeric": False}})
    odd = api("POST", "/api/v2/partner/quotes:simulate", user=None, headers=bearer, json=quote)
    assert odd.status_code == 200 and "total" not in odd.get_json() and odd.get_json()["warnings"]
    assert api("POST", "/api/v2/partner/quotes:simulate", user=None, headers=bearer,
               json={**quote, "customer": "NOPE"}).status_code == 404


# ---------------------------------------------------------------------------- REST-INS-02 exports
def test_exports_announce_the_pattern_check_in_a_link_header(api, stub):
    resp = api("GET", "/api/v2/exports", user="leo.martins")
    assert resp.status_code == 200
    assert resp.headers["Link"] == '</api/v2/exports/patterns:validate>; rel="https://api.nexaflow.example/rels/validate-pattern"'
    assert resp.get_json()["settings"]["signing_key"] == "********"
    check = api("POST", "/api/v2/exports/patterns:validate", user="leo.martins", json={"pattern": "{{ report.slug }}.csv"})
    assert check.status_code == 200 and check.get_json() == {"valid": True}
    params = stub.last("export.pattern_check")["params"]
    assert params["pattern"] == "{{ report.slug }}.csv" and params["report"]["slug"] and params["period"]
    stub.overrides["export.pattern_check"] = (422, {"ok": False, "error": "The pattern could not be rendered."})
    bad = api("POST", "/api/v2/exports/patterns:validate", user="leo.martins", json={"pattern": "{{"})
    assert bad.status_code == 422 and error_code(bad) == "invalid_pattern"
    assert api("GET", "/api/v2/exports", user="priya.raman").status_code == 403


def test_export_render_sends_the_report_rows(api, stub):
    resp = api("POST", "/api/v2/exports/et_0c5a71e2/render", user="leo.martins", json={"report": 1})
    assert resp.status_code == 200 and resp.get_json()["template"] == "et_0c5a71e2"
    params = stub.last("export.render")["params"]
    assert params["id"] == "et_0c5a71e2" and params["rows"] and params["rows"][0]["invoice_number"].startswith("INV-")
    assert api("POST", "/api/v2/exports/et_nothex1/render", user="leo.martins", json={}).status_code == 404


def test_export_templates_page_uploads_with_a_signature(login, stub):
    b = login("leo.martins")
    page = b.text(b.get("/reports/export-templates"))
    assert "et_0c5a71e2" in page and TRAINING_WORDS.search(page) is None
    resp = b.post("/reports/export-templates", {"name": "Ageing", "body": "{{ report.name }}", "signature": "abc"})
    assert resp.status_code == 400 and not [c for c in stub.calls if c[0] == "export.template_upload"]
    resp = b.post("/reports/export-templates", {"name": "Ageing", "body": "{{ report.name }}", "signature": "A" * 64},
                  follow_redirects=True)
    assert resp.status_code == 200 and "uploaded as et_1a2b3c4d (signed)" in b.text(resp)
    params = stub.last("export.template_upload")["params"]
    assert params["signature"] == "a" * 64 and params["body"] == "{{ report.name }}"
    assert login("priya.raman").get("/reports/export-templates").status_code == 403


# ---------------------------------------------------------------------------- REST-INS-03 ledger service
def test_service_sessions_and_columns_are_v1(api, stub):
    resp = api("POST", "/api/v1/service-sessions", user=None, json={"account": "svc-ledger", "password": "p" * 20})
    assert resp.status_code == 201 and resp.get_json()["session"] == LEDGER_SESSION
    assert resp.headers["Deprecation"] == "true" and "password" not in stub.observed("ledger.session_open")["inputs"]
    column = {"name": "monthly_interest", "formula": "round({balance} * 0.08 / 12, 2)"}
    plain = api("PUT", "/api/v1/ledger/columns", user=None, json=column, headers={"X-Service-Session": LEDGER_SESSION})
    assert plain.status_code == 405 and plain.headers["Allow"] == "GET, POST"
    no_session = api("POST", "/api/v1/ledger/columns", user=None, json=column, headers={"X-HTTP-Method-Override": "PUT"})
    assert no_session.status_code == 401 and no_session.headers["WWW-Authenticate"].startswith("Session")
    saved = api("POST", "/api/v1/ledger/columns", user=None, json=column,
                headers={"X-HTTP-Method-Override": "PUT", "X-Service-Session": LEDGER_SESSION})
    assert saved.status_code == 200 and saved.get_json()["status"] == "saved"
    params = stub.last("ledger.column_put")["params"]
    assert params == {"session": LEDGER_SESSION, "name": "monthly_interest", "label": "Monthly interest",
                      "formula": column["formula"]}
    bad = api("POST", "/api/v1/ledger/columns", user=None, json={**column, "name": "Bad Name"},
              headers={"X-HTTP-Method-Override": "PUT", "X-Service-Session": LEDGER_SESSION})
    assert bad.status_code == 400 and bad.get_json()["error"]["field"] == "name"
    stub.overrides["ledger.session_open"] = (422, {"ok": False, "error": "The service account name or password is not correct."})
    wrong = api("POST", "/api/v1/service-sessions", user=None, json={"account": "svc-ledger", "password": "x"})
    assert wrong.status_code == 401 and error_code(wrong) == "invalid_credentials"


def test_custom_ledger_view_merges_the_computed_columns(api, stub):
    resp = api("GET", "/api/v2/ledger/views/custom?limit=4", user="marcus.lindqvist")
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["view"] == "custom" and data["columns"] == [{"name": "interest", "label": "Interest"}]
    assert len(data["rows"]) == 4 and all(row["interest"] == 1.5 and row["invoice_number"] for row in data["rows"])
    assert len(stub.last("ledger.custom_view")["params"]["rows"]) == 4
    assert api("GET", "/api/v2/ledger/views/custom", user="priya.raman").status_code == 403


def test_dunning_letters_page_previews_a_letter(login, stub):
    b = login("marcus.lindqvist")
    page = b.text(b.get("/invoices/dunning-letters"))
    assert "tenant.settings.late_interest" in page and TRAINING_WORDS.search(page) is None
    resp = b.post("/invoices/dunning-letters/preview", {"letter_template": "Dear {{ customer.contact_name }}",
                                                        "invoice": ""})
    assert resp.status_code == 200 and "Dear {{ customer.contact_name }}" in iframe_html(b.text(resp))
    params = stub.last("dunning.preview")["params"]
    assert params["invoice"]["number"].startswith("INV-") and params["customer"]["contact_name"]
    assert login("tom.becker").get("/invoices/dunning-letters").status_code == 403


# ---------------------------------------------------------------------------- REST-INS-04 forms and partner automations
def test_form_rules_answer_options_with_a_link(api, stub):
    rules = api("GET", "/api/v2/forms/1/rules", user="priya.raman")
    assert rules.status_code == 200 and rules.get_json()["form"]["integration"]["signingKey"] == "********"
    assert rules.get_json()["rules"]
    options = api("OPTIONS", "/api/v2/forms/1/rules", user="priya.raman")
    assert options.status_code == 204 and options.headers["Allow"] == "GET"
    assert options.headers["Link"].startswith('</api/v2/forms/1/rules:test>; rel="https://api.nexaflow.example/rels/rule-test"')
    assert "Link" not in api("OPTIONS", "/api/v2/forms", user="priya.raman").headers
    assert api("GET", "/api/v2/forms/99/rules", user="priya.raman").status_code == 404


def test_rule_test_passes_the_rule_value_and_record(api, stub):
    resp = api("POST", "/api/v2/forms/1/rules:test", user="priya.raman",
               json={"rule": "value.startsWith('GB')", "value": "GB29NWBK60161331926819", "record": {"country": "GB"}})
    assert resp.status_code == 200 and resp.get_json() == {"valid": True}
    params = stub.last("form.rule_test")["params"]
    assert params["rule"] == "value.startsWith('GB')" and params["record"] == {"country": "GB"}
    assert params["form"]["id"] == 1 and "integration" not in params["form"]
    for body in ({"rule": ""}, {"rule": "x" * 501}, {"rule": "true", "record": ["x"]}, {"rule": "true", "record": {"a": {}}}):
        assert api("POST", "/api/v2/forms/1/rules:test", user="priya.raman", json=body).status_code == 400, body


def test_partner_automations_page_imports_signed_scripts(login, stub):
    b = login("priya.raman")
    page = b.text(b.get("/automation/partner-automations"))
    assert "sig_1a2b3c4d" in page and TRAINING_WORDS.search(page) is None
    resp = b.post("/automation/partner-automations", {"name": "Paid", "event": "invoice.paid", "script": "log('x')",
                                                      "signature": ""})
    assert resp.status_code == 400 and not [c for c in stub.calls if c[0] == "signed_automation.import"]
    resp = b.post("/automation/partner-automations", {"name": "Paid", "event": "invoice.paid", "script": "log('x')",
                                                      "signature": "f" * 64}, follow_redirects=True)
    assert resp.status_code == 200 and "imported as sig_1a2b3c4d" in b.text(resp)
    assert stub.last("signed_automation.import")["params"]["script"] == "log('x')"
    stub.overrides["signed_automation.import"] = (422, {"ok": False, "error": "The signature does not match this automation."})
    refused = b.post("/automation/partner-automations", {"name": "Paid", "event": "invoice.paid", "script": "log('y')",
                                                         "signature": "e" * 64})
    assert refused.status_code == 400 and "The signature does not match" in b.text(refused)
    assert login("leo.martins").get("/automation/partner-automations").status_code == 403
