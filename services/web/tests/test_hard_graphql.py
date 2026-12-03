"""The GraphQL APIs in front of the Very Hard and Insane GraphQL labs (GQL-VH-01 … GQL-INS-04).

NexaFlow's side of each lab is ordinary API work, identical in both builds: the report builder schema's newer
fields (layout, email block and theme previews, caption checks and shared dashboards, the retired automation
guard, inbound event replays, approval document checks), the document designer's and the campaign editor's
request rules, the theme scanner, the notifications API with its alias, cost and rate limits and its bulk
requests, the schema a helpdesk integration token or an approval delegation opens, the signed inbound events
route, and the role pages behind the chains (shared dashboards, agent signature, approval delegation). Every
resolver and handler reads the request, loads records and hands the values to the lab's service (workers.call);
nothing here renders or evaluates (test_static_guard). The tests use the stubbed services of conftest.py.
"""
from __future__ import annotations

import json
import re

import pytest

from test_api import api, error_code  # noqa: F401 - the api fixture
from test_graphql import codes, data, errors, gql  # noqa: F401 - the gql fixture
from test_pages import TRAINING_WORDS

HELPDESK_TOKEN = "hdi_" + "a" * 24          # the token the stubbed helpdesk service accepts
NOTIFICATIONS = "/graphql/notifications"
FIELDS_QUERY = '{ __type(name: "%s") { fields(includeDeprecated: %s) { name isDeprecated args { name } } } }'
HIDDEN_ON_DEVELOPERS = ("layoutPreview", "LayoutSyntax", "SQUARE_BRACKET", "deliverabilityCheck", "emailBlockPreview",
                        "themePreview", "ThemeInput", "templateLint", "automationGuard", "replayInboundEvent",
                        "documentTemplateCheck", "simulateLegacyRoute", "X-Integration-Token",
                        "upsertReplyTemplate", "replyTemplatePreview", "webhooks/inbound", "X-NexaFlow-Signature",
                        "JSON array")


def calls(stub, op: str) -> list:
    return [body for name, body in stub.calls if name == op]


def field_names(resp) -> dict:
    return {f["name"]: f for f in data(resp)["__type"]["fields"]}


def assert_blocked(resp, rule: str) -> None:
    assert resp.status_code == 403 and resp.headers.get("X-Firewall-Rule") == rule, resp.get_data(as_text=True)
    assert errors(resp) == [{"message": f"The request was blocked by the API firewall (rule {rule}).",
                             "extensions": {"code": "REQUEST_BLOCKED", "rule": rule}}]


# ---------------------------------------------------------------------------- what the schema and the docs show
def test_new_fields_are_listed_by_introspection(gql):
    query = field_names(gql(FIELDS_QUERY % ("Query", "false")))
    for name in ("layoutPreview", "emailBlockPreview", "themePreview", "templateLint", "sharedDashboard",
                 "documentTemplateCheck"):
        assert name in query, name
    assert "automationGuard" not in query
    retired = field_names(gql(FIELDS_QUERY % ("Query", "true")))["automationGuard"]
    assert retired["isDeprecated"] is True and [a["name"] for a in retired["args"]] == ["expression", "sample"]
    mutations = field_names(gql(FIELDS_QUERY % ("Mutation", "true")))
    assert "replayInboundEvent" in mutations
    for name in ("simulateLegacyRoute", "upsertReplyTemplate"):
        assert name not in mutations and name not in query
    assert "replyTemplates" not in query and "replyTemplatePreview" not in query
    syntax = data(gql('{ __type(name: "LayoutSyntax") { enumValues { name description } } }'))["__type"]
    assert [v["name"] for v in syntax["enumValues"]] == ["STANDARD", "SQUARE_BRACKET"]
    lint = data(gql('{ __type(name: "Query") { fields { name description } } }'))["__type"]["fields"]
    assert "tenant.sharing.linkTtl" in [f for f in lint if f["name"] == "templateLint"][0]["description"]


def test_every_schema_variant_reads_like_a_product(gql, stub):
    stub.overrides["delegation.status"] = (200, {"ok": True, "result": {"delegated": True}})
    full = """{ __schema { description types { name description fields(includeDeprecated: true) { name
      description args(includeDeprecated: true) { name description } } inputFields { name description }
      enumValues { name description } } } }"""
    for path, user, headers in (("/graphql", "priya.raman", {"X-Integration-Token": HELPDESK_TOKEN}),
                                (NOTIFICATIONS, "priya.raman", {})):
        text = json.dumps(data(gql(full, user=user, path=path, headers=headers)))
        hits = sorted({m.group(0).lower() for m in TRAINING_WORDS.finditer(text)})
        assert not hits, (path, hits)
        if path == "/graphql":
            assert "simulateLegacyRoute" in text and "upsertReplyTemplate" in text


def test_developers_page_names_the_notifications_api_but_no_way_in(login):
    for user in ("priya.raman", "leo.martins"):
        b = login(user)
        page = b.text(b.get("/developers"))
        assert "/graphql/notifications" in page and "at most 5 aliases" in page
        for hidden in HIDDEN_ON_DEVELOPERS:
            assert hidden not in page, (user, hidden)
        assert TRAINING_WORDS.search(re.sub(r'<script[^>]*src="[^"]*"></script>', "", page)) is None


