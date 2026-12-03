"""The report builder API (/graphql): schema and resolvers.

Resolvers read NexaFlow records and call the rendering or rules service that owns a feature (workers.call,
which also reports the call). Nothing here compiles or evaluates a template, formula, condition or script.
"""
from __future__ import annotations

import json
from datetime import date, datetime, timezone

from graphql import build_schema
from graphql.language import ObjectValueNode, StringValueNode
from graphql.utilities import value_from_ast_untyped

from .. import db, samples, workers
from ..api import v2
from ..views import reports as report_views
from .common import (ApiProblem, Context, bad_input, from_global_id, not_found, pk_of, plain, service_result, text,
                     to_global_id)

TEMPLATE_LIMIT = 20_000

SDL = '''
"""
NexaFlow report builder API. Authenticate with your NexaFlow API key in the X-API-Key header or as a bearer
token. Every object with an ID can be fetched again with Query.node.
"""
schema {
  query: Query
  mutation: Mutation
}

"""An object with a global ID."""
interface Node {
  """Global ID of the object. Query.node fetches the object by this ID."""
  id: ID!
}

"""Any JSON value: an object, a list, a string, a number, a boolean or null."""
scalar JSON

"""
How an automation shapes an event record before it is forwarded: the name of a built-in transform (standard,
flat, minimal or slack) or a transform object exported from the automation designer, for example
{pick: ["invoice_number", "amount"]} or {rename: {invoice_number: "reference"}}.
"""
scalar Transform

type Query {
  """The account the API key belongs to."""
  viewer: Viewer!

  """Fetches any object by its global ID."""
  node(id: ID!): Node

  """Fetches several objects by their global IDs, in the order given. Unknown IDs give null."""
  nodes(ids: [ID!]!): [Node]!

  """Customers, by name."""
  customers(first: Int = 25, offset: Int = 0, segment: String, search: String): [Customer!]!

  """A customer by account number, for example KRD-10053."""
  customer(account: String!): Customer

  """Invoices, newest first."""
  invoices(first: Int = 25, offset: Int = 0, status: InvoiceStatus, customer: String): [Invoice!]!

  """An invoice by number, for example INV-2026-0042."""
  invoice(number: String!): Invoice

  """Products in the catalogue."""
  products: [Product!]!

  """Saved reports."""
  reports: [Report!]!

  """The datasets ad hoc reports are built from, with their fields."""
  datasets: [Dataset!]!

  """
  A saved report as the report viewer shows it: the report's layout with the first rows of its data, rendered
  as HTML.
  """
  reportPreview(
    """Global ID of the report (Report.id)."""
    id: ID!
    """Reporting period printed under the title. Default: the current month."""
    period: String
    """
    Title printed on the report instead of the report's name. Report fields can be used, for example
    {{ report.name }} for {{ report.period }}.
    """
    titleTemplate: String @deprecated(reason: "Report titles come from the saved report. Clients from 4.0 on do not send a title.")
  ): ReportPreview!

  """
  Builds an unsaved report from a dataset and a list of calculated columns, for the report designer. Nothing is
  saved.
  """
  previewReport(input: ReportInput!): ReportTable!

  """Customers, invoices, reports and message templates whose name or number contains the text."""
  search(text: String!, first: Int = 10): [Node!]!

  """
  Whether a workflow notification would be delivered: true when its message renders with text for a sample
  approval request, false when it renders empty. Notification templates use the workflow notification syntax,
  for example {{ request.number }}. Variables: request.number, request.amount, request.currency,
  request.department, request.cost_center, request.vendor, request.description, request.requester,
  approver.full_name, approver.email, workflow.name, workflow.step, tenant.name and tenant.support_email.
  Requests that include this field are limited to 10 a minute per API key.
  """
  notificationDeliverable(
    """The notification message."""
    template: String!
    """Subject line."""
    subject: String
    """Purchase request used as the sample, for example PR-2026-0042. Default: the latest request."""
    request: String
  ): Boolean!

  """Events automations can forward to other systems."""
  automationEvents: [AutomationEvent!]!

  """
  The body an automation would forward for the latest record of an event, shaped by a transform. Nothing is
  sent.
  """
  automationPreview(event: AutomationEventName!, transform: Transform = "standard"): AutomationPreview!
}

type Mutation {
  """
  Simulates an approval routing rule: checks a routing condition against a purchase request with the amount,
  department and category given, as the workflow designer does before a rule is saved. Conditions use the
  workflow designer's expression syntax, for example amount > 25000 and department == 'Finance'. Nothing is
  saved.
  """
  simulateRoute(input: RouteSimulationInput!): RouteSimulation!
}

"""Your account."""
type Viewer {
  username: String!
  fullName: String!
  email: String!
  role: String!
  """Permissions of your role. Fields that need another permission answer FORBIDDEN."""
  permissions: [String!]!
}

type Customer implements Node {
  id: ID!
  accountNumber: String!
  name: String!
  industry: String!
  segment: String!
  region: String!
  city: String!
  country: String!
  status: String!
  billingEmail: String!
  paymentTermsDays: Int!
  creditLimit: Float!
  customerSince: String!
  """The customer's invoices, newest first."""
  invoices(first: Int = 10, status: InvoiceStatus): [Invoice!]!
  """Documents on file for the customer, most recently updated first."""
  documents(status: DocumentStatus): [CustomerDocument!]!
}

enum InvoiceStatus {
  DRAFT
  SENT
  PAID
  OVERDUE
  VOID
}

type Invoice implements Node {
  id: ID!
  number: String!
  customer: Customer!
  issueDate: String!
  dueDate: String!
  status: InvoiceStatus!
  currency: String!
  total: Float!
  paid: Float!
  balance: Float!
  daysOverdue: Int!
}

type Product implements Node {
  id: ID!
  sku: String!
  name: String!
  unit: String!
  unitPrice: Float!
  taxRate: Float!
}

type Report implements Node {
  id: ID!
  name: String!
  description: String!
  """invoices, customers, approvals or tickets."""
  dataset: String!
  """Name of the report layout."""
  layout: String
  owner: String
  schedule: String
  columns: [ReportColumn!]!
}

"""A column of a saved report: a field of the dataset, or a formula calculated from the row's fields."""
type ReportColumn {
  label: String!
  field: String
  formula: String
}

type ReportPreview {
  report: Report!
  period: String!
  """Rows in the report's latest run."""
  rowCount: Int!
  """The report page (HTML)."""
  html: String!
}

type Dataset {
  name: String!
  """Fields of a row. Formulas use them in braces, for example {amount}."""
  fields: [String!]!
}

input ReportInput {
  """invoices or customers (Query.datasets)."""
  dataset: String!
  """Calculated columns, at most 10."""
  columns: [ColumnInput!]!
  """Rows in the preview, 1 to 25."""
  limit: Int = 10
}

"""A calculated column."""
input ColumnInput {
  label: String!
  """
  Formula calculated for every row. Fields in braces, arithmetic, comparisons, condition ? a : b and the
  functions round, min, max and abs, for example round({amount} * 0.2, 2).
  """
  formula: String!
}

type ReportTable {
  dataset: String!
  """Labels of the calculated columns."""
  columns: [String!]!
  rows: [ReportRow!]!
}

type ReportRow {
  """The row's fields."""
  record: JSON!
  """Calculated values, in column order."""
  values: [JSON]!
}

"""A stored customer message template."""
type EmailTemplate implements Node {
  id: ID!
  key: String!
  name: String!
  """transactional or notification."""
  category: String!
  subject: String!
  locale: String!
  updatedAt: String!
  """
  The message as it would be sent to a customer: the template, or a draft subject and body for it, filled
  with the customer's data. Merge tags: {customer.first_name}, {customer.last_name}, {customer.company},
  {customer.email}, {invoice.number}, {invoice.total}, {invoice.currency}, {invoice.due_date}, {sender.name},
  {sender.company} and {sender.support_email}.
  """
  preview(
    subject: String
    body: String
    """Customer account the sample data comes from. Default: the first active customer."""
    customer: String
  ): EmailPreview!
}

type EmailPreview {
  subject: String!
  html: String!
}

enum DocumentStatus {
  DRAFT
  READY
  DELIVERED
}

"""A document on file for a customer: a letter, a statement or a contract document."""
type CustomerDocument implements Node {
  id: ID!
  title: String!
  status: DocumentStatus!
  """Name of the document's saved layout."""
  layout: String
  updatedAt: String!
  """
  The document as a page (HTML). Portals that show documents in their own branding send their own page layout,
  written in the document layout language: ${document.title}, ${document.body_html?no_esc}, ${customer.name},
  ${customer.account_number}, ${customer.contact_name}, ${sender.full_name}, ${org.name}, ${org.legal_name} and
  ${today}. Without a layout the standard document page is used.
  """
  preview(layout: String): DocumentPreview!
}

type DocumentPreview {
  title: String!
  html: String!
}

enum AutomationEventName {
  INVOICE_PAID
  INVOICE_OVERDUE
  PURCHASE_REQUEST_APPROVED
}

type AutomationEvent {
  name: AutomationEventName!
  """The event's name in automations and webhooks, for example invoice.paid."""
  key: String!
  description: String!
}

type AutomationPreview {
  event: String!
  """The transform that was applied: its name, or the kind of transform object."""
  transform: String!
  """The event record before the transform."""
  record: JSON!
  """What would be forwarded."""
  body: JSON
}

input RouteSimulationInput {
  """Routing condition, at most 500 characters."""
  condition: String!
  amount: Float!
  department: String!
  category: String
  currency: String = "GBP"
}

type RouteSimulation {
  """Whether the rule would route the request."""
  matched: Boolean!
  """The condition's value."""
  value: String
  request: SimulatedRequest!
}

type SimulatedRequest {
  number: String!
  amount: Float!
  currency: String!
  department: String!
  category: String
  requester: String!
}
'''


