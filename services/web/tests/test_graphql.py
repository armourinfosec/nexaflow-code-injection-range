"""The GraphQL APIs (/graphql and /graphql/partner): key authentication, the request formats, errors with codes,
introspection and suggestions, the size limits, the rate limit on deliverability checks, and how each resolver
hands the values a client sent to the service that owns the feature."""
from __future__ import annotations

import base64
import json
import re

import pytest

from nexaflow.api import keys
from nexaflow.gql import MAX_DEPTH, MAX_FIELDS
from test_pages import TRAINING_WORDS

REPORT_1 = base64.b64encode(b"Report:1").decode()
TEMPLATE_1 = base64.b64encode(b"EmailTemplate:1").decode()


@pytest.fixture()
def gql(app, tmp_path):
    previous = app.config.get("API_RATE_FILE")
    app.config["API_RATE_FILE"] = str(tmp_path / "rate.json")
    client = app.test_client()

    def call(query=None, variables=None, *, user="leo.martins", path="/graphql", method="POST", key=None,
             headers=None, body=None, operation=None, **kw):
        hdrs = dict(headers or {})
        if user is not None:
            hdrs.setdefault("X-API-Key", key or keys.api_key(user, app.config["SECRET_KEY"]))
        if method in ("GET", "HEAD"):
            args = {"query": query}
            if variables is not None:
                args["variables"] = json.dumps(variables)
            if operation:
                args["operationName"] = operation
            return client.open(path, method=method, headers=hdrs, query_string=args, **kw)
        if body is None:
            body = {"query": query}
            if variables is not None:
                body["variables"] = variables
            if operation:
                body["operationName"] = operation
        if not isinstance(body, (str, bytes)):
            body = json.dumps(body)
        kw.setdefault("content_type", "application/json")
        return client.open(path, method=method, headers=hdrs, data=body, **kw)

    yield call
    app.config["API_RATE_FILE"] = previous


def errors(resp) -> list[dict]:
    return resp.get_json().get("errors") or []


def codes(resp) -> list[str]:
    return [e["extensions"]["code"] for e in errors(resp)]


def data(resp) -> dict:
    body = resp.get_json()
    assert resp.status_code == 200 and not body.get("errors"), resp.get_data(as_text=True)[:800]
    return body["data"]


# ---------------------------------------------------------------------------- keys and request formats
def test_requests_without_a_valid_key_get_401(gql):
    for path in ("/graphql", "/graphql/partner"):
        for kw in ({"user": None}, {"key": "nfk_" + "0" * 32}, {"key": "not-a-key"}):
            resp = gql("{ __typename }", path=path, **kw)
            assert resp.status_code == 401 and codes(resp) == ["UNAUTHENTICATED"], (path, kw)
            assert resp.headers["WWW-Authenticate"].startswith("Bearer") and resp.is_json


def test_key_in_header_or_bearer_identifies_the_account(app, gql):
    assert data(gql("{ viewer { username role } }", user="leo.martins"))["viewer"] == {
        "username": "leo.martins", "role": "analyst"}
    bearer = keys.api_key("priya.raman", app.config["SECRET_KEY"])
    resp = gql("{ viewer { username } }", user=None, headers={"Authorization": f"Bearer {bearer}"})
    assert data(resp)["viewer"]["username"] == "priya.raman"
    assert "Set-Cookie" not in resp.headers


def test_get_queries_and_post_only_mutations(gql, stub):
    resp = gql("query Me($n: Int) { viewer { username } invoices(first: $n) { number } }", {"n": 2}, method="GET")
    assert data(resp)["viewer"]["username"] == "leo.martins" and len(data(resp)["invoices"]) == 2
    mutation = 'mutation { simulateRoute(input: {condition: "true", amount: 1, department: "Finance"}) { matched } }'
    resp = gql(mutation, user="priya.raman", method="GET")
    assert resp.status_code == 405 and codes(resp) == ["METHOD_NOT_ALLOWED"] and resp.headers["Allow"] == "POST"
    assert not stub.calls
    for method in ("PUT", "PATCH", "DELETE"):
        resp = gql("{ __typename }", method=method)
        assert resp.status_code == 405 and codes(resp) == ["METHOD_NOT_ALLOWED"], method
    assert gql(method="OPTIONS", body="").status_code == 204


