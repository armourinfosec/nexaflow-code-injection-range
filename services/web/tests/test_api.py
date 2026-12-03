"""The REST API: key authentication, OpenAPI documents, request formats, method override, rate limits and
batches, and how each resource hands its input to the service that owns it."""
from __future__ import annotations

import base64
import json
import re
from pathlib import Path

import pytest

from nexaflow.api import keys
from test_pages import TRAINING_WORDS

STATIC = Path(__file__).resolve().parents[1] / "nexaflow" / "static"


@pytest.fixture()
def api(app, tmp_path):
    previous = app.config.get("API_RATE_FILE")
    app.config["API_RATE_FILE"] = str(tmp_path / "rate.json")
    client = app.test_client()

    def call(method, path, user="marcus.lindqvist", *, key=None, headers=None, **kw):
        hdrs = dict(headers or {})
        if user is not None:
            hdrs.setdefault("X-API-Key", key or keys.api_key(user, app.config["SECRET_KEY"]))
        return client.open(path, method=method, headers=hdrs, **kw)

    yield call
    app.config["API_RATE_FILE"] = previous


def error_code(resp) -> str:
    return resp.get_json()["error"]["code"]


# ---------------------------------------------------------------------------- keys and authentication
def test_requests_without_a_valid_key_get_401(api):
    for kw in ({"user": None}, {"key": "nfk_" + "0" * 32}, {"key": "not-a-key"}):
        resp = api("GET", "/api/v2/me", **kw)
        assert resp.status_code == 401 and error_code(resp) == "unauthorized"
        assert resp.headers["WWW-Authenticate"].startswith("Bearer")
        assert resp.is_json


def test_key_in_header_or_bearer_identifies_the_account(app, api):
    resp = api("GET", "/api/v2/me", user="leo.martins")
    assert resp.status_code == 200 and resp.get_json()["username"] == "leo.martins"
    bearer = keys.api_key("priya.raman", app.config["SECRET_KEY"])
    resp = api("GET", "/api/v2/me", user=None, headers={"Authorization": f"Bearer {bearer}"})
    assert resp.get_json()["username"] == "priya.raman"


def test_api_key_shown_on_account_and_developers(app, login):
    expected = keys.api_key("tom.becker", app.config["SECRET_KEY"])
    assert re.fullmatch(r"nfk_[0-9a-f]{32}", expected)
    assert expected != keys.api_key("leo.martins", app.config["SECRET_KEY"])
    b = login("tom.becker")
    for path in ("/account", "/developers"):
        page = b.text(b.get(path))
        assert expected in page, path
        assert re.findall(r"nfk_[0-9a-f]{32}", page) and set(re.findall(r"nfk_[0-9a-f]{32}", page)) == {expected}
    menu = b.text(b.get("/dashboard"))
    assert 'href="/developers"' in menu


def test_api_requests_need_no_session_or_csrf_token(api, stub):
    resp = api("POST", "/api/v2/notifications/check", user="priya.raman", json={"body": "Hello"})
    assert resp.status_code == 200 and resp.get_json() == {"deliverable": True}


def test_permissions_follow_the_role(api, stub):
    resp = api("POST", "/api/v2/quotes/preview", user="tom.becker",
               json={"customer": "KRD-10053", "lines": [{"sku": "KR-1001", "quantity": 1}]})
    assert resp.status_code == 403 and error_code(resp) == "forbidden"
    assert not stub.calls


# ---------------------------------------------------------------------------- documents and client
def test_openapi_documents(api):
    v2 = api("GET", "/api/openapi.json", user=None)
    assert v2.status_code == 200
    doc = v2.get_json()
    assert doc["openapi"].startswith("3.") and doc["servers"] == [{"url": "/api/v2"}]
    assert {"/quotes/preview", "/messages/preview", "/reports/{report_id}/render", "/notifications/check", "/batch",
            "/ledger", "/receipts/{payment_id}", "/webhooks/{name}/test", "/customers/{account}/statement"} <= set(doc["paths"])
    assert not [p for p in doc["paths"] if "internal" in p]
    statement = doc["paths"]["/customers/{account}/statement"]["get"]
    assert "footer" not in json.dumps(statement)
    assert doc["components"]["securitySchemes"]["ApiKey"]["name"] == "X-API-Key"
    assert doc["paths"]["/webhooks/{name}/test"]["post"]["requestBody"]["content"]["application/json"]["schema"][
        "properties"]["transform"]["type"] == "string"
    fields = [p for p in doc["paths"]["/reports/{report_id}/render"]["post"]["parameters"] if p["name"] == "fields"][0]
    assert "header_html" in fields["schema"]["items"]["enum"]
    assert "X-HTTP-Method-Override" in doc["info"]["description"]
    v1 = api("GET", "/api/v1/openapi.json", user=None).get_json()
    params = v1["paths"]["/customers/{account}/statement"]["get"]["parameters"]
    assert v1["servers"] == [{"url": "/api/v1"}] and any(p["name"] == "footer" for p in params)
    for text in (json.dumps(doc), json.dumps(v1), (STATIC / "js" / "api-client.js").read_text()):
        hit = TRAINING_WORDS.search(text)
        assert hit is None, text[max(hit.start() - 60, 0):hit.end() + 60]