# ---------------------------------------------------------------------------- GQL-VH-01 layoutPreview
def test_layout_preview_passes_the_body_and_the_syntax(gql, stub):
    query = 'query L($b: String!) { layoutPreview(input: {body: $b, syntax: SQUARE_BRACKET}) { syntax html } }'
    out = data(gql(query, {"b": "<h1>[=customer.name]</h1>"}, user="tom.becker"))["layoutPreview"]
    assert out["syntax"] == "SQUARE_BRACKET" and "[=customer.name]" in out["html"]
    params = stub.last("layout_preview.render")["params"]
    assert params["body"] == "<h1>[=customer.name]</h1>" and params["syntax"] == "square_bracket"
    assert params["customer"]["name"] and params["customer"]["account_number"].startswith("KRD-")
    assert params["document"]["title"] == "Statement of account" and params["sender"]["full_name"] == "Tom Becker"
    assert set(params["org"]) == {"name", "legal_name"}
    assert stub.observed("layout_preview.render")["inputs"] == {"body": "<h1>[=customer.name]</h1>",
                                                                "syntax": "square_bracket"}
    out = data(gql('{ layoutPreview(input: {body: "<p>{customer.name}</p>"}) { syntax } }', user="tom.becker"))
    assert out["layoutPreview"]["syntax"] == "STANDARD"
    assert stub.last("layout_preview.render")["params"]["syntax"] == "standard"
    resp = gql('{ layoutPreview(input: {body: "x"}) { html } }', user="leo.martins")
    assert codes(resp) == ["FORBIDDEN"]
    stub.overrides["layout_preview.render"] = (422, {"ok": False, "error": "The layout uses an unknown field: x."})
    resp = gql('{ layoutPreview(input: {body: "{x}"}) { html } }', user="tom.becker")
    assert codes(resp) == ["RENDER_FAILED"] and errors(resp)[0]["message"] == "The layout uses an unknown field: x."


@pytest.mark.parametrize("body, variables, rule", [
    ('"${7*7}"', None, "GQL-LP-1"), ('"#{7*7}"', None, "GQL-LP-2"), ('"<#if true>x</#if>"', None, "GQL-LP-3"),
    ('"<@x/>"', None, "GQL-LP-4"), (r'"\u0024{7*7}"', None, "GQL-LP-1"), ('"$ {7*7}"', None, "GQL-LP-1"),
    ('"＄{7*7}"', None, "GQL-LP-1"), ('"""<#list 1..2 as x></#list>"""', None, "GQL-LP-3"),
    ("$b", {"b": "${7*7}"}, "GQL-LP-1"), ("$b", {"b": "x" * 301}, "GQL-LP-LEN")])
def test_layout_rules_read_every_decoded_string(gql, stub, body, variables, rule):
    query = ("query L($b: String!) { " if variables else "{ ") + f"layoutPreview(input: {{body: {body}}}) {{ html }} }}"
    assert_blocked(gql(query, variables, user="tom.becker"), rule)
    assert not calls(stub, "layout_preview.render")


def test_layout_rules_apply_only_to_layout_previews(gql, stub):
    assert data(gql('{ layoutPreview(input: {body: "[= 6 * 7 ]", syntax: SQUARE_BRACKET}) { html } }',
                    user="tom.becker"))
    assert stub.last("layout_preview.render")["inputs" if False else "params"]["body"] == "[= 6 * 7 ]"
    # another field with the same characters is not screened by the document designer's rules
    assert gql('{ templateLint(body: "${x}") { ok } }').status_code == 200


# ---------------------------------------------------------------------------- GQL-VH-02 the notifications API
def checks(n: int, template: str = "x", start: int = 0) -> str:
    return " ".join(f'c{start + i}: deliverabilityCheck(template: "{template}")' for i in range(n))


def test_notification_templates_and_delivery_checks(gql, stub):
    templates = data(gql("{ notificationTemplates { name workflow channel subject body } }", path=NOTIFICATIONS,
                         user="priya.raman"))["notificationTemplates"]
    relay = [t for t in templates if t["workflow"] == "system"]
    assert relay and "{{ relay.host }}" in relay[0]["body"] and len(templates) > 1
    query = 'query D($t: String!) { deliverabilityCheck(template: $t, subject: "Approval needed") }'
    assert data(gql(query, {"t": "{{ request.number }}"}, path=NOTIFICATIONS, user="priya.raman")) == {
        "deliverabilityCheck": True}
    params = stub.last("deliverability.check")["params"]
    assert params["body"] == "{{ request.number }}" and params["subject"] == "Approval needed"
    assert params["sample"]["request"]["number"].startswith("PR-") and params["sample"]["approver"]["full_name"] == \
        "Priya Raman"
    assert params["sample"]["workflow"]["name"] and "relay" not in params["sample"]
    assert stub.observed("deliverability.check")["inputs"] == {"subject": "Approval needed",
                                                               "template": "{{ request.number }}"}
    assert data(gql('{ deliverabilityCheck(template: "{% if false %}x{% endif %}") }', path=NOTIFICATIONS,
                    user="priya.raman")) == {"deliverabilityCheck": False}
    resp = gql('{ deliverabilityCheck(template: "x") }', path=NOTIFICATIONS, user="leo.martins")
    assert codes(resp) == ["FORBIDDEN"]
    resp = gql('{ deliverabilityCheck(template: "x", request: "PR-1900-0001") }', path=NOTIFICATIONS,
               user="priya.raman")
    assert codes(resp) == ["NOT_FOUND"]
    stub.overrides["deliverability.check"] = (422, {"ok": False, "error": "Enter the notification message."})
    resp = gql('{ deliverabilityCheck(template: "x") }', path=NOTIFICATIONS, user="priya.raman")
    assert codes(resp) == ["INVALID_TEMPLATE"]
    assert codes(gql('{ deliverabilityCheck(template: " ") }', path=NOTIFICATIONS, user="priya.raman")) == [
        "BAD_USER_INPUT"]
    # the report builder schema is not served here
    assert codes(gql("{ viewer { username } }", path=NOTIFICATIONS)) == ["GRAPHQL_VALIDATION_FAILED"]