def test_malformed_requests_are_answered_with_codes(gql):
    cases = [
        ({"body": "{ viewer { username } }", "content_type": "text/plain"}, 415, "BAD_REQUEST"),
        ({"body": "{not json"}, 400, "BAD_REQUEST"),
        ({"body": [{"query": "{ __typename }"}, {"query": "{ __typename }"}]}, 400, "BAD_REQUEST"),
        ({"body": {"variables": {}}}, 400, "BAD_REQUEST"),
        ({"body": {"query": "{ __typename }", "variables": [1]}}, 400, "BAD_REQUEST"),
        ({"body": {"query": "{ __typename }", "operationName": 7}}, 400, "BAD_REQUEST"),
        ({"query": "{ viewer { username }"}, 400, "GRAPHQL_PARSE_FAILED"),
        ({"query": "{ viewer { password } }"}, 400, "GRAPHQL_VALIDATION_FAILED"),
        ({"query": "query A { __typename } query B { __typename }"}, 400, "OPERATION_RESOLUTION_FAILURE"),
        ({"query": "query A { __typename }", "operation": "B"}, 400, "OPERATION_RESOLUTION_FAILURE"),
    ]
    for kw, status, code in cases:
        resp = gql(**kw)
        assert resp.status_code == status and codes(resp) == [code], (kw, resp.get_data(as_text=True))
        assert errors(resp)[0]["message"]
    assert data(gql("query A { __typename } query B { viewer { username } }", operation="B"))["viewer"]
    resp = gql("query Q($id: ID!) { node(id: $id) { id } }", {"id": [1]})
    assert resp.status_code == 400 and codes(resp) == ["BAD_USER_INPUT"] and "$id" in errors(resp)[0]["message"]
    resp = gql("{ viewer { username } }", path="/graphql/elsewhere")
    assert resp.status_code == 404 and codes(resp) == ["NOT_FOUND"]


def test_responses_keep_the_order_of_the_selections(gql):
    raw = gql("{ viewer { username role } products { sku } }").get_data(as_text=True)
    assert raw.index('"viewer"') < raw.index('"products"') and raw.index('"username"') < raw.index('"role"')
    raw = gql("{ products { sku } viewer { role username } }").get_data(as_text=True)
    assert raw.index('"products"') < raw.index('"viewer"') and raw.index('"role"') < raw.index('"username"')