# ============================================================================ objects
def _ctx(info) -> Context:
    return info.context


def customer_node(row: dict) -> dict:
    return {"__typename": "Customer", "_pk": row["id"], "id": to_global_id("Customer", row["id"]),
            "accountNumber": row["account_number"], "name": row["name"], "industry": row["industry"],
            "segment": row["segment"], "region": row["region"], "city": row["city"], "country": row["country"],
            "status": row["status"], "billingEmail": row["billing_email"],
            "paymentTermsDays": row["payment_terms_days"], "creditLimit": plain(row["credit_limit"]),
            "customerSince": plain(row["customer_since"])}


INVOICE_SQL = ("SELECT b.id, b.customer_id, b.invoice_number, b.issue_date, b.due_date, b.status, b.currency, b.total, "
               "b.paid, b.balance, b.days_overdue FROM v_invoice_balances b")


def invoice_node(row: dict) -> dict:
    return {"__typename": "Invoice", "_pk": row["id"], "_customer": row["customer_id"],
            "id": to_global_id("Invoice", row["id"]), "number": row["invoice_number"],
            "issueDate": plain(row["issue_date"]), "dueDate": plain(row["due_date"]), "status": row["status"].upper(),
            "currency": row["currency"], "total": plain(row["total"]), "paid": plain(row["paid"]),
            "balance": plain(row["balance"]), "daysOverdue": int(row["days_overdue"] or 0)}