def test_notifications_limit_aliases_and_cost_per_operation(gql, stub):
    assert data(gql("{ " + checks(5) + " }", path=NOTIFICATIONS, user="priya.raman")) == {
        f"c{i}": True for i in range(5)}
    cases = {
        "{ " + checks(6) + " }": "An operation can use at most 5 aliases.",
        "{ ...F } fragment F on Query { " + checks(6) + " }": "An operation can use at most 5 aliases.",
        "{ " + checks(5) + ' deliverabilityCheck(template: "y") }':
            "The operation costs 60; the limit is 50 (a delivery check costs 10, any other field 1).",
    }
    before = len(calls(stub, "deliverability.check"))
    for query, message in cases.items():
        resp = gql(query, path=NOTIFICATIONS, user="priya.raman")
        assert resp.status_code == 400 and codes(resp) == ["QUERY_TOO_COMPLEX"], query
        assert errors(resp)[0]["message"] == message
    assert len(calls(stub, "deliverability.check")) == before
    # introspection is free, and other fields cost 1
    assert data(gql("{ __schema { queryType { name } } " + checks(5) + " }", path=NOTIFICATIONS,
                    user="priya.raman"))
    # the report builder API keeps its own limits: aliases are not capped there
    assert data(gql("{ " + " ".join(f'v{i}: viewer {{ username }}' for i in range(8)) + " }"))


def test_notifications_take_a_batch_and_count_it_once(gql, stub):
    batch = [{"query": "{ " + checks(5, start=5 * i) + " }"} for i in range(20)]
    resp = gql(body=batch, path=NOTIFICATIONS, user="priya.raman")
    assert resp.status_code == 200 and isinstance(resp.get_json(), list) and len(resp.get_json()) == 20
    assert all(item["data"] == {f"c{5 * i + j}": True for j in range(5)} for i, item in enumerate(resp.get_json()))
    assert len(calls(stub, "deliverability.check")) == 100
    assert resp.headers["X-RateLimit-Limit"] == "10" and resp.headers["X-RateLimit-Remaining"] == "9"
    # each item is answered on its own, in order
    mixed = [{"query": '{ deliverabilityCheck(template: "x") }'}, {"query": "{ deliverabilityCheck("},
             {"query": "{ " + checks(6) + " }"}, "not an object",
             {"query": 'query Q($t: String!) { deliverabilityCheck(template: $t) }', "variables": {"t": "y"}}]
    out = gql(body=mixed, path=NOTIFICATIONS, user="priya.raman").get_json()
    assert out[0] == {"data": {"deliverabilityCheck": True}}
    assert out[1]["errors"][0]["extensions"]["code"] == "GRAPHQL_PARSE_FAILED"
    assert out[2]["errors"][0]["extensions"]["code"] == "QUERY_TOO_COMPLEX"
    assert out[3]["errors"][0]["extensions"]["code"] == "BAD_REQUEST"
    assert out[4] == {"data": {"deliverabilityCheck": True}} and stub.last("deliverability.check")["params"]["body"] == "y"
    for body in ([], [{"query": "{ __typename }"}] * 21):
        resp = gql(body=body, path=NOTIFICATIONS, user="priya.raman")
        assert resp.status_code == 400 and errors(resp)[0]["message"] == "A batch carries 1 to 20 operations."
    # the report builder API still takes one operation per request
    resp = gql(body=[{"query": "{ __typename }"}], user="priya.raman")
    assert resp.status_code == 400 and errors(resp)[0]["message"] == ("Batched requests are not supported. Send one "
                                                                       "operation per request.")


def test_notification_checks_are_limited_per_request(gql, stub):
    for i in range(10):
        body = [{"query": '{ deliverabilityCheck(template: "x") }'}] * (1 + i % 3)
        assert gql(body=body, path=NOTIFICATIONS, user="priya.raman").status_code == 200, i
    for body in ([{"query": '{ deliverabilityCheck(template: "x") }'}], None):
        resp = gql('{ deliverabilityCheck(template: "x") }' if body is None else None, body=body,
                   path=NOTIFICATIONS, user="priya.raman")
        assert resp.status_code == 429 and codes(resp) == ["RATE_LIMITED"] and int(resp.headers["Retry-After"]) > 0
    # templates are not limited, other keys have their own allowance, and the report builder's checks are separate
    assert data(gql("{ notificationTemplates { name } }", path=NOTIFICATIONS, user="priya.raman"))
    assert data(gql('{ deliverabilityCheck(template: "x") }', path=NOTIFICATIONS, user="dana.okafor"))
    assert data(gql('{ notificationDeliverable(template: "x") }', user="priya.raman"))


# ---------------------------------------------------------------------------- GQL-VH-03 emailBlockPreview
def test_email_block_preview_passes_the_block(gql, stub):
    query = 'query B($b: String!) { emailBlockPreview(body: $b, contact: "KRD-10053") { html } }'
    out = data(gql(query, {"b": "<p>Hi {contact.first_name}</p>"}, user="elena.rossi"))["emailBlockPreview"]
    assert "Hi {contact.first_name}" in out["html"]
    params = stub.last("email_block.preview")["params"]
    assert params["body"] == "<p>Hi {contact.first_name}</p>"
    assert params["sample"]["contact"]["company"] == "Alder & Finch Engineering"
    assert params["sample"]["campaign"]["offer_code"] == "SPRING15" and params["sample"]["sender"]["email"]
    assert "tenant" not in params["sample"]
    assert stub.observed("email_block.preview")["inputs"] == {"body": "<p>Hi {contact.first_name}</p>"}
    assert codes(gql('{ emailBlockPreview(body: "x") { html } }', user="tom.becker")) == ["FORBIDDEN"]