def test_javascript_client_is_served(app):
    resp = app.test_client().get("/static/js/api-client.js")
    text = resp.get_data(as_text=True)
    resp.close()
    assert resp.status_code == 200 and "class NexaFlowClient" in text
    assert "/internal/rules/evaluate" in text and "X-HTTP-Method-Override" in text


def test_unknown_resources_and_errors_are_json(api):
    resp = api("GET", "/api/v2/nothing-here")
    assert resp.status_code == 404 and error_code(resp) == "not_found"
    resp = api("GET", "/api/v3/me")
    assert resp.status_code == 404 and resp.is_json


# ---------------------------------------------------------------------------- REST-01 quotes
QUOTE = {"customer": "KRD-10053", "lines": [{"sku": "KR-1001", "quantity": 50}]}


def test_quote_notes_must_be_an_array_of_objects(api, stub):
    for notes, field in (("Deliver on Monday", "notes"), (["Deliver on Monday"], "notes[0]"),
                         ([{"audience": "everyone", "text": "x"}], "notes[0].audience"),
                         ([{"audience": "customer", "text": 5}], "notes[0].text")):
        resp = api("POST", "/api/v2/quotes/preview", json={**QUOTE, "notes": notes})
        assert resp.status_code == 400 and resp.get_json()["error"]["field"] == field, notes
    assert "audience" in api("POST", "/api/v2/quotes/preview", json={**QUOTE, "notes": "x"}).get_json()["error"]["message"]
    assert not stub.calls


def test_quote_preview_sends_the_notes_to_the_renderer(api, stub):
    notes = [{"audience": "customer", "text": "Delivery from the Leeds hub."}, {"audience": "internal", "text": "Margin ok"}]
    resp = api("POST", "/api/v2/quotes/preview", json={**QUOTE, "notes": notes})
    assert resp.status_code == 200, resp.get_data(as_text=True)
    data = resp.get_json()
    assert data["quote"]["subtotal"] == 710.0 and data["quote"]["total"] == 852.0
    assert "Delivery from the Leeds hub." in data["html"] and "Margin ok" not in data["html"]
    params = stub.last("quote.preview")["params"]
    assert params["notes"] == notes and params["quote"]["lines"][0]["sku"] == "KR-1001"
    obs = stub.observed("quote.preview")
    assert obs["worker"] == "api-quote-notes" and obs["actor"] == "marcus.lindqvist"
    assert "Delivery from the Leeds hub." in obs["inputs"]["notes"] and '"quantity": 50' in obs["inputs"]["lines"]


def test_quote_preview_refuses_other_content_types(api, stub):
    resp = api("POST", "/api/v2/quotes/preview", data="customer=KRD-10053",
               content_type="application/x-www-form-urlencoded")
    assert resp.status_code == 415 and error_code(resp) == "unsupported_media_type"
    resp = api("POST", "/api/v2/quotes/preview", data="{not json", content_type="application/json")
    assert resp.status_code == 400 and error_code(resp) == "invalid_json"


# ---------------------------------------------------------------------------- REST-02 messages: JSON, form, XML
def test_message_preview_accepts_json_form_and_xml(api, stub):
    body = "Hi {customer.first_name}, invoice {invoice.number} is attached."
    xml = ("<message><template>invoice-issued</template><customer>KRD-10053</customer>"
           f"<body><![CDATA[{body}]]></body></message>")
    for kw, fmt in (({"json": {"template": "invoice-issued", "body": body}}, "json"),
                    ({"data": {"template": "invoice-issued", "body": body}}, "form"),
                    ({"data": xml, "content_type": "application/xml"}, "xml"),
                    ({"data": xml, "content_type": "text/xml; charset=utf-8"}, "xml")):
        resp = api("POST", "/api/v2/messages/preview", user="tom.becker", **kw)
        assert resp.status_code == 200, (fmt, resp.get_data(as_text=True))
        assert resp.get_json()["format"] == fmt
        params = stub.last("partner_message.preview")["params"]
        assert params["format"] == fmt and params["body"] == body and params["sample"]["customer"]["company"]
    assert stub.observed("partner_message.preview")["inputs"]["body"] == body