def product_node(row: dict) -> dict:
    return {"__typename": "Product", "_pk": row["id"], "id": to_global_id("Product", row["id"]), "sku": row["sku"],
            "name": row["name"], "unit": row["unit"], "unitPrice": plain(row["unit_price"]),
            "taxRate": plain(row["tax_rate"])}


REPORT_SQL = ("SELECT d.*, u.full_name AS owner, l.name AS layout FROM report_definitions d LEFT JOIN users u "
              "ON u.id = d.owner_id LEFT JOIN report_layouts l ON l.id = d.layout_id")


def report_node(row: dict) -> dict:
    columns = [{"label": str(c.get("label", "")), "field": c.get("field"), "formula": c.get("formula")}
               for c in (row["columns"] or []) if isinstance(c, dict)]
    return {"__typename": "Report", "_pk": row["id"], "id": to_global_id("Report", row["id"]), "name": row["name"],
            "description": row["description"], "dataset": row["dataset"], "layout": row["layout"],
            "owner": row["owner"], "schedule": row["schedule"], "columns": columns}


def template_node(row: dict) -> dict:
    return {"__typename": "EmailTemplate", "_pk": row["id"], "_body": row["body"], "id": to_global_id("EmailTemplate", row["id"]),
            "key": row["key"], "name": row["name"], "category": row["category"], "subject": row["subject"],
            "locale": row["locale"], "updatedAt": plain(row["updated_at"])}