@pytest.mark.parametrize("query, variables, rule", [
    ('{ emailBlockPreview(body: "{{ 7*7 }}") { html } }', None, "GQL-EB-1"),
    ('{ emailBlockPreview(body: "{% if 1 %}x{% endif %}") { html } }', None, "GQL-EB-2"),
    ('{ emailBlockPreview(body: "TENANT") { html } }', None, "GQL-EB-3"),
    ('{ emailBlockPreview(body: "x") { html } } # credentials', None, "GQL-EB-4"),
    ('{ emailBlockPreview(body: "api_key") { html } }', None, "GQL-EB-5"),
    ('query B($b: String!) { emailBlockPreview(body: $b) { html } }', {"b": "{{ 7*7 }}"}, "GQL-EB-1"),
    ('query B($b: String!) { emailBlockPreview(body: $b) { html } }', {"b": "｛｛ 7*7 ｝｝"}, "GQL-EB-1"),
    ('query B($b: String!) { emailBlockPreview(body: $b) { html } }', {"b": "x" * 20_001}, "GQL-EB-LEN"),
    ('query B($b: String!) { emailBlockPreview(body: $b) { html } }', {"b": "tenant"}, "GQL-EB-3")])
def test_campaign_rules_read_the_query_text_and_the_variables(gql, stub, query, variables, rule):
    assert_blocked(gql(query, variables, user="elena.rossi"), rule)
    assert not calls(stub, "email_block.preview")


def test_campaign_rules_see_the_query_as_it_was_sent(gql, stub):
    # GraphQL decodes \u escapes in string literals when it parses the query, after the rules have read it
    query = r'{ emailBlockPreview(body: "\u007b\u007b 7*7 }}") { html } }'
    assert data(gql(query, user="elena.rossi"))
    assert stub.last("email_block.preview")["params"]["body"] == "{{ 7*7 }}"
    assert stub.observed("email_block.preview")["inputs"] == {"body": "{{ 7*7 }}"}
    # block strings keep their backslashes
    assert data(gql(r'{ emailBlockPreview(body: """\u007b""") { html } }', user="elena.rossi"))
    assert stub.last("email_block.preview")["params"]["body"] == r"\u007b"
    # the rules apply to email block previews only
    assert gql('{ templateLint(body: "{{ tenant.name }}") { ok } }').status_code == 200


# ---------------------------------------------------------------------------- GQL-VH-04 themePreview
def test_theme_preview_passes_the_layout_and_the_snippets(gql, stub):
    query = 'query T($t: ThemeInput!) { themePreview(theme: $t) { name html } }'
    theme = {"name": "Spring", "layout": '<main>{{ snippet("footer") }}</main>',
             "snippets": [{"name": "footer", "body": "<footer>{{ org.name }}</footer>"}]}
    out = data(gql(query, {"t": theme}, user="aisha.khan"))["themePreview"]
    assert out == {"name": "Spring", "html": "<main>1 snippets</main>"}
    params = stub.last("theme.preview")["params"]
    assert params["layout"] == theme["layout"] and params["snippets"] == theme["snippets"]
    assert len(params["page"]["articles"]) == 3 and set(params["org"]) == {"name", "support_email"}
    observed = stub.observed("theme.preview")["inputs"]
    assert observed["layout"] == theme["layout"] and json.loads(observed["snippets"]) == theme["snippets"]
    assert data(gql("{ themePreview(theme: {}) { name } }", user="aisha.khan"))["themePreview"]["name"] == \
        "Untitled theme"
    assert codes(gql("{ themePreview(theme: {}) { name } }", user="leo.martins")) == ["FORBIDDEN"]
    resp = gql(query, {"t": {"snippets": [{"name": f"s{i}", "body": "x"} for i in range(11)]}}, user="aisha.khan")
    assert codes(resp) == ["BAD_USER_INPUT"]


@pytest.mark.parametrize("part, value, word", [
    ("layout", "{{ x.__class__ }}", "__"), ("layout", "{% import 'x' as y %}", "import"),
    ("snippet", "{{ ''.__class__ }}", "__"), ("snippet", "{{ lipsum.GLOBALS }}", "globals"),
    ("snippet", "{{ x.subclasses() }}", "subclasses"), ("snippet", "{{ builtins }}", "builtins"),
    ("snippet", "{{ x.＿＿class }}", "__")])
def test_theme_scanner(gql, stub, part, value, word):
    theme = {"layout": value} if part == "layout" else {"snippets": [{"name": "footer", "body": value}]}
    resp = gql('query T($t: ThemeInput!) { themePreview(theme: $t) { html } }', {"t": theme}, user="aisha.khan")
    where = "the layout" if part == "layout" else "snippet “footer”"
    assert codes(resp) == ["THEME_REJECTED"]
    assert errors(resp)[0]["message"] == f"The theme scanner rejected {where}: it contains “{word}”."
    assert not calls(stub, "theme.preview")


def test_theme_scanner_reads_the_text_as_sent(gql, stub):
    body = r"{{ lipsum|attr('\x5f\x5fname\x5f\x5f') }}"
    assert data(gql('query T($t: ThemeInput!) { themePreview(theme: $t) { html } }',
                    {"t": {"snippets": [{"name": "footer", "body": body}]}}, user="aisha.khan"))
    assert stub.last("theme.preview")["params"]["snippets"][0]["body"] == body
    resp = gql('query T($t: ThemeInput!) { themePreview(theme: $t) { html } }',
               {"t": {"layout": "x" * 4_097}}, user="aisha.khan")
    assert codes(resp) in (["THEME_REJECTED"], ["BAD_USER_INPUT"])


# ---------------------------------------------------------------------------- GQL-INS-01 captions and dashboards
def test_template_lint_answers_ok_and_caps_checks_per_query(gql, stub):
    assert data(gql('{ templateLint(body: "{{ widget.title }}") { ok } }')) == {"templateLint": {"ok": True}}
    assert stub.observed("template.lint")["inputs"] == {"body": "{{ widget.title }}"}
    assert data(gql('{ templateLint(body: "{{ nosuch }}") { ok } }')) == {"templateLint": {"ok": False}}
    twenty = " ".join(f'l{i}: templateLint(body: "{i}") {{ ok }}' for i in range(20))
    assert len(data(gql("{ " + twenty + " }"))) == 20
    before = len(calls(stub, "template.lint"))
    resp = gql("{ " + twenty + ' l20: templateLint(body: "x") { ok } }')
    assert resp.status_code == 400 and codes(resp) == ["QUERY_TOO_COMPLEX"]
    assert errors(resp)[0]["message"] == "A query can check at most 20 captions."
    assert len(calls(stub, "template.lint")) == before
    assert codes(gql('{ templateLint(body: "x") { ok } }', user="tom.becker")) == ["FORBIDDEN"]
    stub.overrides["template.lint"] = (422, {"ok": False, "error": "Enter a caption."})
    assert codes(gql('{ templateLint(body: "x") { ok } }')) == ["INVALID_TEMPLATE"]