def test_size_depth_and_field_limits(gql):
    nested = "{ invoices(first: 1) { customer { invoices(first: 1) { customer { invoices(first: 1) { customer { " \
             "invoices(first: 1) { customer { id } } } } } } } } }"
    resp = gql(nested)
    assert resp.status_code == 400 and codes(resp) == ["QUERY_TOO_COMPLEX"]
    assert f"{MAX_DEPTH} levels" in errors(resp)[0]["message"]
    via_fragments = ("{ invoices(first: 1) { ...I } } fragment I on Invoice { customer { invoices(first: 1) { "
                     "customer { invoices(first: 1) { customer { invoices(first: 1) { customer { id } } } } } } } }")
    assert codes(gql(via_fragments)) == ["QUERY_TOO_COMPLEX"]
    assert data(gql("{ invoices(first: 1) { customer { invoices(first: 1) { customer { name } } } } }"))
    wide = "{ " + " ".join(f"p{i}: products {{ sku }}" for i in range(MAX_FIELDS // 2 + 1)) + " }"
    resp = gql(wide)
    assert resp.status_code == 400 and codes(resp) == ["QUERY_TOO_COMPLEX"] and "fields" in errors(resp)[0]["message"]
    resp = gql("{ viewer { username } }" + " " * 20_000)
    assert resp.status_code == 400 and codes(resp) == ["QUERY_TOO_COMPLEX"]
    resp = gql("{ " + "a " * 4_100 + "}")
    assert resp.status_code == 400 and codes(resp) == ["GRAPHQL_PARSE_FAILED"]
    deep_introspection = "{ __schema { types { fields { type { fields { type { fields { name } } } } } } } }"
    assert gql(deep_introspection).status_code == 400


# ---------------------------------------------------------------------------- introspection and suggestions
INTROSPECT_QUERY = """{ __type(name: "Query") { fields(includeDeprecated: true) { name args(includeDeprecated: %s) {
  name isDeprecated deprecationReason } } } }"""


def _args(resp, field: str) -> dict:
    fields = data(resp)["__type"]["fields"]
    return {a["name"]: a for a in next(f for f in fields if f["name"] == field)["args"]}


def test_public_schema_introspection_hides_the_deprecated_title_argument(gql):
    assert set(_args(gql(INTROSPECT_QUERY % "false"), "reportPreview")) == {"id", "period"}
    title = _args(gql(INTROSPECT_QUERY % "true"), "reportPreview")["titleTemplate"]
    assert title["isDeprecated"] is True and "4.0" in title["deprecationReason"]
    schema = data(gql("{ __schema { queryType { name } mutationType { name } types { name kind } } }"))["__schema"]
    kinds = {t["name"]: t["kind"] for t in schema["types"]}
    assert schema["mutationType"] == {"name": "Mutation"}
    assert kinds["Node"] == "INTERFACE" and kinds["Transform"] == "SCALAR" and kinds["ReportInput"] == "INPUT_OBJECT"


def test_schema_descriptions_read_like_a_product(gql):
    full = gql("""{ __schema { description types { name description fields(includeDeprecated: true) { name
      description args(includeDeprecated: true) { name description } } inputFields { name description } } } }""")
    text = json.dumps(data(full))
    hits = sorted({m.group(0).lower() for m in TRAINING_WORDS.finditer(text)})
    assert not hits, hits


def test_partner_endpoint_refuses_introspection_but_suggests_names(gql, stub):
    for query in ("{ __schema { queryType { name } } }", '{ __type(name: "Query") { name } }'):
        resp = gql(query, path="/graphql/partner")
        assert resp.status_code == 400 and set(codes(resp)) == {"GRAPHQL_VALIDATION_FAILED"}
        assert "introspection has been disabled" in errors(resp)[0]["message"]
    assert data(gql("{ __typename partner { account } }", path="/graphql/partner")) == {
        "__typename": "Query", "partner": {"account": "leo.martins"}}
    expected = {
        '{ reportPreview(id: "1") { html } }': "Cannot query field 'reportPreview' on type 'Query'. "
                                                "Did you mean 'reportHeader'?",
        "{ reportHeader { html } }": "Argument 'Query.reportHeader(reportId:)' of type 'ID!' is required, "
                                     "but it was not provided.",
        '{ reportHeader(reportId: "1", titleTemplate: "x") { html } }': "Unknown argument 'titleTemplate' on field "
                                                                       "'Query.reportHeader'. Did you mean "
                                                                       "'headerTemplate'?",
    }
    for query, message in expected.items():
        resp = gql(query, path="/graphql/partner")
        assert resp.status_code == 400 and [e["message"] for e in errors(resp)] == [message], query
    assert not stub.calls
    # the report builder schema is not served on the partner endpoint, and the other way round
    assert codes(gql("{ reportHeader(reportId: \"1\") { html } }")) == ["GRAPHQL_VALIDATION_FAILED"]


# ---------------------------------------------------------------------------- objects, global IDs and fragments
def test_global_ids_node_and_nodes(gql):
    reports = data(gql("{ reports { id name } }"))["reports"]
    assert reports[0] == {"id": REPORT_1, "name": "Aged receivables"}
    node = data(gql('query N($id: ID!) { node(id: $id) { __typename id ... on Report { name dataset } } }',
                    {"id": REPORT_1}))["node"]
    assert node == {"__typename": "Report", "id": REPORT_1, "name": "Aged receivables", "dataset": "invoices"}
    unknown = base64.b64encode(b"Report:9999").decode()
    out = data(gql("query N($ids: [ID!]!) { nodes(ids: $ids) { id } }", {"ids": [REPORT_1, unknown, "%%%"]}))
    assert out["nodes"] == [{"id": REPORT_1}, None, None]
    resp = gql('{ node(id: "%%%") { id } }')
    assert resp.status_code == 200 and codes(resp) == ["BAD_USER_INPUT"]


def test_fields_of_an_implementation_need_a_fragment(gql, stub):
    resp = gql('{ search(text: "invoice") { id preview { html } } }', user="tom.becker")
    assert resp.status_code == 400 and "inline fragment" in errors(resp)[0]["message"]
    found = data(gql('{ search(text: "invoice") { __typename id ... on EmailTemplate { key } } }',
                     user="tom.becker"))["search"]
    assert {"__typename": "EmailTemplate", "id": TEMPLATE_1, "key": "invoice-issued"} in found
    assert not stub.calls


def test_permissions_follow_the_role(gql, stub):
    resp = gql("{ reports { id } }", user="tom.becker")
    assert resp.status_code == 200 and codes(resp) == ["FORBIDDEN"] and resp.get_json()["data"] is None
    resp = gql('{ node(id: "%s") { ... on EmailTemplate { preview(body: "x") { html } } } }' % TEMPLATE_1)
    assert codes(resp) == ["FORBIDDEN"]
    assert not stub.calls


# ---------------------------------------------------------------------------- what each resolver sends
def test_report_preview_passes_the_title(gql, stub):
    out = data(gql('{ reportPreview(id: "%s") { report { name } period rowCount html } }' % REPORT_1))["reportPreview"]
    assert out["report"]["name"] == "Aged receivables" and out["html"] == "<h1>Aged receivables</h1>"
    params = stub.last("api.gql.title")["params"]
    assert params["title"] == "" and params["report"]["name"] == "Aged receivables" and params["columns"]
    query = 'query P($t: String) { reportPreview(id: "1", period: "Q4 2026", titleTemplate: $t) { period html } }'
    out = data(gql(query, {"t": "Revenue for {{ report.period }}"}))["reportPreview"]
    assert out["period"] == "Q4 2026"
    assert stub.last("api.gql.title")["params"]["title"] == "Revenue for {{ report.period }}"
    assert stub.observed("api.gql.title")["inputs"] == {"id": "1", "period": "Q4 2026",
                                                         "titleTemplate": "Revenue for {{ report.period }}"}
    resp = gql('{ reportPreview(id: "%s") { html } }' % base64.b64encode(b"Report:999").decode())
    assert codes(resp) == ["NOT_FOUND"]


def test_email_template_preview_passes_the_draft(gql, stub):
    query = ('query T($id: ID!, $body: String) { node(id: $id) { ... on EmailTemplate { key '
             'preview(body: $body, customer: "KRD-10053") { subject html } } } }')
    out = data(gql(query, {"id": TEMPLATE_1, "body": "Hello {customer.first_name}"}, user="tom.becker"))["node"]
    assert out["key"] == "invoice-issued" and out["preview"]["html"] == "<div>Hello {customer.first_name}</div>"
    call = stub.last("api.gql.snippet")["params"]
    assert call["body"] == "Hello {customer.first_name}" and call["subject"].startswith("Invoice {invoice.number}")
    assert call["sample"]["customer"]["company"] == "Alder & Finch Engineering"
    assert stub.observed("api.gql.snippet")["inputs"]["body"] == "Hello {customer.first_name}"
    stored = data(gql(query, {"id": TEMPLATE_1}, user="tom.becker"))["node"]["preview"]["html"]
    assert "{invoice.number}" in stored


def test_deliverability_checks_count_requests_not_aliases(gql, stub):
    stub.overrides["api.gql.deliverable"] = lambda p: (200, {"ok": True, "result": {"deliverable": "yes" in p["body"]}})
    aliases = " ".join(f'c{i}: notificationDeliverable(template: "{"yes" if i % 2 else "no"}")' for i in range(48))
    resp = gql("{ " + aliases + " }", user="priya.raman")
    out = data(resp)
    assert out == {f"c{i}": bool(i % 2) for i in range(48)} and list(out) == [f"c{i}" for i in range(48)]
    assert resp.headers["X-RateLimit-Limit"] == "10" and resp.headers["X-RateLimit-Remaining"] == "9"
    assert len([c for c in stub.calls if c[0] == "api.gql.deliverable"]) == 48
    assert stub.observed("api.gql.deliverable")["inputs"]["template"] in ("yes", "no")
    for i in range(9):
        assert gql('{ notificationDeliverable(template: "x") }', user="priya.raman").status_code == 200, i
    resp = gql('{ a: notificationDeliverable(template: "x") }', user="priya.raman")
    assert resp.status_code == 429 and codes(resp) == ["RATE_LIMITED"] and int(resp.headers["Retry-After"]) > 0
    assert errors(resp)[0]["extensions"]["retryAfter"] > 0
    resp = gql('{ ...F } fragment F on Query { notificationDeliverable(template: "x") }', user="priya.raman")
    assert resp.status_code == 429
    assert len([c for c in stub.calls if c[0] == "api.gql.deliverable"]) == 57
    # other fields are not limited, and other keys have their own allowance
    assert data(gql("{ viewer { username } automationEvents { key } }", user="priya.raman"))
    assert data(gql('{ notificationDeliverable(template: "x") }', user="dana.okafor"))
    resp = gql('{ notificationDeliverable(template: "{% if %}") }', user="dana.okafor")
    assert resp.status_code == 200


def test_deliverability_failures_and_permissions(gql, stub):
    stub.overrides["api.gql.deliverable"] = (422, {"ok": False, "error": "The template could not be rendered."})
    resp = gql('{ notificationDeliverable(template: "{% if %}") }', user="priya.raman")
    assert resp.status_code == 200 and codes(resp) == ["INVALID_TEMPLATE"] and resp.get_json()["data"] is None
    assert errors(resp)[0]["path"] == ["notificationDeliverable"]
    assert codes(gql('{ notificationDeliverable(template: "x") }', user="tom.becker")) == ["FORBIDDEN"]


def test_partner_report_header_passes_the_header(gql, stub):
    out = data(gql('{ reportHeader(reportId: "%s") { reportId title layout html } }' % REPORT_1,
                   path="/graphql/partner"))["reportHeader"]
    assert out == {"reportId": REPORT_1, "title": "Aged receivables", "layout": "Standard header",
                   "html": "<h1>Aged receivables</h1>"}
    saved = stub.last("api.gql.layout")["params"]["header"]
    assert "{{ report.title }}" in saved and stub.observed("api.gql.layout")["inputs"]["headerTemplate"] == ""
    out = data(gql('{ reportHeader(reportId: "1", headerTemplate: "<h2>{{ org.name }}</h2>") { layout } }',
                   path="/graphql/partner"))["reportHeader"]
    assert out["layout"] == "custom" and stub.last("api.gql.layout")["params"]["header"] == "<h2>{{ org.name }}</h2>"
    assert stub.observed("api.gql.layout")["inputs"]["headerTemplate"] == "<h2>{{ org.name }}</h2>"
    assert codes(gql('{ reportHeader(reportId: "1") { html } }', path="/graphql/partner", user="tom.becker")) == [
        "FORBIDDEN"]


def test_preview_report_takes_an_input_object_in_variables(gql, stub):
    query = "query P($input: ReportInput!) { previewReport(input: $input) { dataset columns rows { record values } } }"
    columns = [{"label": "VAT", "formula": "round({amount} * 0.2, 2)"}, {"label": "Flag", "formula": "{days_overdue} > 30"}]
    out = data(gql(query, {"input": {"dataset": "invoices", "limit": 3, "columns": columns}},
                   user="marcus.lindqvist"))["previewReport"]
    assert out["dataset"] == "invoices" and out["columns"] == ["VAT", "Flag"] and len(out["rows"]) == 3
    assert out["rows"][0]["values"] == [24, 19] and out["rows"][0]["record"]["invoice_number"].startswith("INV-")
    params = stub.last("api.gql.columns")["params"]
    assert params["columns"] == columns and len(params["rows"]) == 3
    assert json.loads(stub.observed("api.gql.columns")["inputs"]["columns"]) == columns
    bad = [({"dataset": "payroll", "columns": columns}, "dataset"), ({"dataset": "invoices", "columns": []}, "column"),
           ({"dataset": "invoices", "columns": columns * 6}, "10 columns"),
           ({"dataset": "invoices", "columns": columns, "limit": 26}, "limit")]
    for value, word in bad:
        resp = gql(query, {"input": value}, user="marcus.lindqvist")
        assert codes(resp) == ["BAD_USER_INPUT"] and word in errors(resp)[0]["message"], value
    resp = gql(query, {"input": {"dataset": "invoices", "columns": [{"label": "x"}]}}, user="marcus.lindqvist")
    assert resp.status_code == 400 and codes(resp) == ["BAD_USER_INPUT"] and "formula" in errors(resp)[0]["message"]


def test_document_preview_takes_a_layout_on_a_nested_field(gql, stub):
    query = ('query D($layout: String) { customer(account: "KRD-10053") { name documents { title '
             'preview(layout: $layout) { title html } } } }')
    out = data(gql(query, {"layout": "<h1>${document.title}</h1>"}, user="aisha.khan"))["customer"]
    assert out["name"] == "Alder & Finch Engineering" and out["documents"]
    assert out["documents"][0]["preview"]["html"] == f"<h1>{out['documents'][0]['title']}</h1>"
    params = stub.last("api.gql.document")["params"]
    assert params["layout"] == "<h1>${document.title}</h1>" and params["customer"]["account_number"] == "KRD-10053"
    assert params["document"]["body"] and params["org"]["name"]
    assert stub.observed("api.gql.document")["inputs"] == {"layout": "<h1>${document.title}</h1>"}
    assert codes(gql(query, {"layout": ""}, user="leo.martins")) == ["FORBIDDEN"]


def test_simulate_route_is_a_mutation_with_an_input_object(gql, stub):
    mutation = ("mutation S($input: RouteSimulationInput!) { simulateRoute(input: $input) { matched value "
                "request { amount department currency requester } } }")
    value = {"condition": "amount > 25000 and department == 'Finance'", "amount": 30000, "department": "Finance"}
    out = data(gql(mutation, {"input": value}, user="priya.raman"))["simulateRoute"]
    assert out == {"matched": True, "value": "true", "request": {"amount": 30000.0, "department": "Finance",
                                                                 "currency": "GBP", "requester": "Priya Raman"}}
    params = stub.last("api.gql.routing")["params"]
    assert params["condition"] == value["condition"] and params["request"]["amount"] == 30000
    assert stub.observed("api.gql.routing")["inputs"]["condition"] == value["condition"]
    stub.overrides["api.gql.routing"] = (200, {"ok": True, "result": {"value": "FINANCE", "matched": False}})
    assert data(gql(mutation, {"input": value}, user="priya.raman"))["simulateRoute"]["value"] == "FINANCE"
    assert codes(gql(mutation, {"input": {**value, "amount": -1}}, user="priya.raman")) == ["BAD_USER_INPUT"]
    assert codes(gql(mutation, {"input": value}, user="leo.martins")) == ["FORBIDDEN"]


def test_transform_scalar_takes_a_name_or_an_object(gql, stub):
    query = "query A($t: Transform) { automationPreview(event: INVOICE_PAID, transform: $t) { event transform body } }"
    out = data(gql(query, user="priya.raman"))["automationPreview"]
    assert out["event"] == "invoice.paid" and out["transform"] == "standard"
    assert stub.last("api.gql.transform")["params"]["transform"] == "standard"
    literal = '{ automationPreview(event: INVOICE_PAID, transform: {pick: ["invoice_number", "amount"]}) { transform } }'
    assert data(gql(literal, user="priya.raman"))["automationPreview"]["transform"] == "pick"
    assert stub.last("api.gql.transform")["params"]["transform"] == {"pick": ["invoice_number", "amount"]}
    script = {"script": "({ ...record, gross: record.amount * 1.2 })"}
    assert data(gql(query, {"t": script}, user="priya.raman"))["automationPreview"]["transform"] == "script"
    assert stub.last("api.gql.transform")["params"]["transform"] == script
    assert json.loads(stub.observed("api.gql.transform")["inputs"]["transform"]) == script
    calls = len(stub.calls)
    resp = gql("{ automationPreview(event: INVOICE_PAID, transform: [1]) { body } }", user="priya.raman")
    assert resp.status_code == 400 and codes(resp) == ["GRAPHQL_VALIDATION_FAILED"]
    assert "Transform" in errors(resp)[0]["message"] and errors(resp)[0]["locations"]
    resp = gql(query, {"t": 5}, user="priya.raman")
    assert resp.status_code == 400 and codes(resp) == ["BAD_USER_INPUT"] and "$t" in errors(resp)[0]["message"]
    assert len(stub.calls) == calls
    assert codes(gql(query, user="leo.martins")) == ["FORBIDDEN"]


@pytest.mark.parametrize("failure, code", [
    ((422, {"ok": False, "error": "Template error: unexpected '}'"}), "RENDER_FAILED"),
    ((504, {"ok": False, "timeout": True}), "TIMEOUT"),
    (OSError("Connection refused"), "SERVICE_UNAVAILABLE"),
])
def test_service_failures_are_errors_with_codes(gql, stub, failure, code):
    stub.overrides["api.gql.title"] = failure
    resp = gql('{ viewer { username } reportPreview(id: "1") { html } }')
    body = resp.get_json()
    assert resp.status_code == 200 and codes(resp) == [code] and errors(resp)[0]["path"] == ["reportPreview"]
    assert body["data"] is None
    if code == "RENDER_FAILED":
        assert errors(resp)[0]["message"] == "Template error: unexpected '}'"


# ---------------------------------------------------------------------------- the Developers page
def test_developers_page_documents_the_graphql_api(login):
    b = login("leo.martins")
    page = b.text(b.get("/developers"))
    section = page.split('id="graphql-api"', 1)[1].split("</section>", 1)[0]
    for documented in ("/graphql", "/graphql/partner", "X-API-Key", "introspection", "node(id:)", "extensions.code",
                       "RATE_LIMITED"):
        assert documented in section, documented
    for hidden in ("titleTemplate", "reportHeader", "headerTemplate", "reportPreview", "notificationDeliverable"):
        assert hidden not in page, hidden
    account = b.text(b.get("/account"))
    assert re.search(r"GraphQL API \(<code[^>]*>/graphql</code>\)", account)