DOCUMENT_SQL = ("SELECT d.id, d.customer_id, d.title, d.body, d.status, d.updated_at, l.name AS layout FROM "
                "customer_documents d LEFT JOIN document_layouts l ON l.id = d.layout_id")


def document_node(row: dict) -> dict:
    return {"__typename": "CustomerDocument", "_pk": row["id"], "_customer": row["customer_id"], "_body": row["body"],
            "id": to_global_id("CustomerDocument", row["id"]), "title": row["title"], "status": row["status"].upper(),
            "layout": row["layout"], "updatedAt": plain(row["updated_at"])}


def _one(sql: str, key) -> dict | None:
    return db.query(sql, (key,), one=True)


NODES = {   # type name -> (permission, loader by database key)
    "Customer": ("customers.view", lambda pk: _maybe(customer_node, _one("SELECT * FROM customers WHERE id = %s", pk))),
    "Invoice": ("invoices.view", lambda pk: _maybe(invoice_node, _one(INVOICE_SQL + " WHERE b.id = %s", pk))),
    "Product": (None, lambda pk: _maybe(product_node, _one("SELECT * FROM products WHERE id = %s AND active", pk))),
    "Report": ("reports.view", lambda pk: _maybe(report_node, _one(REPORT_SQL + " WHERE d.id = %s", pk))),
    "EmailTemplate": ("templates.view", lambda pk: _maybe(template_node, _one("SELECT * FROM email_templates WHERE id = %s", pk))),
    "CustomerDocument": ("documents.view", lambda pk: _maybe(document_node, _one(DOCUMENT_SQL + " WHERE d.id = %s", pk))),
}


def _maybe(build, row):
    return build(row) if row else None


def _load_node(ctx: Context, global_id: str):
    type_name, key = from_global_id(global_id)
    entry = NODES.get(type_name)
    if entry is None or not key.isdigit():
        return None
    permission, fetch = entry
    if permission:
        ctx.require(permission)
    return fetch(int(key))


def _limit(value, name: str, low: int, high: int) -> int:
    if value is None:
        return low
    if not low <= value <= high:
        raise bad_input(f"{name} must be between {low} and {high}.", name)
    return value


# ============================================================================ query resolvers
def resolve_viewer(_, info):
    u = _ctx(info).user
    return {"username": u["username"], "fullName": u["full_name"], "email": u["email"], "role": u["role"],
            "permissions": sorted(u["perms"])}


def resolve_node(_, info, id):
    return _load_node(_ctx(info), id)


def resolve_nodes(_, info, ids):
    if len(ids) > 50:
        raise bad_input("At most 50 IDs.", "ids")
    out = []
    for gid in ids:
        try:
            out.append(_load_node(_ctx(info), gid))
        except ApiProblem as exc:
            if exc.code != "BAD_USER_INPUT":
                raise
            out.append(None)
    return out


def resolve_customers(_, info, first=25, offset=0, segment=None, search=None):
    _ctx(info).require("customers.view")
    first, offset = _limit(first, "first", 1, 100), _limit(offset, "offset", 0, 100_000)
    where, params = [], []
    if segment:
        where.append("lower(segment) = lower(%s)")
        params.append(text(segment, "segment", 40))
    if search:
        where.append("(name ILIKE %s OR account_number ILIKE %s)")
        term = "%" + text(search, "search", 80) + "%"
        params += [term, term]
    sql = "SELECT * FROM customers" + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY name LIMIT %s OFFSET %s"
    return [customer_node(r) for r in db.query(sql, (*params, first, offset))]


def customer_by_account(account: str) -> dict | None:
    return _maybe(customer_node, _one("SELECT * FROM customers WHERE account_number = %s",
                                      text(account, "account", 40).strip()))


def resolve_customer(_, info, account):
    _ctx(info).require("customers.view")
    return customer_by_account(account)