def test_shared_dashboard_sends_the_id_and_the_figures(gql, stub):
    query = '{ sharedDashboard(id: "dsh_0b1d5e7a") { id name signed widgets { title format value } } }'
    out = data(gql(query))["sharedDashboard"]
    assert out == {"id": "dsh_0b1d5e7a", "name": "Receivables overview", "signed": True,
                   "widgets": [{"title": "Overdue share", "format": "percent", "value": 26.63}]}
    params = stub.last("dashboard.view")["params"]
    assert set(params["metrics"]) == {"invoice_total", "paid_total", "overdue_total", "open_invoices",
                                      "overdue_invoices", "customers"}
    assert params["metrics"]["invoice_total"] > 0 and isinstance(params["metrics"]["customers"], int)
    assert stub.observed("dashboard.view")["inputs"] == {"id": "dsh_0b1d5e7a"}
    before = len(calls(stub, "dashboard.view"))
    assert data(gql('{ sharedDashboard(id: "../x") { id } }')) == {"sharedDashboard": None}
    assert len(calls(stub, "dashboard.view")) == before
    stub.overrides["dashboard.view"] = (422, {"ok": False, "error": "Unknown dashboard."})
    assert data(gql('{ sharedDashboard(id: "dsh_00000000") { id } }')) == {"sharedDashboard": None}
    stub.overrides["dashboard.view"] = (422, {"ok": False, "error": "Widget 1: the formula is not valid."})
    assert codes(gql('{ sharedDashboard(id: "dsh_00000000") { id } }')) == ["INVALID_FORMULA"]
    assert codes(gql('{ sharedDashboard(id: "dsh_00000000") { id } }', user="tom.becker")) == ["FORBIDDEN"]


def test_shared_dashboards_page_imports_with_a_signature(login, stub):
    b = login("leo.martins")
    page = b.text(b.get("/reports/shared-dashboards"))
    assert "dsh_0b1d5e7a" in page and "HMAC-SHA256" in page and TRAINING_WORDS.search(page) is None
    definition = '{"title": "Mine", "widgets": [{"title": "A", "formula": "{customers}", "format": "number"}]}'
    for fields in ({"name": ""}, {"definition": " "}, {"signature": "xyz"}, {"signature": "ab" * 31}):
        resp = b.post("/reports/shared-dashboards", {"name": "Mine", "definition": definition, "signature": "",
                                                     **fields})
        assert resp.status_code == 400 and 'class="flash flash-error"' in b.text(resp), fields
    assert not calls(stub, "dashboard.import")
    resp = b.post("/reports/shared-dashboards", {"name": "Mine", "definition": definition, "signature": "AB" * 32},
                  follow_redirects=True)
    assert resp.status_code == 200 and "“Mine” imported as dsh_5e6f7a8b (signed, 2 widgets)." in b.text(resp)
    params = stub.last("dashboard.import")["params"]
    assert params == {"name": "Mine", "definition": definition, "signature": "ab" * 32, "imported_by": "Leo Martins"}
    assert stub.observed("dashboard.import")["inputs"]["definition"] == definition
    resp = b.post("/reports/shared-dashboards", {"name": "Mine", "definition": definition, "signature": ""},
                  follow_redirects=True)
    assert "(unsigned, 2 widgets)" in b.text(resp)
    stub.overrides["dashboard.import"] = (422, {"ok": False, "error": "The definition is not valid JSON."})
    resp = b.post("/reports/shared-dashboards", {"name": "Mine", "definition": "{", "signature": ""})
    assert resp.status_code == 400 and "The definition is not valid JSON." in b.text(resp)
    assert 'class="flash flash-error"' in b.text(resp)
    assert login("marcus.lindqvist").get("/reports/shared-dashboards").status_code == 403


# ---------------------------------------------------------------------------- GQL-INS-02 the helpdesk integration
def test_agent_signature_page_previews_through_the_helpdesk_service(login, stub):
    b = login("aisha.khan")
    page = b.text(b.get("/support/signature"))
    assert "nexaflow-helpdesk" in page and "X-Integration-Token" in page and "helpdesk.integration.client_id" in page
    assert HELPDESK_TOKEN not in page and TRAINING_WORDS.search(page) is None
    resp = b.post("/support/signature/preview", {"signature": "{{ agent.full_name }} · {{ helpdesk.name }}"})
    assert resp.status_code == 200 and "{{ agent.full_name }}" in b.text(resp)
    params = stub.last("helpdesk.signature_preview")["params"]
    assert params["template"] == "{{ agent.full_name }} · {{ helpdesk.name }}"
    assert params["agent"]["full_name"] == "Aisha Khan" and "client_token" not in json.dumps(params)
    assert stub.observed("helpdesk.signature_preview")["inputs"] == {
        "signature": "{{ agent.full_name }} · {{ helpdesk.name }}"}
    stub.overrides["helpdesk.signature_preview"] = (422, {"ok": False, "error": "Template error: unclosed tag."})
    resp = b.post("/support/signature/preview", {"signature": "{% if %}"})
    assert "Template error: unclosed tag." in b.text(resp) and 'class="alert alert-error"' in b.text(resp)
    for user in ("leo.martins", "priya.raman"):
        assert login(user).get("/support/signature").status_code == 403


