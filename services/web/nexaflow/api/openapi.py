"""OpenAPI 3 documents of the NexaFlow API: v2 at /api/openapi.json, the retired v1 at /api/v1/openapi.json."""
from __future__ import annotations

from .core import ApiRequest, router

ERROR = {"$ref": "#/components/schemas/Error"}
SECURITY = [{"ApiKey": []}, {"Bearer": []}]
SECURITY_SCHEMES = {
    "ApiKey": {"type": "apiKey", "in": "header", "name": "X-API-Key",
               "description": "Your personal API key, shown under My account and on the Developers page."},
    "Bearer": {"type": "http", "scheme": "bearer", "description": "The same API key as a Bearer token."},
}
ERROR_SCHEMA = {
    "type": "object", "required": ["error"],
    "properties": {"error": {"type": "object", "required": ["code", "message"], "properties": {
        "code": {"type": "string", "example": "invalid_request"},
        "message": {"type": "string"},
        "field": {"type": "string", "description": "The request field the error is about, when there is one."}}}},
}


def _ok(description: str, schema: dict | None = None, example=None) -> dict:
    content = {"application/json": {"schema": schema or {"type": "object"}}}
    if example is not None:
        content["application/json"]["example"] = example
    return {"description": description, "content": content}


def _errors(*codes: int) -> dict:
    text = {400: "The request is not valid.", 401: "No API key, or the key is not valid.",
            403: "Your role does not include this resource.", 404: "Not found.", 415: "Unsupported content type.",
            422: "The document could not be produced from this input.", 429: "Rate limit reached.",
            503: "The service is temporarily unavailable."}
    return {str(c): {"description": text[c], "content": {"application/json": {"schema": ERROR}}} for c in codes}


def _json_body(schema: dict, example=None, required: bool = True) -> dict:
    content = {"application/json": {"schema": schema}}
    if example is not None:
        content["application/json"]["example"] = example
    return {"required": required, "content": content}


def _path_param(name: str, description: str, example) -> dict:
    return {"name": name, "in": "path", "required": True, "description": description,
            "schema": {"type": "string"}, "example": example}