def resolve_customer_invoices(customer, info, first=10, status=None):
    _ctx(info).require("invoices.view")
    first = _limit(first, "first", 1, 100)
    if status:
        rows = db.query(INVOICE_SQL + " WHERE b.customer_id = %s AND b.status = %s ORDER BY b.issue_date DESC LIMIT %s",
                        (customer["_pk"], status.lower(), first))
    else:
        rows = db.query(INVOICE_SQL + " WHERE b.customer_id = %s ORDER BY b.issue_date DESC LIMIT %s",
                        (customer["_pk"], first))
    return [invoice_node(r) for r in rows]


def resolve_customer_documents(customer, info, status=None):
    _ctx(info).require("documents.view")
    if status:
        rows = db.query(DOCUMENT_SQL + " WHERE d.customer_id = %s AND d.status = %s ORDER BY d.updated_at DESC, d.id",
                        (customer["_pk"], status.lower()))
    else:
        rows = db.query(DOCUMENT_SQL + " WHERE d.customer_id = %s ORDER BY d.updated_at DESC, d.id", (customer["_pk"],))
    return [document_node(r) for r in rows]


def resolve_invoices(_, info, first=25, offset=0, status=None, customer=None):
    _ctx(info).require("invoices.view")
    first, offset = _limit(first, "first", 1, 100), _limit(offset, "offset", 0, 100_000)
    where, params = [], []
    if status:
        where.append("b.status = %s")
        params.append(status.lower())
    if customer:
        where.append("b.customer_id = (SELECT id FROM customers WHERE account_number = %s)")
        params.append(text(customer, "customer", 40).strip())
    sql = INVOICE_SQL + (" WHERE " + " AND ".join(where) if where else "") + \
        " ORDER BY b.issue_date DESC, b.invoice_number DESC LIMIT %s OFFSET %s"
    return [invoice_node(r) for r in db.query(sql, (*params, first, offset))]


def resolve_invoice(_, info, number):
    _ctx(info).require("invoices.view")
    return _maybe(invoice_node, _one(INVOICE_SQL + " WHERE b.invoice_number = %s", text(number, "number", 40).strip()))


def resolve_invoice_customer(invoice, info):
    _ctx(info).require("customers.view")
    return _maybe(customer_node, _one("SELECT * FROM customers WHERE id = %s", invoice["_customer"]))


def resolve_products(_, info):
    return [product_node(r) for r in db.query("SELECT * FROM products WHERE active ORDER BY sku")]


def resolve_reports(_, info):
    _ctx(info).require("reports.view")
    return [report_node(r) for r in db.query(REPORT_SQL + " ORDER BY d.id")]


DATASETS = ("invoices", "customers")


def resolve_datasets(_, info):
    _ctx(info).require("reports.view")
    return [{"name": name, "fields": list(report_views.FIELDS[name])} for name in DATASETS]


def resolve_search(_, info, first=10, **args):
    ctx = _ctx(info)
    first = _limit(first, "first", 1, 50)
    term = "%" + text(args.get("text"), "text", 80, required=True).strip() + "%"
    found: list[dict] = []
    if ctx.can("customers.view"):
        found += [customer_node(r) for r in db.query(
            "SELECT * FROM customers WHERE name ILIKE %s OR account_number ILIKE %s ORDER BY name LIMIT %s",
            (term, term, first))]
    if ctx.can("invoices.view"):
        found += [invoice_node(r) for r in db.query(
            INVOICE_SQL + " WHERE b.invoice_number ILIKE %s ORDER BY b.issue_date DESC LIMIT %s", (term, first))]
    if ctx.can("reports.view"):
        found += [report_node(r) for r in db.query(REPORT_SQL + " WHERE d.name ILIKE %s ORDER BY d.id LIMIT %s",
                                                   (term, first))]
    if ctx.can("templates.view"):
        found += [template_node(r) for r in db.query(
            "SELECT * FROM email_templates WHERE name ILIKE %s OR key ILIKE %s ORDER BY name LIMIT %s",
            (term, term, first))]
    return found[:first]


# ---------------------------------------------------------------------------- reportPreview (report viewer)
def _cell(value) -> str:
    if value is None:
        return ""
    if isinstance(value, float):
        return f"{value:,.2f}"
    return str(value)