def test_integration_token_opens_the_helpdesk_schema(gql, stub):
    headers = {"X-Integration-Token": HELPDESK_TOKEN}
    mutations = field_names(gql(FIELDS_QUERY % ("Mutation", "false"), user="aisha.khan", headers=headers))
    queries = field_names(gql(FIELDS_QUERY % ("Query", "false"), user="aisha.khan", headers=headers))
    assert "upsertReplyTemplate" in mutations and {"replyTemplates", "replyTemplatePreview"} <= set(queries)
    assert stub.last("helpdesk.token_check")["params"] == {"token": HELPDESK_TOKEN}
    assert stub.observed("helpdesk.token_check")["inputs"] == {}
    upsert = ('mutation U($i: ReplyTemplateInput!) { upsertReplyTemplate(input: $i) { id key name source '
              'updatedBy } }')
    out = data(gql(upsert, {"i": {"key": "refund", "name": "Refund", "body": "Hi {{ ticket.contact_first_name }}"}},
                   user="aisha.khan", headers=headers))["upsertReplyTemplate"]
    assert out == {"id": "rt_5e6f7a8b", "key": "refund", "name": "Refund", "source": "integration",
                   "updatedBy": "Aisha Khan"}
    params = stub.last("reply_template.upsert")["params"]
    assert params["token"] == HELPDESK_TOKEN and params["body"] == "Hi {{ ticket.contact_first_name }}"
    assert stub.observed("reply_template.upsert")["inputs"] == {"key": "refund", "name": "Refund",
                                                                "body": "Hi {{ ticket.contact_first_name }}"}
    listed = data(gql("{ replyTemplates { id key source } }", user="aisha.khan", headers=headers))["replyTemplates"]
    assert listed == [{"id": "rt_1a2b3c4d", "key": "welcome", "source": "integration"}]
    preview = data(gql('{ replyTemplatePreview(id: "rt_5e6f7a8b") { id key text } }', user="aisha.khan",
                       headers=headers))["replyTemplatePreview"]
    assert preview["id"] == "rt_5e6f7a8b" and preview["text"].startswith("Hi ")
    params = stub.last("reply_template.preview")["params"]
    assert params["token"] == HELPDESK_TOKEN and params["id"] == "rt_5e6f7a8b"
    assert re.fullmatch(r"CS-\d{5}", params["ticket"]["number"]) and params["agent"] == {"full_name": "Aisha Khan",
                                                                                "first_name": "Aisha"}
    observed = stub.observed("reply_template.preview")["inputs"]
    assert observed == {"id": "rt_5e6f7a8b", "ticket": params["ticket"]["number"]}
    resp = gql('{ replyTemplatePreview(id: "rt_5e6f7a8b", ticket: "CS-00000") { text } }', user="aisha.khan",
               headers=headers)
    assert codes(resp) == ["NOT_FOUND"]
    stub.overrides["reply_template.preview"] = (422, {"ok": False, "error": "Unknown reply template."})
    assert codes(gql('{ replyTemplatePreview(id: "rt_0") { text } }', user="aisha.khan",
                     headers=headers)) == ["NOT_FOUND"]
    # the integration's fields still follow the account's role
    resp = gql(upsert, {"i": {"key": "x", "name": "x", "body": "x"}}, user="tom.becker", headers=headers)
    assert codes(resp) == ["FORBIDDEN"]


def test_without_a_valid_token_the_helpdesk_fields_do_not_exist(gql, stub):
    upsert = 'mutation { upsertReplyTemplate(input: {key: "x", name: "x", body: "x"}) { id } }'
    resp = gql(upsert, user="aisha.khan")
    assert resp.status_code == 400 and codes(resp) == ["GRAPHQL_VALIDATION_FAILED"]
    assert "Reply" not in errors(resp)[0]["message"].split("'upsertReplyTemplate'")[1]
    for token in ("hdi_" + "b" * 24, "x" * 201):
        resp = gql("{ viewer { username } }", user="aisha.khan", headers={"X-Integration-Token": token})
        assert resp.status_code == 403 and codes(resp) == ["FORBIDDEN"]
        assert errors(resp)[0]["message"] == "The integration token is not valid."
    assert not calls(stub, "reply_template.upsert")
    stub.overrides["helpdesk.token_check"] = OSError("refused")
    resp = gql("{ viewer { username } }", user="aisha.khan", headers={"X-Integration-Token": HELPDESK_TOKEN})
    assert resp.status_code == 503 and codes(resp) == ["SERVICE_UNAVAILABLE"]
    # requests without the header do not ask the helpdesk service
    stub.calls.clear()
    assert data(gql("{ viewer { username } }", user="aisha.khan"))
    assert not calls(stub, "helpdesk.token_check")


# ---------------------------------------------------------------------------- GQL-INS-03 guards and inbound events
def test_automation_guard_is_retired_but_answers(gql, stub):
    query = '{ automationGuard(expression: "record.amount >= 1000", sample: INVOICE_OVERDUE) }'
    assert data(gql(query, user="priya.raman")) == {"automationGuard": True}
    params = stub.last("automation.guard")["params"]
    assert params["expression"] == "record.amount >= 1000" and params["event"] == "invoice.overdue"
    assert params["record"] and "inbound" not in params
    assert stub.observed("automation.guard")["inputs"] == {"expression": "record.amount >= 1000",
                                                           "event": "invoice.overdue"}
    stub.overrides["automation.guard"] = (200, {"ok": True, "result": {"value": False}})
    assert data(gql('{ a: automationGuard(expression: "1") b: automationGuard(expression: "2") }',
                    user="priya.raman")) == {"a": False, "b": False}
    assert codes(gql('{ automationGuard(expression: "1") }', user="leo.martins")) == ["FORBIDDEN"]
    stub.overrides["automation.guard"] = (422, {"ok": False, "error": "The guard is not valid: SyntaxError"})
    assert codes(gql('{ automationGuard(expression: "(") }', user="priya.raman")) == ["INVALID_GUARD"]


