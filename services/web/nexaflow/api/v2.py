"""NexaFlow REST API v2: the partner and mobile API.

Handlers only read and check the request, load NexaFlow records and call the rendering or rules service
that owns the feature (workers.call, which also reports the call). Nothing here compiles or evaluates a
template, formula, rule or script.
"""
from __future__ import annotations

import base64
import binascii
import json
import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from werkzeug.datastructures import MultiDict

from .. import audit, db, samples, workers
from .core import (ApiError, ApiRequest, bad_request, int_arg, not_found, router, service_failure, text_field)

TEMPLATE_LIMIT = 20_000


def _money(value) -> str:
    return f"{Decimal(str(value or 0)):,.2f}"


def _num(value):
    if isinstance(value, Decimal):
        return float(value)
    return value


def _iso(value):
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    if isinstance(value, date):
        return value.isoformat()
    return value


def _display_date(value) -> str:
    if isinstance(value, datetime):
        return value.strftime("%d %b %Y %H:%M")
    if isinstance(value, date):
        return value.strftime("%d %b %Y")
    return str(value or "")


def _jsonable(row: dict) -> dict:
    return {k: _iso(_num(v)) for k, v in row.items()}


# ---------------------------------------------------------------------------- index and account
@router.route("GET", "/v2", public=True, batch=False)
def index(req: ApiRequest):
    return {"name": "NexaFlow API", "version": "2.6", "documentation": "/api/openapi.json",
            "authentication": "X-API-Key header or Authorization: Bearer <key>"}


@router.route("GET", "/v2/me")
def me(req: ApiRequest):
    u = req.user
    return {"username": u["username"], "full_name": u["full_name"], "email": u["email"], "role": u["role"],
            "permissions": sorted(u["perms"])}


@router.route("GET", "/v2/customers")
def customers(req: ApiRequest):
    req.require("customers.view")
    limit = int_arg(req.args, "limit", 25, 1, 100)
    offset = int_arg(req.args, "offset", 0, 0, 100000)
    rows = db.query("SELECT account_number, name, segment, region, city, status FROM customers ORDER BY name "
                    "LIMIT %s OFFSET %s", (limit, offset))
    return {"customers": rows, "limit": limit, "offset": offset,
            "total": db.scalar("SELECT COUNT(*) FROM customers")}


@router.route("GET", "/v2/products")
def products(req: ApiRequest):
    rows = db.query("SELECT sku, name, unit, unit_price, tax_rate FROM products WHERE active ORDER BY sku")
    return {"products": [_jsonable(r) for r in rows]}


# ---------------------------------------------------------------------------- quotes
NOTES_SCHEMA = ('notes must be an array of note objects, for example [{"audience": "customer", "text": '
                '"Delivery within five working days."}]. audience is "customer" (printed on the quote) or "internal".')


def _quote_notes(value) -> list[dict]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise bad_request(NOTES_SCHEMA, "notes")
    if len(value) > 20:
        raise bad_request("A quote can have at most 20 notes.", "notes")
    notes = []
    for i, note in enumerate(value):
        if not isinstance(note, dict) or set(note) - {"audience", "text"}:
            raise bad_request(NOTES_SCHEMA, f"notes[{i}]")
        if note.get("audience") not in ("customer", "internal"):
            raise bad_request('audience must be "customer" or "internal".', f"notes[{i}].audience")
        if not isinstance(note.get("text"), str):
            raise bad_request("text must be a string.", f"notes[{i}].text")
        if len(note["text"]) > 2000:
            raise bad_request("A note is longer than 2,000 characters.", f"notes[{i}].text")
        notes.append({"audience": note["audience"], "text": note["text"].replace("\r\n", "\n")})
    return notes


def _quote_lines(value) -> list[tuple[dict, Decimal]]:
    schema = 'lines must be a non-empty array of {"sku": "KR-1001", "quantity": 10} objects (at most 50).'
    if not isinstance(value, list) or not value or len(value) > 50:
        raise bad_request(schema, "lines")
    catalogue = {p["sku"]: p for p in db.query("SELECT * FROM products WHERE active")}
    lines = []
    for i, line in enumerate(value):
        if not isinstance(line, dict) or not isinstance(line.get("sku"), str):
            raise bad_request(schema, f"lines[{i}]")
        qty = line.get("quantity")
        if isinstance(qty, bool) or not isinstance(qty, (int, float)) or not 0 < qty <= 100000:
            raise bad_request("quantity must be a number between 1 and 100,000.", f"lines[{i}].quantity")
        product = catalogue.get(line["sku"])
        if product is None:
            raise bad_request(f"Unknown product {line['sku'][:40]!r}. GET /api/v2/products lists them.",
                              f"lines[{i}].sku")
        lines.append((product, Decimal(str(qty))))
    return lines