def resolve_report_preview(_, info, id, period=None, titleTemplate=None):
    ctx = _ctx(info)
    ctx.require("reports.view")
    title = text(titleTemplate, "titleTemplate", 1_000)
    now = datetime.now(timezone.utc)
    period = text(period, "period", 60).strip() or now.strftime("%B %Y")
    report = _one(REPORT_SQL + " WHERE d.id = %s", pk_of(id, "Report", "report"))
    if report is None:
        raise not_found("Unknown report.")
    dataset = report["dataset"]
    fields = [c for c in (report["columns"] or []) if isinstance(c, dict) and c.get("field") in report_views.FIELDS[dataset]]
    status = (report["filters"] or {}).get("status", "all")
    rows = report_views._rows(dataset, status, 10)
    row_count = db.scalar("SELECT row_count FROM report_runs WHERE report_id = %s AND status = 'completed' "
                          "ORDER BY started_at DESC LIMIT 1", (report["id"],)) or len(rows)
    meta = {"id": str(report["id"]), "name": report["name"], "description": report["description"],
            "dataset": dataset, "period": period, "owner": report["owner"] or ctx.user["full_name"],
            "generated_at": now.strftime("%d %b %Y %H:%M"), "row_count": str(row_count)}
    o = samples.org()
    res = workers.call("api.gql.title", {"report": meta, "title": title,
                                         "columns": [str(c.get("label", c["field"])) for c in fields],
                                         "rows": [[_cell(r.get(c["field"])) for c in fields] for r in rows],
                                         "org": {k: o[k] for k in ("name", "legal_name", "website")}},
                       inputs={"id": id, "period": period, "titleTemplate": title}, actor=ctx.actor,
                       request_ref=f"report-{report['id']}")
    result = service_result(res)
    return {"report": report_node(report), "period": period, "rowCount": int(row_count), "html": result.get("html", "")}


# ---------------------------------------------------------------------------- previewReport (report designer)
def resolve_preview_report(_, info, input):
    ctx = _ctx(info)
    ctx.require("reports.view")
    dataset = text(input.get("dataset"), "dataset", 40).strip()
    if dataset not in DATASETS:
        raise bad_input("Unknown dataset. Query.datasets lists them.", "input.dataset")
    columns = input.get("columns") or []
    if not columns:
        raise bad_input("Add at least one column.", "input.columns")
    if len(columns) > 10:
        raise bad_input("A report preview has at most 10 columns.", "input.columns")
    cols = []
    for i, column in enumerate(columns):
        label = text(column.get("label"), f"input.columns[{i}].label", 60).strip() or f"Column {i + 1}"
        formula = text(column.get("formula"), f"input.columns[{i}].formula", 500)
        cols.append({"label": label, "formula": formula})
    limit = _limit(input.get("limit"), "input.limit", 1, 25)
    rows = report_views._rows(dataset, "all", limit)
    res = workers.call("api.gql.columns", {"dataset": dataset, "rows": rows, "columns": cols},
                       inputs={"dataset": dataset, "columns": json.dumps(cols)}, actor=ctx.actor,
                       request_ref=f"designer-{dataset}")
    values = service_result(res, "INVALID_FORMULA").get("values") or []
    return {"dataset": dataset, "columns": [c["label"] for c in cols],
            "rows": [{"record": row, "values": vals if isinstance(vals, list) else []}
                     for row, vals in zip(rows, values + [[]] * (len(rows) - len(values)))]}


# ---------------------------------------------------------------------------- EmailTemplate.preview
def _customer_id(account: str | None) -> int:
    if account:
        row = _one("SELECT id FROM customers WHERE account_number = %s", text(account, "customer", 40).strip())
        if row is None:
            raise not_found("Unknown customer account.")
        return row["id"]
    return db.scalar("SELECT MIN(c.id) FROM customers c JOIN contacts p ON p.customer_id = c.id WHERE c.status = 'active'")


def resolve_template_preview(template, info, subject=None, body=None, customer=None):
    ctx = _ctx(info)
    ctx.require("templates.view")
    subject = text(subject, "subject", 300, default=template["subject"])
    body = text(body, "body", TEMPLATE_LIMIT, default=template["_body"])
    sample = samples.email_sample(_customer_id(customer), ctx.user)
    res = workers.call("api.gql.snippet", {"subject": subject, "body": body, "sample": sample},
                       inputs={"subject": subject, "body": body}, actor=ctx.actor, request_ref=template["key"])
    result = service_result(res)
    return {"subject": result.get("subject", ""), "html": result.get("html", "")}