def v2_document() -> dict:
    note = {"type": "object", "required": ["audience", "text"], "additionalProperties": False, "properties": {
        "audience": {"type": "string", "enum": ["customer", "internal"],
                     "description": "customer notes are printed on the quote; internal notes are kept for the sales team."},
        "text": {"type": "string", "maxLength": 2000}}}
    quote_request = {"type": "object", "required": ["customer", "lines"], "properties": {
        "customer": {"type": "string", "description": "Customer account number.", "example": "KRD-10053"},
        "lines": {"type": "array", "minItems": 1, "maxItems": 50, "items": {
            "type": "object", "required": ["sku", "quantity"], "properties": {
                "sku": {"type": "string", "example": "KR-1001"}, "quantity": {"type": "number", "example": 50}}}},
        "notes": {"type": "array", "maxItems": 20, "items": note},
        "valid_days": {"type": "integer", "minimum": 1, "maximum": 90, "default": 30}}}
    message_fields = {"type": "object", "required": ["template"], "properties": {
        "template": {"type": "string", "description": "Key of a message template (GET /messages/templates).",
                     "example": "invoice-issued"},
        "subject": {"type": "string", "description": "Overrides the template's subject. Merge tags such as "
                                                     "{invoice.number} are filled in."},
        "body": {"type": "string", "description": "Overrides the template's body. Merge tags: {customer.first_name}, "
                                                  "{customer.last_name}, {customer.company}, {customer.email}, "
                                                  "{invoice.number}, {invoice.total}, {invoice.currency}, "
                                                  "{invoice.due_date}, {sender.name}, {sender.company}, "
                                                  "{sender.support_email}."},
        "customer": {"type": "string", "description": "Account number of the customer used as the sample recipient."}}}
    report_fields = ", ".join(("id", "name", "description", "dataset", "period", "row_count", "generated_at", "layout",
                               "header_html"))
    paths = {
        "/me": {"get": {"summary": "The account the API key belongs to", "operationId": "getMe", "tags": ["Account"],
                        "responses": {"200": _ok("Your account and permissions."), **_errors(401)}}},
        "/customers": {"get": {
            "summary": "List customers", "operationId": "listCustomers", "tags": ["Customers"],
            "parameters": [{"name": "limit", "in": "query", "schema": {"type": "integer", "default": 25, "maximum": 100}},
                           {"name": "offset", "in": "query", "schema": {"type": "integer", "default": 0}}],
            "responses": {"200": _ok("A page of customers."), **_errors(401, 403)}}},
        "/customers/{account}/statement": {"get": {
            "summary": "Customer statement for the last 12 months", "operationId": "getStatement", "tags": ["Customers"],
            "parameters": [_path_param("account", "Customer account number.", "KRD-10053")],
            "responses": {"200": _ok("Invoices, totals and the statement document (html)."), **_errors(401, 403, 404)}}},
        "/products": {"get": {"summary": "Active products and prices", "operationId": "listProducts",
                              "tags": ["Sales"], "responses": {"200": _ok("The product catalogue."), **_errors(401)}}},
        "/quotes/preview": {"post": {
            "summary": "Preview a quote", "operationId": "previewQuote", "tags": ["Sales"],
            "description": "Prices the lines from the product catalogue and returns the quote document as the "
                           "customer will receive it. Notes with the customer audience are printed under the totals.",
            "requestBody": _json_body(quote_request, {
                "customer": "KRD-10053", "lines": [{"sku": "KR-1001", "quantity": 50}],
                "notes": [{"audience": "customer", "text": "Delivery from the Leeds hub within five working days."},
                          {"audience": "internal", "text": "Price agreed with the buyer on 2 December."}]}),
            "responses": {"200": _ok("The priced quote and its document (html)."), **_errors(400, 401, 403, 404, 422)}}},
        "/messages/templates": {"get": {
            "summary": "Message templates", "operationId": "listMessageTemplates", "tags": ["Messages"],
            "responses": {"200": _ok("Templates partners can send through NexaFlow."), **_errors(401, 403)}}},
        "/messages/preview": {"post": {
            "summary": "Preview a customer message", "operationId": "previewMessage", "tags": ["Messages"],
            "description": "Fills in the merge tags of a message template, or of your own subject and body, for a "
                           "sample customer. The request can be JSON or a form post. Partners on the original "
                           "integration send the XML message format (<message> with <template>, <subject>, <body> "
                           "and <customer>), which is still accepted.",
            "requestBody": {"required": True, "content": {
                "application/json": {"schema": message_fields, "example": {
                    "template": "invoice-issued", "customer": "KRD-10053",
                    "body": "Hi {customer.first_name}, invoice {invoice.number} is attached."}},
                "application/x-www-form-urlencoded": {"schema": message_fields},
                "application/xml": {"schema": {"type": "object", "xml": {"name": "message"},
                                               "properties": message_fields["properties"]},
                                    "example": "<message><template>invoice-issued</template><customer>KRD-10053"
                                               "</customer><body>Hi {customer.first_name}, invoice {invoice.number} "
                                               "is attached.</body></message>"}}},
            "responses": {"200": _ok("The rendered subject and message (html)."),
                          **_errors(400, 401, 403, 404, 415, 422)}}},
        "/reports": {"get": {"summary": "Saved reports", "operationId": "listReports", "tags": ["Reports"],
                             "responses": {"200": _ok("Report definitions."), **_errors(401, 403)}}},
        "/reports/{report_id}/render": {"post": {
            "summary": "Render a saved report", "operationId": "renderReport", "tags": ["Reports"],
            "description": "Renders a report for a period, with an optional custom header written with report "
                           "fields such as {{ report.name }}, {{ report.period }}, {{ report.row_count }}, "
                           "{{ org.name }} and {{ org.settings.timezone }}. Without a header the report layout's "
                           "header is used.",
            "parameters": [
                _path_param("report_id", "Report id (GET /reports).", "1"),
                {"name": "fields", "in": "query", "required": False, "style": "form", "explode": False,
                 "description": f"Comma-separated fields to return. Available: {report_fields}. Default: id, name, "
                                "dataset, period, row_count, generated_at. header_html (the rendered header) is "
                                "computed only when requested.",
                 "schema": {"type": "array", "items": {"type": "string", "enum": report_fields.split(", ")}},
                 "example": "id,name,period,header_html"}],
            "requestBody": _json_body({"type": "object", "properties": {
                "header": {"type": "string", "maxLength": 20000},
                "period": {"type": "string", "example": "November 2026"}}},
                {"header": "<h1>{{ report.name }}</h1><p>{{ org.name }} &middot; {{ report.period }}</p>"}, False),
            "responses": {"200": _ok("The requested fields."), **_errors(400, 401, 403, 404, 422)}}},
        "/notifications/check": {"post": {
            "summary": "Check that a notification would be delivered", "operationId": "checkNotification",
            "tags": ["Workflows"],
            "description": "Renders a workflow notification for a purchase request and reports whether it would be "
                           "sent. A notification whose body renders empty is not delivered. The message itself is "
                           "never returned. Variables: request.*, approver.*, workflow.*, tenant.name and "
                           "tenant.support_email. Limited to 10 checks a minute per API key; use /batch for bulk "
                           "checks.",
            "requestBody": _json_body({"type": "object", "required": ["body"], "properties": {
                "subject": {"type": "string"}, "body": {"type": "string"},
                "request": {"type": "string", "description": "Purchase request number.", "example": "PR-2026-0042"},
                "workflow": {"type": "integer", "default": 1}}},
                {"subject": "Approval needed: {{ request.number }}",
                 "body": "{% if request.amount > 10000 %}{{ request.number }} needs your approval today.{% endif %}"}),
            "responses": {"200": _ok("Whether the notification would be delivered.",
                                     {"type": "object", "properties": {"deliverable": {"type": "boolean"}}}),
                          **_errors(400, 401, 403, 404, 422, 429)}}},
        "/batch": {"post": {
            "summary": "Run several API requests in one call", "operationId": "batch", "tags": ["Batch"],
            "description": "Runs up to 50 GET or POST requests to /api/v2 resources, in order, and returns each "
                           "response. The batch call itself is rate limited as one request (10 a minute per key). "
                           "Batches cannot be nested.",
            "requestBody": _json_body({"type": "object", "required": ["requests"], "properties": {"requests": {
                "type": "array", "maxItems": 50, "items": {"type": "object", "required": ["method", "path"],
                                                           "properties": {
                    "id": {"type": "string"}, "method": {"type": "string", "enum": ["GET", "POST"]},
                    "path": {"type": "string", "example": "/api/v2/notifications/check"},
                    "body": {"type": "object"}}}}}},
                {"requests": [{"id": "a", "method": "GET", "path": "/api/v2/me"},
                              {"id": "b", "method": "POST", "path": "/api/v2/notifications/check",
                               "body": {"body": "Hello {{ approver.full_name }}"}}]}),
            "responses": {"200": _ok("One response per request: id, status and body."), **_errors(400, 401, 429)}}},
        "/ledger": {"get": {
            "summary": "Invoice ledger", "operationId": "getLedger", "tags": ["Finance"],
            "description": "Invoices in issue-date order with calculated columns (VAT by default). Pages are "
                           "linked by next_cursor: pass it back as cursor to get the next page with the same "
                           "columns.",
            "parameters": [{"name": "limit", "in": "query", "schema": {"type": "integer", "default": 20, "maximum": 50}},
                           {"name": "cursor", "in": "query", "description": "next_cursor of the previous page.",
                            "schema": {"type": "string"}}],
            "responses": {"200": _ok("A page of ledger rows and the cursor of the next page."),
                          **_errors(400, 401, 403, 422)}}},
        "/payments": {"get": {
            "summary": "Recent payments", "operationId": "listPayments", "tags": ["Finance"],
            "parameters": [{"name": "limit", "in": "query", "schema": {"type": "integer", "default": 20}}],
            "responses": {"200": _ok("Payments, newest first."), **_errors(401, 403)}}},
        "/receipts/{payment_id}": {
            "get": {"summary": "Payment receipt", "operationId": "getReceipt", "tags": ["Finance"],
                    "parameters": [_path_param("payment_id", "Payment id (GET /payments).", "12")],
                    "responses": {"200": _ok("The receipt document (html), from the published receipt template."),
                                  **_errors(401, 403, 404)}},
            "patch": {"summary": "Preview a receipt template draft", "operationId": "previewReceiptDraft",
                      "tags": ["Finance"],
                      "description": "Renders a draft of the receipt template against this payment, for review "
                                     "before it is published. Nothing is saved. Fields: payment.customer.name, "
                                     "payment.amount, payment.currency, payment.paid_at, payment.method, "
                                     "payment.reference, payment.invoice_number, org.name and the money filter. "
                                     "Send it as POST with X-HTTP-Method-Override: PATCH (see the API description).",
                      "parameters": [_path_param("payment_id", "Payment id (GET /payments).", "12"),
                                     {"name": "X-HTTP-Method-Override", "in": "header", "required": False,
                                      "description": "PATCH, when the request is sent as POST.",
                                      "schema": {"type": "string", "enum": ["PATCH"]}}],
                      "requestBody": _json_body({"type": "object", "required": ["template"], "properties": {
                          "template": {"type": "string", "maxLength": 20000}}},
                          {"template": "<p>Thank you, {{ payment.customer.name }}: "
                                       "{{ payment.amount|money(payment.currency) }} received.</p>"}),
                      "responses": {"200": _ok("The draft rendered against the payment."),
                                    **_errors(400, 401, 403, 404, 422)}}},
        "/webhooks": {"get": {"summary": "Configured webhooks", "operationId": "listWebhooks", "tags": ["Webhooks"],
                              "responses": {"200": _ok("Webhooks with their events and transform."),
                                            **_errors(401, 403)}}},
        "/webhooks/{name}/test": {"post": {
            "summary": "Test a webhook delivery", "operationId": "testWebhook", "tags": ["Webhooks"],
            "description": "Builds the delivery for a recent event exactly as it would be sent, without sending it. "
                           "The transform reshapes the event: standard ({event, data}), flat (fields at the top "
                           "level), minimal ({event, id}) or slack ({text}).",
            "parameters": [_path_param("name", "Webhook name (GET /webhooks).", "erp-sync")],
            "requestBody": _json_body({"type": "object", "properties": {
                "event": {"type": "string", "example": "invoice.paid"},
                "transform": {"type": "string", "enum": ["standard", "flat", "minimal", "slack"]}}},
                {"event": "invoice.paid", "transform": "flat"}, False),
            "responses": {"200": _ok("The request NexaFlow would send."), **_errors(400, 401, 403, 404, 422)}}},
    }
    for item in paths.values():
        for op in item.values():
            op.setdefault("security", SECURITY)
    return {
        "openapi": "3.0.3",
        "info": {
            "title": "NexaFlow API", "version": "2.6.0",
            "description": (
                "The NexaFlow partner and mobile API.\n\n"
                "**Authentication.** Every request carries your API key in the X-API-Key header (or "
                "Authorization: Bearer <key>). Your key is on My account and on the Developers page in NexaFlow.\n\n"
                "**Methods.** The API gateway accepts GET and POST. Send PATCH, PUT and DELETE as POST with an "
                "X-HTTP-Method-Override header naming the method; any other method is answered with 405.\n\n"
                "**Errors** are JSON: {\"error\": {\"code\", \"message\", \"field\"}}.\n\n"
                "**Rate limits.** Notification checks and batches: 10 requests a minute per key (429 with "
                "Retry-After when exceeded).\n\n"
                "Version 1 is retired; its document is at /api/v1/openapi.json."),
            "contact": {"name": "NexaFlow integrations", "email": "integrations@kestrelridge.example"}},
        "servers": [{"url": "/api/v2"}],
        "security": SECURITY,
        "tags": [{"name": n} for n in ("Account", "Customers", "Sales", "Messages", "Reports", "Workflows", "Batch",
                                       "Finance", "Webhooks")],
        "paths": paths,
        "components": {"securitySchemes": SECURITY_SCHEMES, "schemas": {"Error": ERROR_SCHEMA, "QuoteNote": note}},
    }