@router.route("POST", "/v2/quotes/preview")
def quote_preview(req: ApiRequest):
    req.require("invoices.edit")
    body = req.json_object()
    account = text_field(body, "customer", 40, required=True)
    customer = db.query("SELECT * FROM customers WHERE account_number = %s", (account,), one=True)
    if customer is None:
        raise not_found("Unknown customer account.")
    lines = _quote_lines(body.get("lines"))
    notes = _quote_notes(body.get("notes"))
    valid_days = body.get("valid_days", 30)
    if isinstance(valid_days, bool) or not isinstance(valid_days, int) or not 1 <= valid_days <= 90:
        raise bad_request("valid_days must be a whole number between 1 and 90.", "valid_days")
    issued = date.today()
    out_lines, subtotal, tax = [], Decimal(0), Decimal(0)
    for product, qty in lines:
        total = (product["unit_price"] * qty).quantize(Decimal("0.01"))
        subtotal += total
        tax += (total * product["tax_rate"] / 100).quantize(Decimal("0.01"))
        out_lines.append({"sku": product["sku"], "description": product["name"], "quantity": float(qty),
                          "unit_price": float(product["unit_price"]), "line_total": float(total)})
    quote = {"number": f"Q-{issued:%Y}-DRAFT", "issue_date": _display_date(issued),
             "valid_until": _display_date(issued + timedelta(days=valid_days)), "currency": "GBP",
             "subtotal": float(subtotal), "tax_total": float(tax), "total": float(subtotal + tax),
             "customer": samples.plain(customer, ("name", "account_number", "address_line1", "city", "postcode",
                                                  "country")),
             "lines": out_lines}
    res = workers.call("quote.preview", {"quote": quote, "notes": notes, "org": samples.org()},
                       inputs={"customer": account, "lines": json.dumps(body.get("lines")), "notes": json.dumps(notes),
                               "valid_days": str(valid_days)},
                       actor=req.actor, request_ref=account)
    if not res.ok:
        raise service_failure(res)
    audit.record("quote.previewed", "customer", account, {"via": "api"}, actor=req.user)
    return {"quote": {"number": quote["number"], "customer": {"account_number": account, "name": customer["name"]},
                      "currency": "GBP", "issue_date": issued.isoformat(),
                      "valid_until": (issued + timedelta(days=valid_days)).isoformat(), "lines": out_lines,
                      "subtotal": float(subtotal), "tax_total": float(tax), "total": float(subtotal + tax),
                      "notes": notes},
            "html": res.result.get("html", "")}


# ---------------------------------------------------------------------------- partner messages
MESSAGE_FIELDS = ("template", "subject", "body", "customer")


def _message_fields(req: ApiRequest) -> dict:
    if req.body_format == "xml":
        root = req.body
        if root.tag != "message":
            raise bad_request("The XML document must be a <message> element with <template> and <body> children.")
        return {name: (root.findtext(name) or "") for name in MESSAGE_FIELDS if root.find(name) is not None}
    data = req.json_object() if req.body_format != "form" else req.body
    return {name: data[name] for name in MESSAGE_FIELDS if name in data}


@router.route("GET", "/v2/messages/templates")
def message_templates(req: ApiRequest):
    req.require("templates.view")
    rows = db.query("SELECT key, name, category, subject FROM email_templates ORDER BY name")
    return {"templates": rows}