def test_message_preview_defaults_to_the_stored_template(api, stub):
    resp = api("POST", "/api/v2/messages/preview", user="tom.becker", json={"template": "invoice-issued"})
    assert resp.status_code == 200
    assert "{invoice.number}" in stub.last("partner_message.preview")["params"]["body"]
    assert api("POST", "/api/v2/messages/preview", user="tom.becker", json={"template": "nope"}).status_code == 404


@pytest.mark.parametrize("document", [
    '<?xml version="1.0"?><!DOCTYPE message [<!ENTITY x "13983751">]><message><template>invoice-issued</template>'
    "<body>&x;</body></message>",
    '<!DOCTYPE message SYSTEM "file:///etc/passwd"><message><template>invoice-issued</template></message>',
    '<!DOCTYPE message [<!ENTITY % p SYSTEM "http://example.com/x.dtd"> %p;]><message/>',
])
def test_xml_with_a_dtd_or_entities_is_refused(api, stub, document):
    resp = api("POST", "/api/v2/messages/preview", user="tom.becker", data=document, content_type="application/xml")
    assert resp.status_code == 400 and error_code(resp) == "invalid_xml"
    assert "not allowed" in resp.get_json()["error"]["message"]
    assert not stub.calls


def test_xml_character_references_work_and_bad_xml_is_refused(api, stub):
    doc = "<message><template>invoice-issued</template><body>Caf&#xE9; &amp; co {customer.first_name}</body></message>"
    resp = api("POST", "/api/v2/messages/preview", user="tom.becker", data=doc, content_type="application/xml")
    assert resp.status_code == 200 and stub.last("partner_message.preview")["params"]["body"] == "Café & co {customer.first_name}"
    for bad in ("<message><body>x</message>", "<note><template>invoice-issued</template></note>"):
        resp = api("POST", "/api/v2/messages/preview", user="tom.becker", data=bad, content_type="application/xml")
        assert resp.status_code == 400
    resp = api("POST", "/api/v2/messages/preview", user="tom.becker", data="x", content_type="text/plain")
    assert resp.status_code == 415


# ---------------------------------------------------------------------------- REST-03 statements, v1 and v2
def test_statement_v2_has_no_footer_and_v1_passes_it(api, stub):
    resp = api("GET", "/api/v2/customers/KRD-10053/statement?footer=Hello", user="aisha.khan")
    assert resp.status_code == 200 and resp.get_json()["customer"]["account_number"] == "KRD-10053"
    assert stub.last("statement.render")["params"]["footer"] == ""
    resp = api("GET", "/api/v1/customers/KRD-10053/statement?footer=Call+accounts", user="aisha.khan")
    assert resp.status_code == 200 and "Call accounts" in resp.get_json()["statement_html"]
    assert resp.headers["Deprecation"] == "true" and "successor-version" in resp.headers["Link"]
    assert stub.last("statement.render")["params"]["footer"] == "Call accounts"
    assert stub.observed("statement.render")["inputs"] == {"footer": "Call accounts"}
    assert api("GET", "/api/v1/customers/NOPE/statement", user="aisha.khan").status_code == 404
    assert api("GET", "/api/v1/customers/KRD-10053/statement", user=None).status_code == 401


# ---------------------------------------------------------------------------- REST-04 sparse fieldsets
def test_report_render_returns_the_header_only_when_asked(api, stub):
    resp = api("POST", "/api/v2/reports/1/render", user="leo.martins", json={"header": "<h1>{{ report.name }}</h1>"})
    assert resp.status_code == 200
    assert set(resp.get_json()) == {"id", "name", "dataset", "period", "row_count", "generated_at"}
    assert not stub.calls
    resp = api("POST", "/api/v2/reports/1/render?fields=id,name,header_html", user="leo.martins",
               json={"header": "<h1>{{ report.name }}</h1>"})
    assert resp.status_code == 200 and set(resp.get_json()) == {"id", "name", "header_html"}
    assert stub.last("report.render")["params"]["header"] == "<h1>{{ report.name }}</h1>"
    assert stub.observed("report.render")["inputs"] == {"header": "<h1>{{ report.name }}</h1>"}
    resp = api("POST", "/api/v2/reports/1/render?fields=id,secrets", user="leo.martins", json={})
    assert resp.status_code == 400 and "header_html" in resp.get_json()["error"]["message"]