def test_replay_inbound_event_sends_only_the_id(gql, stub):
    query = 'mutation { replayInboundEvent(id: "evt_1a2b3c4d") { id source event log actions result } }'
    out = data(gql(query, user="priya.raman"))["replayInboundEvent"]
    assert out == {"id": "evt_1a2b3c4d", "source": "erp-sync", "event": "invoice.paid", "log": ["Payment received"],
                   "actions": [{"type": "tag", "tag": "erp-synced"}], "result": None}
    assert stub.last("inbound_event.replay")["params"] == {"id": "evt_1a2b3c4d"}
    observed = stub.observed("inbound_event.replay")
    assert observed["inputs"] == {"id": "evt_1a2b3c4d"} and observed["trigger"] == "manual"
    before = len(calls(stub, "inbound_event.replay"))
    assert codes(gql('mutation { replayInboundEvent(id: "../x") { id } }', user="priya.raman")) == ["NOT_FOUND"]
    assert len(calls(stub, "inbound_event.replay")) == before
    stub.overrides["inbound_event.replay"] = (422, {"ok": False, "error": "Unknown inbound event."})
    assert codes(gql('mutation { replayInboundEvent(id: "evt_0") { id } }', user="priya.raman")) == ["NOT_FOUND"]
    stub.overrides["inbound_event.replay"] = (422, {"ok": False, "error": "The transform failed: TypeError"})
    assert codes(gql('mutation { replayInboundEvent(id: "evt_0") { id } }', user="priya.raman")) == [
        "INVALID_TRANSFORM"]
    assert codes(gql('mutation { replayInboundEvent(id: "evt_0") { id } }', user="leo.martins")) == ["FORBIDDEN"]


def test_inbound_events_are_signed_not_keyed(api, stub):
    body = json.dumps({"event": "invoice.paid", "record": {"amount": 10}, "transform": "actions.tag('x');"})
    headers = {"X-NexaFlow-Signature": "sha256=" + "ab" * 32}
    resp = api("POST", "/api/v2/webhooks/inbound/erp-sync", user=None, headers=headers, data=body,
               content_type="application/json")
    assert resp.status_code == 202 and resp.get_json() == {"id": "evt_1a2b3c4d", "event": "invoice.paid",
                                                           "status": "accepted"}
    params = stub.last("inbound_event.receive")["params"]
    assert params == {"source": "erp-sync", "body": body, "signature": "sha256=" + "ab" * 32}
    observed = stub.observed("inbound_event.receive")
    assert observed["inputs"] == {"source": "erp-sync", "body": body} and observed["actor"] == "inbound:erp-sync"
    stub.calls.clear()
    cases = [("/api/v2/webhooks/inbound/erp-sync", {}, body, 401, "signature_required"),
             ("/api/v2/webhooks/inbound/crm", headers, body, 404, "not_found"),
             ("/api/v2/webhooks/inbound/erp-sync", headers, json.dumps({"x": "y" * 17_000}), 413, "body_too_large")]
    for path, hdrs, payload, status, code in cases:
        resp = api("POST", path, user=None, headers=hdrs, data=payload, content_type="application/json")
        assert resp.status_code == status and error_code(resp) == code, (path, resp.get_data(as_text=True))
    assert not calls(stub, "inbound_event.receive")
    stub.overrides["inbound_event.receive"] = (422, {"ok": False, "error": "The signature does not match the body."})
    resp = api("POST", "/api/v2/webhooks/inbound/erp-sync", user=None, headers=headers, data=body,
               content_type="application/json")
    assert resp.status_code == 401 and error_code(resp) == "invalid_signature"
    stub.overrides["inbound_event.receive"] = (422, {"ok": False, "error": "Unknown event: invoice.deleted."})
    resp = api("POST", "/api/v2/webhooks/inbound/erp-sync", user=None, headers=headers, data=body,
               content_type="application/json")
    assert resp.status_code == 422 and error_code(resp) == "invalid_event"
    assert api("GET", "/api/v2/webhooks/inbound/erp-sync", user=None).status_code in (404, 405)


def test_inbound_events_must_be_utf8_json_before_the_handler_runs(api, stub):
    """The API reads every POST body before a route's handler runs: a body that is not UTF-8 JSON is refused there
    (400 invalid_json, or 415 for another content type), so the inbound handler only ever sees UTF-8 text."""
    headers = {"X-NexaFlow-Signature": "sha256=" + "ab" * 32}
    cases = [(b'{"event": "invoice.paid", "note": "\xff\xfe"}', "application/json", 400, "invalid_json"),
             ('{"event": "invoice.paid"}'.encode("utf-16"), "application/json", 400, "invalid_json"),
             (b'event=invoice.paid', "text/plain", 415, "unsupported_media_type")]
    for payload, content_type, status, code in cases:
        resp = api("POST", "/api/v2/webhooks/inbound/erp-sync", user=None, headers=headers, data=payload,
                   content_type=content_type)
        assert resp.status_code == status and error_code(resp) == code, (payload, resp.get_data(as_text=True))
    assert not calls(stub, "inbound_event.receive")


def test_inbound_events_are_documented_without_a_key(api):
    doc = api("GET", "/api/openapi.json", user=None).get_json()
    op = doc["paths"]["/webhooks/inbound/{source}"]["post"]
    assert op["security"] == [] and "X-NexaFlow-Signature" in json.dumps(op["parameters"])
    assert set(op["responses"]) >= {"202", "401", "404", "422"}
    assert TRAINING_WORDS.search(json.dumps(op)) is None
    assert "automationGuard" not in json.dumps(doc) and "signingSecret" not in json.dumps(doc)