@router.route("POST", "/v2/messages/preview", formats=("json", "form", "xml"))
def message_preview(req: ApiRequest):
    req.require("templates.view")
    data = _message_fields(req)
    key = text_field(data, "template", 80, required=True)
    tpl = db.query("SELECT * FROM email_templates WHERE key = %s", (key,), one=True)
    if tpl is None:
        raise not_found("Unknown message template. GET /api/v2/messages/templates lists them.")
    subject = text_field(data, "subject", 300, default=tpl["subject"]) if "subject" in data else tpl["subject"]
    body = text_field(data, "body", TEMPLATE_LIMIT, default=tpl["body"]) if "body" in data else tpl["body"]
    account = text_field(data, "customer", 40)
    if account:
        customer = db.query("SELECT id FROM customers WHERE account_number = %s", (account,), one=True)
        if customer is None:
            raise not_found("Unknown customer account.")
        customer_id = customer["id"]
    else:
        customer_id = db.scalar("SELECT MIN(c.id) FROM customers c JOIN contacts p ON p.customer_id = c.id "
                                "WHERE c.status = 'active'")
    sample = samples.email_sample(customer_id, req.user)
    fmt = req.body_format if req.body_format in ("json", "form", "xml") else "json"
    res = workers.call("partner_message.preview", {"format": fmt, "subject": subject, "body": body, "sample": sample},
                       inputs={"subject": subject, "body": body}, actor=req.actor, request_ref=key)
    if not res.ok:
        raise service_failure(res)
    return {"template": key, "format": fmt, "subject": res.result.get("subject", ""), "html": res.result.get("html", "")}


# ---------------------------------------------------------------------------- customer statements
def statement_data(account: str) -> tuple[dict, dict, list[dict], dict]:
    """(customer, period, invoices, totals) for a customer's 12-month statement."""
    customer = db.query("SELECT * FROM customers WHERE account_number = %s", (account,), one=True)
    if customer is None:
        raise not_found("Unknown customer account.")
    start, end = date.today() - timedelta(days=365), date.today()
    rows = db.query("SELECT invoice_number, issue_date, due_date, status, currency, total, paid, balance "
                    "FROM v_invoice_balances WHERE customer_id = %s AND status NOT IN ('draft', 'void') "
                    "AND issue_date >= %s ORDER BY issue_date, invoice_number", (customer["id"], start))
    totals = {"invoiced": sum((r["total"] for r in rows), Decimal(0)), "paid": sum((r["paid"] for r in rows), Decimal(0)),
              "balance": sum((r["balance"] for r in rows), Decimal(0))}
    return customer, {"from": start, "to": end}, rows, totals


def render_statement(req: ApiRequest, account: str, footer: str):
    customer, period, rows, totals = statement_data(account)
    statement = {
        "customer": samples.plain(customer, ("account_number", "name", "address_line1", "city", "postcode", "country",
                                             "billing_email")),
        "period": {"from": _display_date(period["from"]), "to": _display_date(period["to"])},
        "currency": "GBP",
        "invoices": [{"number": r["invoice_number"], "issue_date": _display_date(r["issue_date"]),
                      "due_date": _display_date(r["due_date"]), "status": r["status"], "total": _money(r["total"]),
                      "paid": _money(r["paid"]), "balance": _money(r["balance"])} for r in rows],
        "totals": {k: _money(v) for k, v in totals.items()},
        "org": samples.org(),
    }
    res = workers.call("statement.render", {"statement": statement, "footer": footer},
                       inputs={"footer": footer}, actor=req.actor, request_ref=account)
    if not res.ok:
        raise service_failure(res)
    return customer, period, rows, totals, res.result.get("html", "")


@router.route("GET", "/v2/customers/{account}/statement")
def customer_statement(req: ApiRequest, account: str):
    req.require("invoices.view")
    customer, period, rows, totals, html = render_statement(req, account, "")
    return {"customer": {"account_number": customer["account_number"], "name": customer["name"]},
            "period": {"from": period["from"].isoformat(), "to": period["to"].isoformat()}, "currency": "GBP",
            "invoices": [_jsonable(r) for r in rows], "totals": {k: float(v) for k, v in totals.items()}, "html": html}


# ---------------------------------------------------------------------------- reports
REPORT_FIELDS = ("id", "name", "description", "dataset", "period", "row_count", "generated_at", "layout", "header_html")
REPORT_DEFAULT_FIELDS = ("id", "name", "dataset", "period", "row_count", "generated_at")


@router.route("GET", "/v2/reports")
def reports(req: ApiRequest):
    req.require("reports.view")
    rows = db.query("SELECT d.id, d.name, d.description, d.dataset, l.name AS layout FROM report_definitions d "
                    "LEFT JOIN report_layouts l ON l.id = d.layout_id ORDER BY d.id")
    return {"reports": rows}


