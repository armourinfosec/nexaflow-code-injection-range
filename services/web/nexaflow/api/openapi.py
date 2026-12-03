"""OpenAPI 3 documents of the NexaFlow API: v2 at /api/openapi.json, the retired v1 at /api/v1/openapi.json."""
from __future__ import annotations

from .core import ApiRequest, router

ERROR = {"$ref": "#/components/schemas/Error"}
SECURITY = [{"ApiKey": []}, {"Bearer": []}]
MERGE_PATCH = "application/merge-patch+json"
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
        "/ledger/views/custom": {"get": {
            "summary": "Custom ledger view", "operationId": "getCustomLedgerView", "tags": ["Finance"],
            "description": "The invoice ledger (every invoice except drafts, oldest first) with the computed columns "
                           "the finance team shares (for example monthly interest), each calculated for every row.",
            "parameters": [{"name": "limit", "in": "query", "schema": {"type": "integer", "default": 20,
                                                                         "maximum": 50}}],
            "responses": {"200": _ok("The shared columns and the rows with their values."),
                          **_errors(400, 401, 403, 422)}}},
        "/exports": {"get": {
            "summary": "Recent report exports", "operationId": "listExports", "tags": ["Reports"],
            "responses": {"200": _ok("Recent export files and the workspace's export settings."),
                          **_errors(401, 403)}}},
        "/exports/templates": {"get": {
            "summary": "Export templates", "operationId": "listExportTemplates", "tags": ["Reports"],
            "description": "Layouts for report exports, uploaded under Reports → Export templates, and whether each "
                           "one is signed.",
            "responses": {"200": _ok("The export templates."), **_errors(401, 403)}}},
        "/exports/{template_id}/render": {"post": {
            "summary": "Export a report with a template", "operationId": "renderExport", "tags": ["Reports"],
            "parameters": [_path_param("template_id", "Export template id (GET /exports/templates).",
                                       "et_0c5a71e2")],
            "requestBody": _json_body({"type": "object", "properties": {
                "report": {"type": "integer", "default": 1, "description": "Saved report id (GET /reports)."}}},
                {"report": 1}, False),
            "responses": {"200": _ok("The exported file's content."), **_errors(401, 403, 404, 422)}}},
        "/automations/import": {"post": {
            "summary": "Import an automation", "operationId": "importAutomation", "tags": ["Automation"],
            "description": "Imports an automation exported from another NexaFlow workspace. The export file is a JSON "
                           "document whose bundle is the automation (name, event and steps) as base64-encoded "
                           "JSON. Steps are set, tag and notify; exports from older workspaces can also contain "
                           "script steps. Imported automations are not switched on: try one with a dry run.",
            "requestBody": _json_body({"type": "object", "required": ["format", "version", "bundle"], "properties": {
                "format": {"type": "string", "enum": ["nexaflow.automation-export"]},
                "version": {"type": "integer", "enum": [1, 2]},
                "bundle": {"type": "string", "format": "byte", "description": (
                    "Base64 of {\"name\": \"…\", \"event\": \"invoice.paid\", \"steps\": [{\"type\": \"tag\", "
                    "\"tag\": \"paid-in-full\"}]}. Events: invoice.paid, invoice.overdue, "
                    "purchase_request.approved.")}}}),
            "responses": {"201": _ok("The imported automation's id and its dry-run URL."),
                          **_errors(400, 401, 403, 422)}}},
        "/automations/{automation_id}/dry-run": {"post": {
            "summary": "Dry-run an imported automation", "operationId": "dryRunAutomation", "tags": ["Automation"],
            "description": "Plays an imported automation against the most recent event of its kind and reports each "
                           "step's outcome and the actions it would take. Nothing is changed.",
            "parameters": [_path_param("automation_id", "Imported automation id.", "imp_1f2e3d4c")],
            "requestBody": _json_body({"type": "object", "properties": {
                "event": {"type": "string", "description": "Another event to play it against."}}}, {}, False),
            "responses": {"200": _ok("The steps, actions and log of the dry run."),
                          **_errors(400, 401, 403, 404, 422)}}},
        "/forms": {"get": {
            "summary": "Intake forms", "operationId": "listForms", "tags": ["Automation"],
            "responses": {"200": _ok("The intake forms."), **_errors(401, 403)}}},
        "/forms/{form_id}/rules": {"get": {
            "summary": "An intake form's field rules", "operationId": "getFormRules", "tags": ["Automation"],
            "parameters": [_path_param("form_id", "Form id (GET /forms).", "1")],
            "responses": {"200": _ok("The form, its integration and its fields' validation rules."),
                          **_errors(401, 403, 404)}}},
        "/webhooks/inbound/{source}": {"post": {
            "summary": "Receive an event from a connected system", "operationId": "receiveInboundEvent",
            "tags": ["Webhooks"], "security": [],
            "description": "Connected systems post their events here instead of calling the API with a key. The "
                           "raw body is signed with the source's signing secret: X-NexaFlow-Signature: "
                           "sha256=<HMAC-SHA256 of the body, hex>. The body is {event, reference, record, "
                           "transform}: event is invoice.paid, invoice.overdue or purchase_request.approved, and "
                           "transform is the source's automation script that shapes the record before automations "
                           "see it. Accepted events can be replayed from the GraphQL API (replayInboundEvent).",
            "parameters": [_path_param("source", "The connected system.", "erp-sync"),
                           {"name": "X-NexaFlow-Signature", "in": "header", "required": True,
                            "schema": {"type": "string", "example": "sha256=3f9a…"}}],
            "requestBody": _json_body({"type": "object", "required": ["event", "record"], "properties": {
                "event": {"type": "string", "example": "invoice.paid"},
                "reference": {"type": "string", "example": "ERP-77120"},
                "record": {"type": "object"},
                "transform": {"type": "string", "maxLength": 8000}}},
                {"event": "invoice.paid", "reference": "ERP-77120",
                 "record": {"invoice_number": "INV-2026-0142", "amount": 14860, "currency": "GBP"},
                 "transform": "actions.tag('erp-synced');"}),
            "responses": {"202": _ok("The event was verified and accepted: its id."),
                          "401": {"description": "No signature, or the signature does not match the body.",
                                  "content": {"application/json": {"schema": ERROR}}},
                          **_errors(400, 404, 415, 422)}}},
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
                                       "Finance", "Webhooks", "Automation")],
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
            "security": SECURITY}},
            "/partner/messages/render": {"post": {
                "summary": "Render a partner message", "operationId": "renderPartnerMessageV1", "deprecated": True,
                "description": "Renders a message template for a partner channel with the partner's own subject and "
                               "body. Replaced by POST /api/v3/partner/messages/render. Partners whose templates were "
                               "written for the 2019 partner template engine send them unchanged with "
                               "X-Template-Dialect: legacy: in that dialect values are written [[ customer.first_name ]] "
                               "and logic [% if ... %] ... [% endif %].",
                "parameters": [{"name": "X-Template-Dialect", "in": "header", "required": False,
                                "description": "standard (default) or legacy, for templates made for the 2019 partner "
                                               "template engine.",
                                "schema": {"type": "string", "enum": ["standard", "legacy"], "default": "standard"}}],
                "requestBody": {"required": True, "content": {
                    "application/json": {"schema": {"type": "object", "required": ["template"], "properties": {
                        "template": {"type": "string", "example": "invoice-issued"}, "subject": {"type": "string"},
                        "body": {"type": "string"}, "customer": {"type": "string"}}}},
                    "application/xml": {"schema": {"type": "object", "xml": {"name": "message"}}}}},
                "responses": {"200": _ok("The rendered subject and message (html)."),
                              **_errors(400, 401, 403, 404, 415, 422)},
                "security": SECURITY}},
            "/service-sessions": {"post": {
                "summary": "Open a service account session", "operationId": "openServiceSession", "deprecated": True,
                "description": "Service accounts (for example the ledger service account svc-ledger) open a session "
                               "of 30 minutes with their password. The session is sent in X-Service-Session.",
                "requestBody": _json_body({"type": "object", "required": ["account", "password"], "properties": {
                    "account": {"type": "string", "example": "svc-ledger"}, "password": {"type": "string"}}}),
                "responses": {"201": _ok("The session and its lifetime."), **_errors(400, 401)},
                "security": []}},
            "/ledger/columns": {"put": {
                "summary": "Save a shared ledger column", "operationId": "putLedgerColumn", "deprecated": True,
                "description": "Saves a computed column for the finance team's custom ledger view (GET "
                               "/api/v2/ledger/views/custom). The formula uses the ledger fields in braces, for "
                               "example round({balance} * 0.08 / 12, 2). Ledger service account only. Send it as POST "
                               "with X-HTTP-Method-Override: PUT.",
                "parameters": [{"name": "X-Service-Session", "in": "header", "required": True,
                                "schema": {"type": "string"}},
                               {"name": "X-HTTP-Method-Override", "in": "header", "required": False,
                                "schema": {"type": "string", "enum": ["PUT"]}}],
                "requestBody": _json_body({"type": "object", "required": ["name", "formula"], "properties": {
                    "name": {"type": "string", "example": "monthly_interest"}, "label": {"type": "string"},
                    "formula": {"type": "string", "maxLength": 500, "example": "round({balance} * 0.08 / 12, 2)"}}}),
                "responses": {"200": _ok("The saved column."), **_errors(400, 401, 422)},
                "security": []}}},
        "components": {"securitySchemes": SECURITY_SCHEMES, "schemas": {"Error": ERROR_SCHEMA}},
    }