# ---------------------------------------------------------------------------- CustomerDocument.preview
def resolve_document_preview(document, info, layout=None):
    ctx = _ctx(info)
    ctx.require("documents.view")
    layout = text(layout, "layout", TEMPLATE_LIMIT)
    cust = _one("SELECT * FROM customers WHERE id = %s", document["_customer"])
    contact = samples.customer_contact(cust["id"])
    sender = samples.sender(ctx.user)
    o = samples.org()
    params = {
        "document": {"id": str(document["_pk"]), "title": document["title"], "status": document["status"].lower(),
                     "body": document["_body"]},
        "customer": {**samples.plain(cust, ("name", "account_number", "address_line1", "city", "postcode", "country")),
                     "contact_name": contact["full_name"] if contact else ""},
        "sender": {k: sender[k] for k in ("full_name", "title", "company", "email")},
        "org": {k: o[k] for k in ("name", "legal_name", "address")},
        "today": date.today().strftime("%d %b %Y"),
        "layout": layout,
    }
    res = workers.call("api.gql.document", params, inputs={"layout": layout}, actor=ctx.actor,
                       request_ref=f"document-{document['_pk']}")
    result = service_result(res)
    return {"title": result.get("title", document["title"]), "html": result.get("html", "")}


# ---------------------------------------------------------------------------- notificationDeliverable
def resolve_deliverable(_, info, template, subject=None, request=None):
    ctx = _ctx(info)
    ctx.require("workflows.view")
    body = text(template, "template", TEMPLATE_LIMIT, required=True)
    subject = text(subject, "subject", 300)
    number = text(request, "request", 40).strip()
    if number:
        pr = _one("SELECT * FROM purchase_requests WHERE request_number = %s", number)
        if pr is None:
            raise not_found("Unknown purchase request.")
    else:
        pr = db.query("SELECT * FROM purchase_requests ORDER BY created_at DESC LIMIT 1", one=True)
    workflow = db.query("SELECT w.name, (SELECT s.name FROM workflow_steps s WHERE s.workflow_id = w.id AND "
                        "s.step_type = 'approval' ORDER BY s.position LIMIT 1) AS step FROM workflows w "
                        "WHERE w.key = 'purchase-approval'", one=True) or {"name": "Purchase approval", "step": ""}
    sample = {"request": samples.request_sample(pr),
              "approver": {"full_name": ctx.user["full_name"], "email": ctx.user["email"]},
              "workflow": {"name": workflow["name"], "step": workflow["step"] or ""}}
    res = workers.call("api.gql.deliverable", {"subject": subject, "body": body, "sample": sample},
                       inputs={"subject": subject, "template": body}, actor=ctx.actor, request_ref=pr["request_number"])
    return bool(service_result(res, "INVALID_TEMPLATE", "The template could not be rendered.").get("deliverable"))


# ---------------------------------------------------------------------------- automations
EVENTS = {
    "INVOICE_PAID": ("invoice.paid", "An invoice was paid in full."),
    "INVOICE_OVERDUE": ("invoice.overdue", "An invoice passed its due date unpaid."),
    "PURCHASE_REQUEST_APPROVED": ("purchase_request.approved", "A purchase request received its final approval."),
}


def resolve_automation_events(_, info):
    _ctx(info).require("automation.view")
    return [{"name": name, "key": key, "description": description} for name, (key, description) in EVENTS.items()]


def resolve_automation_preview(_, info, event, transform="standard"):
    ctx = _ctx(info)
    ctx.require("automation.edit")
    key = EVENTS[event][0]
    record = v2._event_payload(key)
    res = workers.call("api.gql.transform", {"event": key, "record": record, "transform": transform},
                       inputs={"event": key, "transform": json.dumps(transform)}, actor=ctx.actor, request_ref=key)
    result = service_result(res, "INVALID_TRANSFORM")
    return {"event": key, "transform": str(result.get("transform") or ""), "record": record, "body": result.get("body")}