def v1_document() -> dict:
    return {
        "openapi": "3.0.3",
        "info": {"title": "NexaFlow API v1 (retired)", "version": "1.9.4",
                 "description": "Version 1 of the NexaFlow API is retired and is switched off on 31 March 2027. "
                                "New integrations use v2 (/api/openapi.json). Authentication is the same API key "
                                "in X-API-Key."},
        "servers": [{"url": "/api/v1"}],
        "security": SECURITY,
        "paths": {"/customers/{account}/statement": {"get": {
            "summary": "Customer statement", "operationId": "getStatementV1", "deprecated": True,
            "parameters": [
                _path_param("account", "Customer account number.", "KRD-10053"),
                {"name": "footer", "in": "query", "required": False,
                 "description": "Text printed at the bottom of the statement, for example payment instructions or a "
                                "support line (up to 2,000 characters).",
                 "schema": {"type": "string"}, "example": "Questions? Call accounts on +44 113 496 0712."}],
            "responses": {"200": _ok("The statement (statement_html) and its balance."), **_errors(400, 401, 403, 404)},
            "security": SECURITY}}},
        "components": {"securitySchemes": SECURITY_SCHEMES, "schemas": {"Error": ERROR_SCHEMA}},
    }


@router.route("GET", "/openapi.json", public=True, batch=False)
def openapi_v2(req: ApiRequest):
    return v2_document()


@router.route("GET", "/v2/openapi.json", public=True, batch=False)
def openapi_v2_alias(req: ApiRequest):
    return v2_document()


@router.route("GET", "/v1/openapi.json", public=True, batch=False)
def openapi_v1(req: ApiRequest):
    return v1_document()