def v3_document() -> dict:
    message = {"type": "object", "required": ["template"], "properties": {
        "template": {"type": "string", "description": "Key of a message template (GET /api/v2/messages/templates).",
                     "example": "invoice-issued"},
        "subject": {"type": "string", "maxLength": 240}, "body": {"type": "string", "maxLength": 240,
                                                                  "description": "Merge tags such as {customer.first_name}."},
        "customer": {"type": "string", "description": "Account number of the sample recipient."}}}
    condition = {"type": "object", "required": ["expr"], "properties": {
        "expr": {"type": "string", "maxLength": 500, "example": "amount > 25000"}, "label": {"type": "string"}}}
    paths = {
        "/partner/messages/render": {"post": {
            "summary": "Render a partner message", "operationId": "renderPartnerMessage", "tags": ["Partners"],
            "description": "Renders a message template, or the partner's own subject and body (merge tags only), for "
                           "a sample customer. JSON, form posts and the XML message format are accepted. Every value "
                           "is checked by the API firewall; values are limited to 240 characters.",
            "requestBody": {"required": True, "content": {
                "application/json": {"schema": message, "example": {
                    "template": "invoice-issued", "body": "Hi {customer.first_name}, invoice {invoice.number} is ready."}},
                "application/x-www-form-urlencoded": {"schema": message},
                "application/xml": {"schema": {"type": "object", "xml": {"name": "message"},
                                               "properties": message["properties"]}}}},
            "responses": {"200": _ok("The rendered subject and message (html)."),
                          "403": {"description": "Blocked by the API firewall.",
                                  "content": {"application/json": {"schema": ERROR}}},
                          **_errors(400, 401, 404, 415, 422)}}},
        "/notifications/dry-run": {"post": {
            "summary": "Dry-run a workflow notification", "operationId": "dryRunNotification",
            "tags": ["Workflows"],
            "description": "Applies a JSON merge patch (RFC 7396) to a saved notification template's subject and "
                           "body, renders it for a purchase request and reports whether it would be delivered: 204 "
                           "when it would be sent, 422 when it would not (or could not be rendered). Nothing is "
                           "returned and nothing is saved. 120 dry runs a minute per key.",
            "parameters": [{"name": "template", "in": "query", "schema": {"type": "integer", "default": 1}},
                           {"name": "request", "in": "query", "schema": {"type": "string"},
                            "description": "Purchase request number (default: the latest request)."}],
            "requestBody": {"required": True, "content": {MERGE_PATCH: {"schema": {"type": "object", "properties": {
                "subject": {"type": "string", "nullable": True, "maxLength": 200},
                "body": {"type": "string", "nullable": True, "maxLength": 200}}},
                "example": {"body": "{% if request.amount > 10000 %}Please approve {{ request.number }} today.{% endif %}"}}}},
            "responses": {"204": {"description": "The notification would be delivered."},
                          "403": {"description": "Blocked by the API firewall.",
                                  "content": {"application/json": {"schema": ERROR}}},
                          "415": {"description": "The body is not a JSON merge patch."},
                          "422": {"description": "The notification would not be delivered."},
                          **_errors(400, 401, 404, 429)}}},
        "/routing/rules:test": {"post": {
            "summary": "Test a routing rule", "operationId": "testRoutingRule", "tags": ["Workflows"],
            "description": "Evaluates a routing rule's conditions against a purchase request and returns each "
                           "condition's value. Conditions use the request's fields (number, amount, currency, "
                           "department, costCenter, category, vendor, requester), comparisons, matches (a regular "
                           "expression) and and / or / not.",
            "requestBody": _json_body({"type": "object", "required": ["when"], "properties": {
                "request": {"type": "string", "example": "PR-2026-0042"},
                "when": {"type": "object", "properties": {"all": {"type": "array", "items": condition},
                                                          "any": {"type": "array", "items": condition}}}}},
                {"when": {"all": [{"expr": "amount > 25000"}, {"expr": "department == 'Finance'"}]}}),
            "responses": {"200": _ok("Whether the rule matches, and each condition's value."),
                          "403": {"description": "Blocked by the API firewall.",
                                  "content": {"application/json": {"schema": ERROR}}},
                          **_errors(400, 401, 404, 422)}}},
    }
    for item in paths.values():
        for op in item.values():
            op.setdefault("security", SECURITY)
    return {
        "openapi": "3.0.3",
        "info": {"title": "NexaFlow API v3 (preview)", "version": "3.0.0-preview.4",
                 "description": "Preview of version 3 for partner integrations. Requests pass the API firewall, "
                                "which answers 403 with the rule's id when a value is not accepted. Authentication "
                                "is the same API key as v2."},
        "servers": [{"url": "/api/v3"}],
        "security": SECURITY,
        "tags": [{"name": "Partners"}, {"name": "Workflows"}],
        "paths": paths,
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


@router.route("GET", "/v3/openapi.json", public=True, batch=False)
def openapi_v3(req: ApiRequest):
    return v3_document()