def _fields(req: ApiRequest) -> list[str]:
    raw = req.args.get("fields")
    if raw is None or not raw.strip():
        return list(REPORT_DEFAULT_FIELDS)
    fields = [f.strip() for f in raw.split(",") if f.strip()]
    for f in fields:
        if f not in REPORT_FIELDS:
            raise bad_request(f"Unknown field {f[:40]!r}. Available fields: {', '.join(REPORT_FIELDS)}.", "fields")
    return list(dict.fromkeys(fields))


@router.route("POST", "/v2/reports/{report_id}/render")
def report_render(req: ApiRequest, report_id: str):
    req.require("reports.view")
    fields = _fields(req)
    body = req.json_object()
    header = text_field(body, "header", TEMPLATE_LIMIT)
    now = datetime.now(timezone.utc)
    period = text_field(body, "period", 60, default=now.strftime("%B %Y")) or now.strftime("%B %Y")
    if not report_id.isdigit():
        raise not_found("Unknown report.")
    report = db.query("SELECT d.*, u.full_name AS owner, l.name AS layout, l.header_template FROM report_definitions d "
                      "LEFT JOIN users u ON u.id = d.owner_id LEFT JOIN report_layouts l ON l.id = d.layout_id "
                      "WHERE d.id = %s", (int(report_id),), one=True)
    if report is None:
        raise not_found("Unknown report.")
    row_count = db.scalar("SELECT row_count FROM report_runs WHERE report_id = %s AND status = 'completed' "
                          "ORDER BY started_at DESC LIMIT 1", (report["id"],)) or 0
    out = {"id": report["id"], "name": report["name"], "description": report["description"],
           "dataset": report["dataset"], "period": period, "row_count": row_count,
           "generated_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "layout": report["layout"]}
    if "header_html" in fields:
        # The rendered header is computed only when a client asks for it.
        source = header or report["header_template"] or ""
        meta = {"id": str(report["id"]), "name": report["name"], "description": report["description"],
                "dataset": report["dataset"], "period": period, "row_count": str(row_count),
                "generated_at": now.strftime("%d %b %Y %H:%M"), "owner": report["owner"] or req.user["full_name"]}
        res = workers.call("report.render", {"header": source, "report": meta}, inputs={"header": header},
                           actor=req.actor, request_ref=f"report-{report['id']}")
        if not res.ok:
            raise service_failure(res)
        out["header_html"] = res.result.get("header_html", "")
    return {f: out[f] for f in fields}


# ---------------------------------------------------------------------------- notification checks and batches
def _check_sample(req: ApiRequest, body: dict) -> dict:
    number = text_field(body, "request", 40)
    if number:
        pr = db.query("SELECT * FROM purchase_requests WHERE request_number = %s", (number,), one=True)
        if pr is None:
            raise not_found("Unknown purchase request.")
    else:
        pr = db.query("SELECT * FROM purchase_requests ORDER BY created_at DESC LIMIT 1", one=True)
    workflow_id = body.get("workflow", 1)
    if isinstance(workflow_id, bool) or not isinstance(workflow_id, int):
        raise bad_request("workflow must be a workflow id.", "workflow")
    wf = db.query("SELECT w.name, (SELECT s.name FROM workflow_steps s WHERE s.workflow_id = w.id AND "
                  "s.step_type = 'approval' ORDER BY s.position LIMIT 1) AS step FROM workflows w WHERE w.id = %s",
                  (workflow_id,), one=True)
    if wf is None:
        raise not_found("Unknown workflow.")
    return {"request": samples.request_sample(pr),
            "approver": {"full_name": req.user["full_name"], "email": req.user["email"]},
            "workflow": {"name": wf["name"], "step": wf["step"] or ""}}


@router.route("POST", "/v2/notifications/check", limit="checks")
def notification_check(req: ApiRequest):
    req.require("workflows.view")
    body = req.json_object()
    subject = text_field(body, "subject", 300)
    text = text_field(body, "body", TEMPLATE_LIMIT, required=True)
    sample = _check_sample(req, body)
    res = workers.call("notification.check", {"subject": subject, "body": text, "sample": sample},
                       inputs={"subject": subject, "body": text}, actor=req.actor,
                       request_ref=sample["request"]["number"])
    if not res.ok:
        if res.status == "error":
            raise ApiError(422, "invalid_template", "The template could not be rendered.")
        raise service_failure(res)
    return {"deliverable": bool(res.result.get("deliverable"))}


BATCH_LIMIT = 50


@router.route("POST", "/v2/batch", limit="batch", batch=False)
def batch(req: ApiRequest):
    body = req.json_object()
    items = body.get("requests")
    if not isinstance(items, list) or not items:
        raise bad_request('requests must be a non-empty array of {"method", "path", "body"} objects.', "requests")
    if len(items) > BATCH_LIMIT:
        raise bad_request(f"A batch can hold at most {BATCH_LIMIT} requests.", "requests")
    for i, item in enumerate(items):
        if not isinstance(item, dict) or not isinstance(item.get("path"), str):
            raise bad_request("Every request needs a method and a path.", f"requests[{i}]")
    return {"responses": [_run_one(req, item, i) for i, item in enumerate(items)]}


def _run_one(parent: ApiRequest, item: dict, index: int) -> dict:
    ident = item.get("id", str(index))
    method = str(item.get("method") or "GET").upper()
    path, _, query = item["path"].partition("?")
    result = {"id": ident}
    try:
        if method not in ("GET", "POST"):
            raise ApiError(405, "method_not_allowed", "Batched requests use GET or POST.")
        if not path.startswith("/api/v2/"):
            raise not_found("Batched requests address /api/v2/ resources.")
        route, params = router.match(method, path[len("/api"):])
        if not route.batch:
            raise bad_request("Batches cannot be nested.")
        sub = ApiRequest(method, path[len("/api"):], MultiDict(_query(query)), user=parent.user)
        if method == "POST" and item.get("body") is not None:
            sub.body, sub.body_format = item["body"], "json"
        payload = route.handler(sub, **params)
        status = 200
        if isinstance(payload, tuple):
            status, payload = payload
        result.update(status=status, body=payload)
    except ApiError as exc:
        result.update(status=exc.status, body=exc.payload())
    return result


def _query(text: str) -> list[tuple[str, str]]:
    from urllib.parse import parse_qsl
    return parse_qsl(text, keep_blank_values=True)


# ---------------------------------------------------------------------------- ledger
LEDGER_FIELDS = ("invoice_number", "customer", "issue_date", "due_date", "status", "currency", "amount", "paid",
                 "balance", "days_overdue")
DEFAULT_COLUMNS = {"vat": "round({amount} / 6, 2)"}            # VAT share of a total at 20 %
COLUMN_NAME = re.compile(r"^[a-z][a-z0-9_]{0,31}$")


def encode_cursor(state: dict) -> str:
    raw = json.dumps(state, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode_cursor(cursor: str) -> dict:
    problem = ApiError(400, "invalid_cursor", "The cursor is not valid. Use the next_cursor value of a previous page.")
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4))
        state = json.loads(raw.decode("utf-8"))
    except (binascii.Error, ValueError, UnicodeDecodeError):
        raise problem from None
    if not isinstance(state, dict):
        raise problem
    after, columns = state.get("after", 0), state.get("columns", {})
    if isinstance(after, bool) or not isinstance(after, int) or not 0 <= after <= 1_000_000:
        raise problem
    if not isinstance(columns, dict) or len(columns) > 5:
        raise problem
    for name, formula in columns.items():
        if not COLUMN_NAME.match(name) or not isinstance(formula, str) or not 0 < len(formula) <= 500:
            raise problem
    return {"after": after, "columns": columns}