# ---------------------------------------------------------------------------- REST-05 rate limit and batch
def test_notification_checks_are_rate_limited(api, stub):
    for i in range(10):
        resp = api("POST", "/api/v2/notifications/check", user="priya.raman", json={"body": "x"})
        assert resp.status_code == 200, i
        assert resp.headers["X-RateLimit-Remaining"] == str(9 - i)
    resp = api("POST", "/api/v2/notifications/check", user="priya.raman", json={"body": "x"})
    assert resp.status_code == 429 and error_code(resp) == "rate_limited" and int(resp.headers["Retry-After"]) > 0
    assert len(stub.calls) == 10
    # another key has its own allowance
    assert api("POST", "/api/v2/notifications/check", user="dana.okafor", json={"body": "x"}).status_code == 200


def test_a_batch_runs_up_to_50_checks_as_one_request(api, stub):
    for _ in range(10):
        api("POST", "/api/v2/notifications/check", user="priya.raman", json={"body": "x"})
    stub.overrides["notification.check"] = lambda p: (200, {"ok": True, "result": {"deliverable": "yes" in p["body"]}})
    requests = [{"id": f"c{i}", "method": "POST", "path": "/api/v2/notifications/check",
                 "body": {"body": "yes" if i % 2 else "no"}} for i in range(50)]
    resp = api("POST", "/api/v2/batch", user="priya.raman", json={"requests": requests})
    assert resp.status_code == 200, resp.get_data(as_text=True)
    out = resp.get_json()["responses"]
    assert [r["id"] for r in out] == [f"c{i}" for i in range(50)]
    assert all(r["status"] == 200 for r in out)
    assert [r["body"]["deliverable"] for r in out] == [bool(i % 2) for i in range(50)]
    assert len([c for c in stub.calls if c[0] == "notification.check"]) == 60
    too_many = api("POST", "/api/v2/batch", user="priya.raman", json={"requests": requests + requests[:1]})
    assert too_many.status_code == 400


def test_batch_items_report_their_own_errors(api, stub):
    resp = api("POST", "/api/v2/batch", user="priya.raman", json={"requests": [
        {"method": "GET", "path": "/api/v2/me"},
        {"method": "POST", "path": "/api/v2/batch", "body": {"requests": []}},
        {"method": "DELETE", "path": "/api/v2/me"},
        {"method": "GET", "path": "/api/v2/nothing"},
        {"method": "GET", "path": "/api/v1/customers/KRD-10053/statement"},
        {"method": "POST", "path": "/api/v2/notifications/check", "body": {}}]})
    statuses = [r["status"] for r in resp.get_json()["responses"]]
    assert statuses == [200, 400, 405, 404, 404, 400]
    assert resp.get_json()["responses"][0]["body"]["username"] == "priya.raman"
    for _ in range(10):
        api("POST", "/api/v2/batch", user="priya.raman", json={"requests": [{"method": "GET", "path": "/api/v2/me"}]})
    assert api("POST", "/api/v2/batch", user="priya.raman",
               json={"requests": [{"method": "GET", "path": "/api/v2/me"}]}).status_code == 429


# ---------------------------------------------------------------------------- REST-06 ledger cursor
def decode(cursor: str) -> dict:
    return json.loads(base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)))


def encode(state: dict) -> str:
    return base64.urlsafe_b64encode(json.dumps(state).encode()).decode().rstrip("=")


def test_ledger_pages_carry_their_columns_in_the_cursor(api, stub):
    resp = api("GET", "/api/v2/ledger?limit=20", user="leo.martins")
    assert resp.status_code == 200
    data = resp.get_json()
    assert len(data["rows"]) == 20 and data["rows"][0]["vat"] == 1.5
    assert stub.last("ledger.compute")["params"]["columns"] == {"vat": "round({amount} / 6, 2)"}
    state = decode(data["next_cursor"])
    assert state == {"after": 20, "columns": {"vat": "round({amount} / 6, 2)"}}
    cursor = encode({"after": 20, "columns": {"vat": "round({amount} * 0.2, 2)", "gross": "{amount}"}})
    resp = api("GET", f"/api/v2/ledger?cursor={cursor}", user="leo.martins")
    assert resp.status_code == 200 and resp.get_json()["rows"][0]["gross"] == 1.5
    assert stub.last("ledger.compute")["params"]["columns"]["vat"] == "round({amount} * 0.2, 2)"
    obs = stub.observed("ledger.compute")
    assert obs["inputs"]["cursor"] == cursor and "round(" in obs["inputs"]["columns"]
    for bad in ("not-base64!!", encode([1, 2]), encode({"after": -1}), encode({"after": 0, "columns": {"Bad Name": "1"}}),
                encode({"after": 0, "columns": {f"c{i}": "1" for i in range(6)}})):
        resp = api("GET", f"/api/v2/ledger?cursor={bad}", user="leo.martins")
        assert resp.status_code == 400 and error_code(resp) == "invalid_cursor", bad