# ---------------------------------------------------------------------------- simulateRoute (mutation)
def resolve_simulate_route(_, info, input):
    ctx = _ctx(info)
    ctx.require("workflows.edit")
    condition = text(input.get("condition"), "input.condition", 2_000, required=True)
    amount = input.get("amount")
    if not 0 <= amount <= 10_000_000:
        raise bad_input("amount must be between 0 and 10,000,000.", "input.amount")
    department = text(input.get("department"), "input.department", 60, required=True).strip()
    category = text(input.get("category"), "input.category", 60).strip() or None
    currency = text(input.get("currency"), "input.currency", 3, default="GBP").strip().upper() or "GBP"
    request = {"number": f"SIM-{date.today():%Y%m%d}", "amount": amount, "currency": currency,
               "department": department, "category": category, "requester": ctx.user["full_name"]}
    res = workers.call("api.gql.routing", {"condition": condition, "request": request},
                       inputs={"condition": condition, "amount": str(amount), "department": department,
                               "category": category or ""}, actor=ctx.actor, request_ref=request["number"])
    result = service_result(res, "INVALID_CONDITION")
    value = result.get("value")
    shown = None if value is None else ("true" if value is True else "false" if value is False else str(value))
    return {"matched": bool(result.get("matched")), "value": shown, "request": request}


# ============================================================================ the Transform scalar
TRANSFORM_PROBLEM = "Transform must be the name of a transform or a transform object."


def _transform_value(value):
    """A variable's value (and a literal's, once read): graphql-core reports a ValueError with its location."""
    if isinstance(value, str):
        if not value.strip() or len(value) > 64:
            raise ValueError("A transform name is 1 to 64 characters long.")
        return value
    if isinstance(value, dict):
        if len(json.dumps(value)) > 10_000:
            raise ValueError("A transform object is at most 10,000 characters long.")
        return value
    raise ValueError(TRANSFORM_PROBLEM)


def _transform_literal(node, variables=None):
    if isinstance(node, StringValueNode):
        return _transform_value(node.value)
    if isinstance(node, ObjectValueNode):
        return _transform_value(value_from_ast_untyped(node, variables))
    raise ValueError(TRANSFORM_PROBLEM)


# ============================================================================ the schema
def build(extra_sdl: str = "", extra_resolvers: dict | None = None) -> object:
    """The schema, optionally with type extensions (workspace.py) and their resolvers."""
    schema = build_schema(SDL + extra_sdl)
    resolvers = {
        ("Query", "viewer"): resolve_viewer, ("Query", "node"): resolve_node, ("Query", "nodes"): resolve_nodes,
        ("Query", "customers"): resolve_customers, ("Query", "customer"): resolve_customer,
        ("Query", "invoices"): resolve_invoices, ("Query", "invoice"): resolve_invoice,
        ("Query", "products"): resolve_products, ("Query", "reports"): resolve_reports,
        ("Query", "datasets"): resolve_datasets, ("Query", "reportPreview"): resolve_report_preview,
        ("Query", "previewReport"): resolve_preview_report, ("Query", "search"): resolve_search,
        ("Query", "notificationDeliverable"): resolve_deliverable,
        ("Query", "automationEvents"): resolve_automation_events,
        ("Query", "automationPreview"): resolve_automation_preview,
        ("Mutation", "simulateRoute"): resolve_simulate_route,
        ("Customer", "invoices"): resolve_customer_invoices, ("Customer", "documents"): resolve_customer_documents,
        ("Invoice", "customer"): resolve_invoice_customer, ("EmailTemplate", "preview"): resolve_template_preview,
        ("CustomerDocument", "preview"): resolve_document_preview,
        **(extra_resolvers or {}),
    }
    for (type_name, field_name), fn in resolvers.items():
        schema.type_map[type_name].fields[field_name].resolve = fn
    transform = schema.type_map["Transform"]
    transform.parse_value = transform.coerce_input_value = _transform_value   # graphql-core 3.3 reads the latter
    transform.parse_literal = _transform_literal
    return schema


SCHEMA = build()
RATE_LIMITED_FIELDS = {"notificationDeliverable": "deliverability"}