@router.route("GET", "/v2/ledger")
def ledger(req: ApiRequest):
    req.require("invoices.view")
    limit = int_arg(req.args, "limit", 20, 1, 50)
    cursor = req.args.get("cursor") or ""
    state = decode_cursor(cursor) if cursor else {"after": 0, "columns": dict(DEFAULT_COLUMNS)}
    rows = db.query("SELECT b.invoice_number, c.name AS customer, b.issue_date, b.due_date, b.status, b.currency, "
                    "b.total AS amount, b.paid, b.balance, b.days_overdue FROM v_invoice_balances b JOIN customers c "
                    "ON c.id = b.customer_id WHERE b.status <> 'draft' ORDER BY b.issue_date, b.invoice_number "
                    "OFFSET %s LIMIT %s", (state["after"], limit + 1))
    more = len(rows) > limit
    rows = [_jsonable(r) for r in rows[:limit]]
    if state["columns"] and rows:
        res = workers.call("ledger.compute", {"rows": rows, "columns": state["columns"]},
                           inputs={"cursor": cursor, "columns": json.dumps(state["columns"])}, actor=req.actor,
                           request_ref=f"ledger-{state['after']}")
        if not res.ok:
            raise service_failure(res, "invalid_column")
        for row, values in zip(rows, res.result.get("values") or []):
            if isinstance(values, dict):
                row.update({k: v for k, v in values.items() if k not in LEDGER_FIELDS})
    next_cursor = encode_cursor({"after": state["after"] + len(rows), "columns": state["columns"]}) if more else None
    return {"rows": rows, "limit": limit, "next_cursor": next_cursor}