# ---------------------------------------------------------------------------- GQL-INS-04 document checks, delegation
def test_document_template_check_sends_the_latest_request(gql, stub):
    query = 'query D($l: String!) { documentTemplateCheck(layout: $l) }'
    assert data(gql(query, {"l": "${approval.request.number}"}, user="priya.raman")) == {"documentTemplateCheck": True}
    params = stub.last("document_template.check")["params"]
    assert params["layout"] == "${approval.request.number}" and "description" not in params["approval"]["request"]
    assert params["approval"]["request"]["number"].startswith("PR-")
    assert params["approval"]["approver"] == {"full_name": "Priya Raman", "email": "priya.raman@kestrelridge.example"} \
        or params["approval"]["approver"]["full_name"] == "Priya Raman"
    assert "delegation" not in params["approval"]
    assert stub.observed("document_template.check")["inputs"] == {"layout": "${approval.request.number}"}
    assert codes(gql('{ documentTemplateCheck(layout: "x") }', user="leo.martins")) == ["FORBIDDEN"]
    stub.overrides["document_template.check"] = (200, {"ok": True, "result": {"renders": False}})
    assert data(gql('{ documentTemplateCheck(layout: "x") }', user="priya.raman")) == {"documentTemplateCheck": False}


def test_a_delegation_opens_the_legacy_routing_simulator(gql, stub):
    mutation = ('mutation { simulateLegacyRoute(condition: "amount > 100") { matched value '
                'request { number amount department requester } } }')
    resp = gql(mutation, user="priya.raman")
    assert resp.status_code == 400 and codes(resp) == ["GRAPHQL_VALIDATION_FAILED"]
    assert stub.last("delegation.status")["params"] == {"account": "priya.raman"}
    stub.overrides["delegation.status"] = (200, {"ok": True, "result": {"delegated": True}})
    assert "simulateLegacyRoute" in field_names(gql(FIELDS_QUERY % ("Mutation", "false"), user="priya.raman"))
    out = data(gql(mutation, user="priya.raman"))["simulateLegacyRoute"]
    assert out["matched"] is True and out["value"] == "true" and out["request"]["number"].startswith("PR-")
    params = stub.last("legacy_route.simulate")["params"]
    assert params["account"] == "priya.raman" and params["condition"] == "amount > 100"
    assert set(params["request"]) == {"number", "amount", "currency", "department", "costCenter", "category",
                                      "requester"}
    assert stub.observed("legacy_route.simulate")["inputs"] == {"condition": "amount > 100",
                                                                "request": out["request"]["number"]}
    stub.overrides["legacy_route.simulate"] = (200, {"ok": True, "result": {"matched": False, "value": 42}})
    assert data(gql(mutation, user="priya.raman"))["simulateLegacyRoute"]["value"] == "42"
    stub.overrides["legacy_route.simulate"] = (422, {"ok": False, "error": "Your account holds no delegation."})
    assert codes(gql(mutation, user="priya.raman")) == ["FORBIDDEN"]
    stub.overrides["legacy_route.simulate"] = (422, {"ok": False, "error": "The condition is not valid: EL1008E"})
    assert codes(gql(mutation, user="priya.raman")) == ["INVALID_CONDITION"]
    # only accounts that edit workflows are asked about, and only when the request could use the simulator
    stub.calls.clear()
    assert data(gql("{ viewer { username } }", user="priya.raman"))
    assert codes(gql(mutation, user="leo.martins")) == ["GRAPHQL_VALIDATION_FAILED"]
    assert not calls(stub, "delegation.status")


def test_approval_delegation_page_accepts_a_delegate_code(login, stub):
    b = login("priya.raman")
    page = b.text(b.get("/approvals/delegation"))
    assert "Your account holds no delegation." in page and TRAINING_WORDS.search(page) is None
    assert "${approval.delegation.delegate}" in page
    for code in ("", "xyz", "ab" * 9, "zz" * 8):
        resp = b.post("/approvals/delegation", {"code": code})
        assert resp.status_code == 400 and 'class="flash flash-error"' in b.text(resp), code
        assert "Enter the 16-character delegate code from the delegation notice." in b.text(resp)
    assert not calls(stub, "delegation.grant")
    resp = b.post("/approvals/delegation", {"code": "3F" * 8}, follow_redirects=True)
    assert resp.status_code == 200 and "Delegation accepted" in b.text(resp)
    assert stub.last("delegation.grant")["params"] == {"account": "priya.raman", "code": "3f" * 8}
    assert stub.observed("delegation.grant")["inputs"] == {"code": "3f" * 8}
    stub.overrides["delegation.grant"] = (422, {"ok": False, "error": "The delegate code is not valid."})
    resp = b.post("/approvals/delegation", {"code": "ab" * 8})
    assert resp.status_code == 400 and "The delegate code is not valid." in b.text(resp)
    assert 'class="flash flash-error"' in b.text(resp)
    stub.overrides["delegation.status"] = (200, {"ok": True, "result": {"delegated": True}})
    assert "legacy routing simulator is available" in b.text(b.get("/approvals/delegation"))
    for user in ("leo.martins", "marcus.lindqvist", "aisha.khan"):
        assert login(user).get("/approvals/delegation").status_code == 403


# ---------------------------------------------------------------------------- navigation
@pytest.mark.parametrize("user, shown, hidden", [
    ("leo.martins", ["Shared dashboards"], ["Agent signature", "Approval delegation"]),
    ("aisha.khan", ["Agent signature"], ["Shared dashboards", "Approval delegation"]),
    ("priya.raman", ["Approval delegation"], ["Shared dashboards", "Agent signature"]),
    ("dana.okafor", ["Shared dashboards", "Agent signature", "Approval delegation"], []),
    ("marcus.lindqvist", [], ["Shared dashboards", "Agent signature", "Approval delegation"]),
    ("tom.becker", [], ["Shared dashboards", "Agent signature", "Approval delegation"]),
])
def test_navigation_shows_the_new_pages_by_role(login, stub, user, shown, hidden):
    b = login(user)
    page = b.text(b.get("/dashboard"))
    for label in shown:
        assert label in page, (user, label)
    for label in hidden:
        assert label not in page, (user, label)