# ---------------------------------------------------------------------------- REST-07 method override
def test_patch_is_refused_unless_sent_as_post_with_an_override(api, stub):
    draft = {"template": "<p>{{ payment.customer.name }}</p>"}
    resp = api("PATCH", "/api/v2/receipts/1", json=draft)
    assert resp.status_code == 405 and error_code(resp) == "method_not_allowed" and resp.headers["Allow"] == "GET, POST"
    assert "X-HTTP-Method-Override" in resp.get_json()["error"]["message"]
    for method in ("PUT", "DELETE"):
        assert api(method, "/api/v2/receipts/1", json=draft).status_code == 405
    resp = api("POST", "/api/v2/receipts/1", json=draft)
    assert resp.status_code == 405 and resp.headers["Allow"] == "GET, PATCH"
    assert not stub.calls
    resp = api("POST", "/api/v2/receipts/1", json=draft, headers={"X-HTTP-Method-Override": "PATCH"})
    assert resp.status_code == 200 and resp.get_json()["source"] == "draft"
    assert stub.last("receipt.render")["params"]["template"] == draft["template"]
    assert stub.observed("receipt.render")["inputs"] == {"template": draft["template"]}
    resp = api("GET", "/api/v2/receipts/1")
    assert resp.status_code == 200 and resp.get_json()["source"] == "published"
    assert stub.last("receipt.render")["params"]["template"] == ""
    assert api("GET", "/api/v2/receipts/1", headers={"X-HTTP-Method-Override": "PATCH"}).status_code == 400
    assert api("POST", "/api/v2/receipts/1", json=draft, headers={"X-HTTP-Method-Override": "TRACE"}).status_code == 400
    resp = api("POST", "/api/v2/receipts/1", user="leo.martins", json=draft, headers={"X-HTTP-Method-Override": "PATCH"})
    assert resp.status_code == 403


# ---------------------------------------------------------------------------- REST-08 and REST-09
def test_rule_evaluation_endpoint_exists_beside_the_document(api, stub):
    resp = api("POST", "/api/v2/internal/rules/evaluate", user="priya.raman",
               json={"condition": "amount > 25000", "request": "PR-2026-0002"})
    assert resp.status_code == 200 and resp.get_json() == {"request": "PR-2026-0002", "matched": True, "value": True}
    params = stub.last("rule.evaluate")["params"]
    assert params["condition"] == "amount > 25000" and params["request"]["costCenter"] == "CS-810"
    assert stub.observed("rule.evaluate")["worker"] == "api-internal-rules"
    assert api("POST", "/api/v2/internal/rules/evaluate", user="leo.martins", json={"condition": "true"}).status_code == 403


def test_webhook_transform_is_passed_through(api, stub):
    hooks = api("GET", "/api/v2/webhooks", user="priya.raman").get_json()["webhooks"]
    assert {h["name"] for h in hooks} == {"erp-sync", "finance-chat", "warehouse-dispatch"}
    resp = api("POST", "/api/v2/webhooks/erp-sync/test", user="priya.raman", json={"transform": "flat"})
    assert resp.status_code == 200 and resp.get_json()["event"] == "invoice.paid"
    params = stub.last("webhook.test")["params"]
    assert params["transform"] == "flat" and params["payload"]["invoice_number"]
    obj = {"type": "pick", "fields": ["amount"]}
    api("POST", "/api/v2/webhooks/erp-sync/test", user="priya.raman", json={"transform": obj})
    assert stub.last("webhook.test")["params"]["transform"] == obj
    assert json.loads(stub.observed("webhook.test")["inputs"]["transform"]) == obj
    assert api("POST", "/api/v2/webhooks/erp-sync/test", user="priya.raman", json={"transform": ["flat"]}).status_code == 400
    assert api("POST", "/api/v2/webhooks/erp-sync/test", user="priya.raman",
               json={"event": "purchase_request.approved"}).status_code == 400
    assert api("POST", "/api/v2/webhooks/nope/test", user="priya.raman", json={}).status_code == 404