# ---------------------------------------------------------------------------- payments and receipts
def _payment(payment_id: str) -> dict:
    if not payment_id.isdigit():
        raise not_found("Unknown payment.")
    row = db.query("SELECT p.id, p.amount, p.paid_at, p.method, p.reference, i.invoice_number, i.currency, "
                   "c.name AS customer_name, c.account_number, c.billing_email FROM payments p JOIN invoices i ON "
                   "i.id = p.invoice_id JOIN customers c ON c.id = i.customer_id WHERE p.id = %s",
                   (int(payment_id),), one=True)
    if row is None:
        raise not_found("Unknown payment.")
    return row


def _payment_json(p: dict) -> dict:
    return {"id": p["id"], "invoice_number": p["invoice_number"], "customer": p["customer_name"],
            "amount": float(p["amount"]), "currency": p["currency"], "paid_at": _iso(p["paid_at"]),
            "method": p["method"], "reference": p["reference"]}


def _receipt(req: ApiRequest, p: dict, template: str):
    payment = {"id": p["id"], "reference": p["reference"] or "", "amount": float(p["amount"]), "currency": p["currency"],
               "method": p["method"], "paid_at": _display_date(p["paid_at"]), "invoice_number": p["invoice_number"],
               "customer": {"name": p["customer_name"], "account_number": p["account_number"],
                            "billing_email": p["billing_email"]}}
    res = workers.call("receipt.render", {"payment": payment, "org": samples.org(), "template": template},
                       inputs={"template": template}, actor=req.actor, request_ref=f"payment-{p['id']}")
    if not res.ok:
        raise service_failure(res)
    return {"payment": _payment_json(p), "source": res.result.get("source", "published"),
            "html": res.result.get("html", "")}


@router.route("GET", "/v2/payments")
def payments(req: ApiRequest):
    req.require("invoices.view")
    limit = int_arg(req.args, "limit", 20, 1, 100)
    rows = db.query("SELECT p.id, p.amount, p.paid_at, p.method, p.reference, i.invoice_number, i.currency, "
                    "c.name AS customer_name FROM payments p JOIN invoices i ON i.id = p.invoice_id JOIN customers c "
                    "ON c.id = i.customer_id ORDER BY p.paid_at DESC LIMIT %s", (limit,))
    return {"payments": [_payment_json(r) for r in rows]}


@router.route("GET", "/v2/receipts/{payment_id}")
def receipt(req: ApiRequest, payment_id: str):
    req.require("invoices.view")
    return _receipt(req, _payment(payment_id), "")


@router.route("PATCH", "/v2/receipts/{payment_id}")
def receipt_draft(req: ApiRequest, payment_id: str):
    req.require("invoices.edit")
    body = req.json_object()
    template = text_field(body, "template", TEMPLATE_LIMIT, required=True)
    return _receipt(req, _payment(payment_id), template)


# ---------------------------------------------------------------------------- approval rules (workflow designer)
@router.route("POST", "/v2/internal/rules/evaluate")
def rules_evaluate(req: ApiRequest):
    req.require("workflows.edit")
    body = req.json_object()
    condition = text_field(body, "condition", 2000, required=True)
    number = text_field(body, "request", 40)
    if number:
        pr = db.query("SELECT * FROM purchase_requests WHERE request_number = %s", (number,), one=True)
        if pr is None:
            raise not_found("Unknown purchase request.")
    else:
        pr = db.query("SELECT * FROM purchase_requests WHERE status = 'pending' ORDER BY created_at DESC LIMIT 1",
                      one=True) or db.query("SELECT * FROM purchase_requests ORDER BY id LIMIT 1", one=True)
    requester = db.query("SELECT full_name FROM users WHERE id = %s", (pr["requester_id"],), one=True)
    sample = {"number": pr["request_number"], "amount": float(pr["amount"]), "currency": pr["currency"],
              "department": pr["department"], "costCenter": pr["cost_center"], "category": pr["category"],
              "vendor": pr["vendor"] or "", "requester": requester["full_name"] if requester else ""}
    res = workers.call("rule.evaluate", {"condition": condition, "request": sample}, inputs={"condition": condition},
                       actor=req.actor, request_ref=pr["request_number"])
    if not res.ok:
        raise service_failure(res, "invalid_condition")
    return {"request": pr["request_number"], "matched": bool(res.result.get("matched")),
            "value": res.result.get("value")}


# ---------------------------------------------------------------------------- webhooks
WEBHOOKS = {
    "erp-sync": {"url": "https://erp.kestrelridge.example/hooks/nexaflow/payments",
                 "events": ["invoice.paid", "invoice.overdue"], "transform": "standard",
                 "description": "Payment and dunning updates for the ERP."},
    "finance-chat": {"url": "https://chat.kestrelridge.example/hooks/finance",
                     "events": ["invoice.paid", "purchase_request.approved"], "transform": "slack",
                     "description": "Posts payments and approvals to the finance channel."},
    "warehouse-dispatch": {"url": "https://wms.kestrelridge.example/api/inbound/nexaflow",
                           "events": ["purchase_request.approved"],
                           "transform": {"type": "script",
                                         "source": "({ reference: data.request_number, department: data.department, "
                                                   "value: data.amount })"},
                           "description": "Announces approved purchases to the warehouse system."},
}


def _event_payload(event: str) -> dict:
    if event == "invoice.paid":
        row = db.query("SELECT i.invoice_number, c.name AS customer, i.total AS amount, i.currency, p.paid_at, p.method "
                       "FROM invoices i JOIN customers c ON c.id = i.customer_id JOIN payments p ON p.invoice_id = i.id "
                       "WHERE i.status = 'paid' ORDER BY p.paid_at DESC LIMIT 1", one=True)
    elif event == "invoice.overdue":
        row = db.query("SELECT b.invoice_number, c.name AS customer, b.total AS amount, b.balance, b.currency, b.due_date, "
                       "b.days_overdue FROM v_invoice_balances b JOIN customers c ON c.id = b.customer_id WHERE "
                       "b.status = 'overdue' ORDER BY b.due_date LIMIT 1", one=True)
    else:
        row = db.query("SELECT request_number, department, amount, currency, vendor, decided_at AS approved_at FROM "
                       "purchase_requests WHERE status = 'approved' ORDER BY decided_at DESC NULLS LAST LIMIT 1", one=True)
    return _jsonable(row or {})


@router.route("GET", "/v2/webhooks")
def webhooks(req: ApiRequest):
    req.require("automation.edit")
    return {"webhooks": [{"name": name, **hook} for name, hook in WEBHOOKS.items()]}


@router.route("POST", "/v2/webhooks/{name}/test")
def webhook_test(req: ApiRequest, name: str):
    req.require("automation.edit")
    hook = WEBHOOKS.get(name)
    if hook is None:
        raise not_found("Unknown webhook. GET /api/v2/webhooks lists them.")
    body = req.json_object()
    event = text_field(body, "event", 64) or hook["events"][0]
    if event not in hook["events"]:
        raise bad_request(f"This webhook is subscribed to {', '.join(hook['events'])}.", "event")
    transform = body.get("transform", hook["transform"])
    if transform is not None and not isinstance(transform, (str, dict)):
        raise bad_request("transform must be the name of a transform: standard, flat, minimal or slack.", "transform")
    res = workers.call("webhook.test", {"webhook": {"name": name, "url": hook["url"]}, "event": event,
                                        "payload": _event_payload(event), "transform": transform},
                       inputs={"transform": json.dumps(transform)}, actor=req.actor, request_ref=name)
    if not res.ok:
        raise service_failure(res, "invalid_transform")
    return {"webhook": name, "event": event, **res.result}
