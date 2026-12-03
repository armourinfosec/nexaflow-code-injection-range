"""NexaFlow's SOAP integration services: what each operation reads, and which rendering or rules service it calls.

Handlers only read the request elements, load NexaFlow records and call the service that owns the feature
(workers.call, which also reports the call). Nothing here compiles or evaluates a template, formula or script.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from .. import db, samples, workers
from ..api import v2
from .envelope import (SOAP11, SOAP12, Raw, SoapFault, child, children, decimal, detail_code, el, element_text,
                       integer, split, text)
from .wsdl import Field, Operation, Service

TEMPLATE_LIMIT = 20_000
ACCOUNT_LIMIT = 40


@dataclass
class Call:
    """One SOAP request, after the envelope was parsed, the operation chosen and the caller authenticated."""

    service: Service
    operation: Operation
    version: str
    user: dict
    body: object
    username: str = ""          # WS-Security Username (ContractService)

    @property
    def ns(self) -> str:
        return self.service.namespace

    @property
    def actor(self) -> str:
        return self.user["username"]

    def text(self, name: str, limit: int, **kw) -> str:
        return text(self.body, name, self.ns, limit, **kw)


# ---------------------------------------------------------------------------- shared helpers
def not_found(message: str, field_name: str | None = None) -> SoapFault:
    return SoapFault("Client", message, detail_code("not_found", field=field_name))


def customer(account: str) -> dict:
    row = db.query("SELECT * FROM customers WHERE account_number = %s", (account.strip(),), one=True)
    if row is None:
        raise not_found("Unknown customer account.", "customerAccount")
    return row


def result_of(res) -> dict:
    """The service's result, or the fault NexaFlow answers when the rendering or rules service refused."""
    if res.ok:
        return res.result
    if res.status == "error":
        raise SoapFault("Client", res.message, detail_code("rejected"))
    if res.status == "timeout":
        raise SoapFault("Server", res.message, detail_code("timeout"))
    raise SoapFault("Server", res.message, detail_code("unavailable"))


def iso(value) -> str:
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    if isinstance(value, date):
        return value.isoformat()
    return "" if value is None else str(value)


def display_date(value) -> str:
    return v2._display_date(value)


def contact_name(customer_id) -> str:
    contact = samples.customer_contact(customer_id)
    return contact["full_name"] if contact else ""


# ============================================================================ DocumentService
DOCUMENTS = "urn:nexaflow:documents"


def list_documents(call: Call) -> list:
    cust = customer(call.text("customerAccount", ACCOUNT_LIMIT, required=True))
    rows = db.query("SELECT d.id, d.title, d.status, l.name AS layout, d.updated_at FROM customer_documents d "
                    "LEFT JOIN document_layouts l ON l.id = d.layout_id WHERE d.customer_id = %s "
                    "ORDER BY d.updated_at DESC, d.id", (cust["id"],))
    return [el("document", [el("id", r["id"]), el("title", r["title"]), el("status", r["status"]),
                            el("layout", r["layout"] or ""), el("updatedAt", iso(r["updated_at"]))]) for r in rows]


def get_document(call: Call) -> list:
    doc_id = integer(call.body, "documentId", call.ns, low=1)
    row = db.query("SELECT d.*, c.account_number, c.name AS customer_name, l.name AS layout FROM customer_documents d "
                   "JOIN customers c ON c.id = d.customer_id LEFT JOIN document_layouts l ON l.id = d.layout_id "
                   "WHERE d.id = %s", (doc_id,), one=True)
    if row is None:
        raise not_found("Unknown document.", "documentId")
    return [el("document", [el("id", row["id"]), el("title", row["title"]), el("status", row["status"]),
                            el("customerAccount", row["account_number"]), el("customerName", row["customer_name"]),
                            el("layout", row["layout"] or ""), el("body", row["body"]),
                            el("updatedAt", iso(row["updated_at"]))])]


def render_letter(call: Call) -> list:
    account = call.text("customerAccount", ACCOUNT_LIMIT, required=True)
    cust = customer(account)
    subject = call.text("subject", 200, required=True)
    body = call.text("body", 10_000, required=True)
    closing = call.text("closing", 1_000)
    today = date.today()
    reference = f"{cust['account_number']}/L{today:%y%m%d}"
    sender = samples.sender(call.user)
    params = {
        "letter": {"date": display_date(today), "reference": reference, "subject": subject},
        "body": body, "closing": closing,
        "customer": {**samples.plain(cust, ("name", "address_line1", "city", "postcode", "country")),
                     "contact_name": contact_name(cust["id"])},
        "sender": {k: sender[k] for k in ("full_name", "title", "company", "email")},
        "org": samples.org(),
    }
    res = workers.call("api.soap.letter", params,
                       inputs={"customerAccount": account, "subject": subject, "body": body, "closing": closing},
                       actor=call.actor, request_ref=reference)
    result = result_of(res)
    return [el("reference", reference), el("letterHtml", result.get("html", ""))]


def render_statement(call: Call) -> list:
    account = call.text("customerAccount", ACCOUNT_LIMIT, required=True)
    customer(account)
    remark = call.text("remark", 2_000)
    cust, period, rows, totals = v2.statement_data(account.strip())
    statement = {
        "customer": samples.plain(cust, ("account_number", "name", "address_line1", "city", "postcode", "country",
                                         "billing_email")),
        "period": {"from": display_date(period["from"]), "to": display_date(period["to"])},
        "currency": "GBP",
        "invoices": [{"number": r["invoice_number"], "issue_date": display_date(r["issue_date"]),
                      "due_date": display_date(r["due_date"]), "status": r["status"], "total": v2._money(r["total"]),
                      "paid": v2._money(r["paid"]), "balance": v2._money(r["balance"])} for r in rows],
        "totals": {k: v2._money(v) for k, v in totals.items()},
        "org": samples.org(),
    }
    res = workers.call("api.soap.statement", {"statement": statement, "remark": remark},
                       inputs={"customerAccount": account, "remark": remark}, actor=call.actor,
                       request_ref=cust["account_number"])
    result = result_of(res)
    return [el("customerAccount", cust["account_number"]), el("periodFrom", iso(period["from"])),
            el("periodTo", iso(period["to"])), el("balance", f"{totals['balance']:.2f}"), el("currency", "GBP"),
            el("statementHtml", result.get("html", ""))]


DOCUMENT_TYPES = """      <xsd:complexType name="DocumentSummary">
        <xsd:sequence>
          <xsd:element name="id" type="xsd:int"/>
          <xsd:element name="title" type="xsd:string"/>
          <xsd:element name="status" type="xsd:string"/>
          <xsd:element name="layout" type="xsd:string"/>
          <xsd:element name="updatedAt" type="xsd:dateTime"/>
        </xsd:sequence>
      </xsd:complexType>
      <xsd:complexType name="Document">
        <xsd:sequence>
          <xsd:element name="id" type="xsd:int"/>
          <xsd:element name="title" type="xsd:string"/>
          <xsd:element name="status" type="xsd:string"/>
          <xsd:element name="customerAccount" type="xsd:string"/>
          <xsd:element name="customerName" type="xsd:string"/>
          <xsd:element name="layout" type="xsd:string"/>
          <xsd:element name="body" type="xsd:string"/>
          <xsd:element name="updatedAt" type="xsd:dateTime"/>
        </xsd:sequence>
      </xsd:complexType>
"""

DOCUMENT_SERVICE = Service(
    name="DocumentService", namespace=DOCUMENTS, versions=(SOAP11, SOAP12), types=DOCUMENT_TYPES,
    doc="NexaFlow DocumentService 3.4: customer documents, letters and account statements for CRM, collections and "
        "archive integrations. SOAP 1.1 and SOAP 1.2. Authenticate with your NexaFlow API key in the X-API-Key "
        "HTTP header.",
    operations=[
        Operation("ListDocuments", list_documents, "Documents on file for a customer account, newest first.",
                  inputs=(Field("customerAccount", doc="Customer account number, for example KRD-10053."),),
                  outputs=(Field("document", "tns:DocumentSummary", min=0, max="unbounded"),),
                  permission="documents.view"),
        Operation("GetDocument", get_document, "One customer document with its text.",
                  inputs=(Field("documentId", "xsd:int"),), outputs=(Field("document", "tns:Document"),),
                  permission="documents.view"),
        Operation("RenderLetter", render_letter,
                  "Prints a letter to a customer on the company letterhead and returns it as HTML. The sender is the "
                  "account the API key belongs to.",
                  inputs=(Field("customerAccount", doc="Customer account number."),
                          Field("subject", doc="Subject line, printed in bold above the salutation."),
                          Field("body", doc="Letter text. Separate paragraphs with a blank line."),
                          Field("closing", min=0, doc="Closing line above the sender's name. Default: Kind regards,")),
                  outputs=(Field("reference"), Field("letterHtml", doc="The letter (HTML).")),
                  permission="documents.view"),
        Operation("RenderStatement", render_statement,
                  "The customer's account statement for the last twelve months, with an optional remark printed "
                  "under the account details. SOAP 1.2 only.",
                  inputs=(Field("customerAccount", doc="Customer account number."),
                          Field("remark", min=0, doc="A note for the customer, for example a payment arrangement.")),
                  outputs=(Field("customerAccount"), Field("periodFrom", "xsd:date"), Field("periodTo", "xsd:date"),
                           Field("balance", "xsd:decimal"), Field("currency"),
                           Field("statementHtml", doc="The statement (HTML).")),
                  bindings=(SOAP12,), permission="invoices.view"),
    ],
)


# ============================================================================ TemplateService
TEMPLATES = "urn:nexaflow:templates"


def list_templates(call: Call) -> list:
    rows = db.query("SELECT key, name, category, subject FROM email_templates ORDER BY name")
    return [el("template", [el("key", r["key"]), el("name", r["name"]), el("category", r["category"]),
                            el("subject", r["subject"])]) for r in rows]


def _message_preview(call: Call) -> list:
    key = call.text("template", 80).strip()
    account = call.text("customerAccount", ACCOUNT_LIMIT).strip()
    stored = None
    if key:
        stored = db.query("SELECT * FROM email_templates WHERE key = %s", (key,), one=True)
        if stored is None:
            raise not_found("Unknown message template. ListTemplates returns the keys.", "template")
    elif child(call.body, "body", call.ns) is None:
        raise SoapFault("Client", "Send a stored <template> key, a <body>, or both.", detail_code("missing_value"))
    subject = call.text("subject", 300, default=stored["subject"] if stored else "")
    body = call.text("body", TEMPLATE_LIMIT, default=stored["body"] if stored else "")
    if account:
        customer_id = customer(account)["id"]
    else:
        customer_id = db.scalar("SELECT MIN(c.id) FROM customers c JOIN contacts p ON p.customer_id = c.id "
                                "WHERE c.status = 'active'")
    sample = samples.email_sample(customer_id, call.user)
    res = workers.call("api.soap.email", {"operation": call.operation.name, "subject": subject, "body": body,
                                          "sample": sample},
                       inputs={"subject": subject, "body": body}, actor=call.actor, request_ref=key or "adhoc")
    result = result_of(res)
    return [el("subject", result.get("subject", "")), el("html", result.get("html", ""))]


def validate_template(call: Call) -> list:
    subject = call.text("subject", 500)
    body = call.text("body", TEMPLATE_LIMIT, required=True)
    number = call.text("requestNumber", 40).strip()
    if number:
        pr = db.query("SELECT * FROM purchase_requests WHERE request_number = %s", (number,), one=True)
        if pr is None:
            raise not_found("Unknown purchase request.", "requestNumber")
    else:
        pr = db.query("SELECT * FROM purchase_requests ORDER BY created_at DESC LIMIT 1", one=True)
    workflow = db.query("SELECT w.name, (SELECT s.name FROM workflow_steps s WHERE s.workflow_id = w.id AND "
                        "s.step_type = 'approval' ORDER BY s.position LIMIT 1) AS step FROM workflows w "
                        "WHERE w.key = 'purchase-approval'", one=True) or {"name": "Purchase approval", "step": ""}
    sample = {"request": samples.request_sample(pr),
              "approver": {"full_name": call.user["full_name"], "email": call.user["email"]},
              "workflow": {"name": workflow["name"], "step": workflow["step"] or ""}}
    res = workers.call("api.soap.validate", {"subject": subject, "body": body, "sample": sample},
                       inputs={"subject": subject, "body": body}, actor=call.actor, request_ref=pr["request_number"])
    if res.status == "error":
        raise SoapFault("Client", res.message, detail_code("invalid_template"))
    result_of(res)
    return [el("valid", True)]


MESSAGE_FIELDS = (Field("template", min=0, doc="Key of a stored template (ListTemplates). Its subject and body are "
                                                "used unless you send your own."),
                  Field("customerAccount", min=0, doc="Customer the sample data comes from."),
                  Field("subject", min=0, doc="Subject with merge tags such as {invoice.number}."),
                  Field("body", min=0, doc="Body with merge tags such as {customer.first_name}."))
PREVIEW_OUTPUT = (Field("subject"), Field("html"))

TEMPLATE_SERVICE = Service(
    name="TemplateService", namespace=TEMPLATES,
    doc="NexaFlow TemplateService 2.9: customer e-mail templates for mail-merge integrations, and validation of "
        "workflow notification templates. SOAP 1.1. Authenticate with your NexaFlow API key in the X-API-Key HTTP "
        "header.",
    operations=[
        Operation("ListTemplates", list_templates, "Stored customer e-mail templates.",
                  outputs=(Field("template", "tns:TemplateSummary", min=0, max="unbounded"),),
                  permission="templates.view"),
        Operation("PreviewTemplate", _message_preview,
                  "Fills a message template with a customer's data and returns the e-mail as it will be sent.",
                  inputs=MESSAGE_FIELDS, outputs=PREVIEW_OUTPUT, element="MessageTemplate",
                  permission="templates.view"),
        Operation("PreviewEmail", _message_preview,
                  "Preview of a message template with the original mail engine, for integrations built against "
                  "TemplateService 1.x. Same request document as PreviewTemplate.",
                  inputs=MESSAGE_FIELDS, outputs=PREVIEW_OUTPUT, element="MessageTemplate",
                  permission="templates.view"),
        Operation("ValidateTemplate", validate_template,
                  "Checks that a workflow notification template renders with a sample approval request. Answers "
                  "valid=true, or a fault when the template cannot be rendered. Templates use the workflow "
                  "notification syntax, for example {{ request.number }}. Variables: request.number, "
                  "request.amount, request.currency, request.department, request.cost_center, request.vendor, "
                  "request.description, request.requester, approver.full_name, approver.email, workflow.name, "
                  "workflow.step, tenant.name and tenant.support_email.",
                  inputs=(Field("subject", min=0), Field("body"),
                          Field("requestNumber", min=0, doc="Purchase request used as sample, for example "
                                                            "PR-2026-0042. Default: the latest request.")),
                  outputs=(Field("valid", "xsd:boolean"),), permission="workflows.edit"),
    ],
    types="""      <xsd:complexType name="TemplateSummary">
        <xsd:sequence>
          <xsd:element name="key" type="xsd:string"/>
          <xsd:element name="name" type="xsd:string"/>
          <xsd:element name="category" type="xsd:string"/>
          <xsd:element name="subject" type="xsd:string"/>
        </xsd:sequence>
      </xsd:complexType>
""",
)


# ============================================================================ ReportService
REPORTS = "urn:nexaflow:reports"
LAYOUT_2019 = "urn:nexaflow:reports:layout:2019"


def list_reports(call: Call) -> list:
    rows = db.query("SELECT d.id, d.name, d.dataset, l.name AS layout FROM report_definitions d "
                    "LEFT JOIN report_layouts l ON l.id = d.layout_id ORDER BY d.id")
    return [el("report", [el("id", r["id"]), el("name", r["name"]), el("dataset", r["dataset"]),
                          el("layout", r["layout"] or "")]) for r in rows]


def render_header(call: Call) -> list:
    report_id = integer(call.body, "reportId", call.ns, low=1)
    now = datetime.now(timezone.utc)
    period = call.text("period", 60).strip() or now.strftime("%B %Y")
    # Only the 2019 layout schema's element counts; an element of that name in another namespace is not part of
    # the request document.
    custom = [c for c in call.body if c.tag == f"{{{LAYOUT_2019}}}headerTemplate"]
    header = element_text(custom[0], "headerTemplate") if custom else ""
    if len(header) > TEMPLATE_LIMIT:
        raise SoapFault("Client", f"<headerTemplate> is longer than {TEMPLATE_LIMIT:,} characters.",
                        detail_code("invalid_value", field="headerTemplate"))
    report = db.query("SELECT d.*, u.full_name AS owner, l.name AS layout, l.header_template FROM report_definitions d "
                      "LEFT JOIN users u ON u.id = d.owner_id LEFT JOIN report_layouts l ON l.id = d.layout_id "
                      "WHERE d.id = %s", (report_id,), one=True)
    if report is None:
        raise not_found("Unknown report.", "reportId")
    stored = report["header_template"] or db.scalar("SELECT header_template FROM report_layouts ORDER BY id LIMIT 1")
    row_count = db.scalar("SELECT row_count FROM report_runs WHERE report_id = %s AND status = 'completed' "
                          "ORDER BY started_at DESC LIMIT 1", (report_id,)) or 0
    meta = {"id": str(report["id"]), "name": report["name"], "title": report["name"],
            "description": report["description"], "dataset": report["dataset"], "period": period,
            "row_count": str(row_count), "generated_at": now.strftime("%d %b %Y %H:%M"),
            "owner": report["owner"] or call.user["full_name"]}
    res = workers.call("api.soap.report", {"header": header if custom else stored, "report": meta},
                       inputs={"headerTemplate": header, "period": period}, actor=call.actor,
                       request_ref=f"report-{report_id}")
    result = result_of(res)
    return [el("reportId", report_id), el("title", report["name"]),
            el("layout", "custom" if custom else (report["layout"] or "Standard header")),
            el("headerHtml", result.get("header_html", ""))]


LAYOUT_SCHEMA = f"""<?xml version="1.0" encoding="utf-8"?>
<xsd:schema xmlns:xsd="http://www.w3.org/2001/XMLSchema" targetNamespace="{LAYOUT_2019}"
    xmlns:lay="{LAYOUT_2019}" elementFormDefault="qualified">
  <xsd:annotation>
    <xsd:documentation>NexaFlow report layout schema, 2019 edition. Elements of this schema let a client replace parts
      of a report's saved layout for one rendering. They are always qualified with the namespace {LAYOUT_2019}.
      Schema location: $ADDRESS?xsd=layout-2019</xsd:documentation>
  </xsd:annotation>
  <xsd:element name="headerTemplate" type="xsd:string">
    <xsd:annotation>
      <xsd:documentation>Header for this rendering, in the report template language. Fields: report.title,
        report.period, report.row_count, report.dataset, report.owner, report.generated_at, org.name, org.legal_name,
        org.website, org.settings.locale and org.settings.timezone. Example: &lt;h1&gt;{{{{ report.title }}}}&lt;/h1&gt;&lt;p&gt;{{{{ org.name }}}} · {{{{ report.period }}}}&lt;/p&gt;
        Without this element the header of the report's saved layout is used.</xsd:documentation>
    </xsd:annotation>
  </xsd:element>
  <xsd:element name="pageSize">
    <xsd:simpleType>
      <xsd:restriction base="xsd:string">
        <xsd:enumeration value="A4"/>
        <xsd:enumeration value="Letter"/>
      </xsd:restriction>
    </xsd:simpleType>
  </xsd:element>
</xsd:schema>
"""

REPORT_SERVICE = Service(
    name="ReportService", namespace=REPORTS, imports=((LAYOUT_2019, "lay", "layout-2019"),),
    schemas={"layout-2019": LAYOUT_SCHEMA},
    doc="NexaFlow ReportService 2.2: saved reports and their rendered headers for board-pack and BI integrations. "
        "SOAP 1.1. Authenticate with your NexaFlow API key in the X-API-Key HTTP header.",
    operations=[
        Operation("ListReports", list_reports, "Saved reports and their layouts.",
                  outputs=(Field("report", "tns:ReportSummary", min=0, max="unbounded"),),
                  permission="reports.view"),
        Operation("RenderHeader", render_header,
                  "The rendered header of a saved report. Clients that use the 2019 layout schema can send their own "
                  "header for this rendering.",
                  inputs=(Field("reportId", "xsd:int"), Field("period", min=0, doc="Default: the current month."),
                          Field("headerTemplate", "lay:headerTemplate", min=0, ref=True),
                          Field("pageSize", "lay:pageSize", min=0, ref=True)),
                  outputs=(Field("reportId", "xsd:int"), Field("title"), Field("layout"), Field("headerHtml")),
                  permission="reports.view"),
    ],
    types="""      <xsd:complexType name="ReportSummary">
        <xsd:sequence>
          <xsd:element name="id" type="xsd:int"/>
          <xsd:element name="name" type="xsd:string"/>
          <xsd:element name="dataset" type="xsd:string"/>
          <xsd:element name="layout" type="xsd:string"/>
        </xsd:sequence>
      </xsd:complexType>
""",
)


# ============================================================================ RatingService
RATING = "urn:nexaflow:rating"
BLOCKED_SEQUENCES = ("__", "import", "open(")


def rating_policy(raw: bytes) -> None:
    """The request policy in front of the rating engine: requests carrying code keywords are turned away."""
    content = raw.decode("utf-8", "replace").lower()
    if any(sequence in content for sequence in BLOCKED_SEQUENCES):
        raise SoapFault("Client", "The request was blocked by the request policy.",
                        detail_code("request_blocked", rule="RS-1001"))


def _rating_customer(cust: dict) -> dict:
    years = max(0, (date.today() - cust["customer_since"]).days // 365)
    return {"segment": cust["segment"], "region": cust["region"], "years": years}


def customer_rating(call: Call) -> list:
    cust = customer(call.text("customerAccount", ACCOUNT_LIMIT, required=True))
    rating = _rating_customer(cust)
    return [el("customerAccount", cust["account_number"]), el("name", cust["name"]), el("segment", rating["segment"]),
            el("region", rating["region"]), el("customerYears", rating["years"]),
            el("creditLimit", f"{Decimal(cust['credit_limit']):.2f}"),
            el("paymentTermsDays", cust["payment_terms_days"])]


def quote_discount(call: Call) -> list:
    account = call.text("customerAccount", ACCOUNT_LIMIT, required=True)
    cust = customer(account)
    subtotal = decimal(call.body, "subtotal", call.ns, high=10_000_000)
    quantity = integer(call.body, "quantity", call.ns, low=1, high=1_000_000)
    formula = call.text("formula", 500, required=True)
    quote = {"subtotal": subtotal, "quantity": quantity, "customer": _rating_customer(cust)}
    res = workers.call("api.soap.rating", {"formula": formula, "quote": quote},
                       inputs={"customerAccount": account, "subtotal": str(subtotal), "quantity": str(quantity),
                               "formula": formula},
                       actor=call.actor, request_ref=cust["account_number"])
    result = result_of(res)
    value = result.get("value")
    shown = ("true" if value else "false") if isinstance(value, bool) else str(value)
    return [el("customerAccount", cust["account_number"]), el("discount", shown),
            el("numeric", bool(result.get("numeric"))), el("currency", "GBP")]


RATING_SERVICE = Service(
    name="RatingService", namespace=RATING, body_policy=rating_policy,
    doc="NexaFlow RatingService 1.7: customer ratings and deal-desk discount formulas for quoting tools and "
        "distributor portals. SOAP 1.1. Authenticate with your NexaFlow API key in the X-API-Key HTTP header. "
        "Requests pass the platform's request policy before they reach the rating engine.",
    operations=[
        Operation("GetCustomerRating", customer_rating, "The rating data discount formulas can use for a customer.",
                  inputs=(Field("customerAccount"),),
                  outputs=(Field("customerAccount"), Field("name"), Field("segment"), Field("region"),
                           Field("customerYears", "xsd:int"), Field("creditLimit", "xsd:decimal"),
                           Field("paymentTermsDays", "xsd:int")),
                  permission="pricing.view"),
        Operation("QuoteDiscount", quote_discount,
                  "Evaluates a discount formula for a quote. Formulas use subtotal, quantity, customer.segment, "
                  "customer.region and customer.years, arithmetic, comparisons, x if condition else y, and min, "
                  "max, round and abs. Example: subtotal * 0.05 if customer.segment == 'Gold' else 0",
                  inputs=(Field("customerAccount"), Field("subtotal", "xsd:decimal"), Field("quantity", "xsd:int"),
                          Field("formula", doc="Discount formula, at most 500 characters.")),
                  outputs=(Field("customerAccount"), Field("discount", doc="The formula's value."),
                           Field("numeric", "xsd:boolean"), Field("currency")),
                  permission="pricing.view"),
    ],
)


# ============================================================================ ContractService
CONTRACTS = "urn:nexaflow:contracts"
CLAUSES = {"payment-terms": ("7", "Payment terms"), "limitation-of-liability": ("12", "Limitation of liability"),
           "confidentiality": ("14", "Confidentiality"), "data-protection": ("15", "Data protection")}


def list_clauses(call: Call) -> list:
    return [el("clause", [el("key", key), el("number", number), el("title", title)])
            for key, (number, title) in CLAUSES.items()]


def render_clause(call: Call) -> list:
    key = call.text("clauseKey", 60, required=True).strip()
    if key not in CLAUSES:
        raise not_found("Unknown clause. ListClauses returns the clause library.", "clauseKey")
    account = call.text("customerAccount", ACCOUNT_LIMIT, required=True)
    cust = customer(account)
    o = samples.org()
    contract_number = f"MSA-{cust['account_number'][4:]}-26"
    params = {
        "clause": key, "signatory": call.username,
        "customer": samples.plain(cust, ("name", "account_number", "address_line1", "city", "postcode")),
        "contract": {"number": contract_number, "start_date": display_date(date.today() + timedelta(days=14)),
                     "term_months": 24, "value": f"{float(cust['credit_limit']) * 2.4:,.2f}", "currency": "GBP",
                     "payment_days": cust["payment_terms_days"]},
        "org": {"name": o["name"], "legal_name": o["legal_name"], "address": o["address"]},
        "generated_on": display_date(date.today()),
    }
    res = workers.call("api.soap.clause", params,
                       inputs={"username": call.username, "clauseKey": key, "customerAccount": account},
                       actor=call.actor, request_ref=contract_number)
    result = result_of(res)
    return [el("clauseKey", key), el("title", result.get("title", CLAUSES[key][1])),
            el("contractNumber", contract_number), el("html", result.get("html", ""))]


CONTRACT_POLICY = f"""  <wsp:Policy wsu:Id="UsernameTokenPolicy">
    <sp:SupportingTokens>
      <wsp:Policy>
        <sp:UsernameToken sp:IncludeToken="http://docs.oasis-open.org/ws-sx/ws-securitypolicy/200702/IncludeToken/AlwaysToRecipient">
          <wsp:Policy><sp:WssUsernameToken10/></wsp:Policy>
        </sp:UsernameToken>
      </wsp:Policy>
    </sp:SupportingTokens>
  </wsp:Policy>
"""

CONTRACT_SERVICE = Service(
    name="ContractService", namespace=CONTRACTS, auth="wsse", policy=CONTRACT_POLICY,
    doc="NexaFlow ContractService 1.3: the clause library for contract-assembly tools. SOAP 1.1. Every request "
        "carries a WS-Security header (OASIS WSS 1.0) with a UsernameToken: Password (PasswordText) is your NexaFlow "
        "API key; Username is the name of the person preparing the draft, printed in the clause's signature block. "
        "The X-API-Key header is not used by this service.",
    operations=[
        Operation("ListClauses", list_clauses, "The clause library.",
                  outputs=(Field("clause", "tns:ClauseSummary", min=0, max="unbounded"),),
                  permission="layouts.edit"),
        Operation("RenderClause", render_clause,
                  "A clause of the library filled in for a customer's master services agreement, as a draft for "
                  "review.",
                  inputs=(Field("clauseKey", doc="Clause key from ListClauses, for example payment-terms."),
                          Field("customerAccount")),
                  outputs=(Field("clauseKey"), Field("title"), Field("contractNumber"), Field("html")),
                  permission="layouts.edit"),
    ],
    types="""      <xsd:complexType name="ClauseSummary">
        <xsd:sequence>
          <xsd:element name="key" type="xsd:string"/>
          <xsd:element name="number" type="xsd:string"/>
          <xsd:element name="title" type="xsd:string"/>
        </xsd:sequence>
      </xsd:complexType>
""",
)


# ============================================================================ AutomationService
AUTOMATION = "urn:nexaflow:automation"
EVENTS = {"invoice.paid": "An invoice was paid in full.",
          "invoice.overdue": "An invoice passed its due date unpaid.",
          "purchase_request.approved": "A purchase request received its final approval."}
STEP_KINDS = ("map", "set", "pick", "script")
MAX_STEPS = 20
MAX_FIELDS = 50


def list_events(call: Call) -> list:
    return [el("event", [el("name", name), el("description", description)]) for name, description in EVENTS.items()]


def _steps(call: Call) -> list[dict]:
    holder = child(call.body, "steps", call.ns)
    items = children(holder, "step", call.ns) if holder is not None else []
    if not items:
        raise SoapFault("Client", "<steps> must contain at least one <step>.", detail_code("missing_value", field="steps"))
    if len(items) > MAX_STEPS:
        raise SoapFault("Client", f"<steps> holds at most {MAX_STEPS} steps.", detail_code("invalid_value", field="steps"))
    steps = []
    for n, item in enumerate(items, 1):
        kind = (item.get("kind") or "").strip()
        if kind not in STEP_KINDS:
            raise SoapFault("Client", f"Step {n}: the kind attribute must be one of {', '.join(STEP_KINDS)}.",
                            detail_code("invalid_value", field="step/@kind"))
        step: dict = {"kind": kind}
        if kind == "script":
            step["source"] = text(item, "source", call.ns, 8_000, required=True)
        else:
            fields = children(item, "field", call.ns)
            if len(fields) > MAX_FIELDS:
                raise SoapFault("Client", f"Step {n}: at most {MAX_FIELDS} fields.",
                                detail_code("invalid_value", field="field"))
            step["fields"] = [{k: v for k, v in (("name", f.get("name")), ("from", f.get("from")), ("to", f.get("to")),
                                                 ("value", element_text(f, "field") if kind == "set" else None))
                               if v is not None} for f in fields]
        steps.append(step)
    return steps


def run_transforms(call: Call) -> list:
    event = call.text("event", 64, required=True).strip()
    if event not in EVENTS:
        raise SoapFault("Client", f"Unknown event. Use {', '.join(EVENTS)}.", detail_code("invalid_value", field="event"))
    steps = _steps(call)
    res = workers.call("api.soap.transform", {"event": event, "record": v2._event_payload(event), "steps": steps},
                       inputs={"event": event, "steps": json.dumps(steps)}, actor=call.actor, request_ref=event)
    result = result_of(res)
    record = result.get("record") if isinstance(result.get("record"), dict) else {}
    fields = [el("field", "" if v is None else (("true" if v else "false") if isinstance(v, bool) else v), name=k)
              for k, v in record.items()]
    return [el("event", event), el("record", fields), el("stepsApplied", int(result.get("steps_applied") or 0))]


AUTOMATION_SERVICE = Service(
    name="AutomationService", namespace=AUTOMATION,
    doc="NexaFlow AutomationService 2.1: event records and transform pipelines for integrations that forward "
        "NexaFlow events to their own systems. SOAP 1.1. Authenticate with your NexaFlow API key in the X-API-Key "
        "HTTP header.",
    operations=[
        Operation("ListEvents", list_events, "Events an integration can subscribe to.",
                  outputs=(Field("event", "tns:EventSummary", min=0, max="unbounded"),),
                  permission="automation.view"),
        Operation("RunTransforms", run_transforms,
                  "Applies a pipeline of transform steps to the latest record of an event and returns the result, "
                  "exactly as it would be forwarded. Nothing is sent.",
                  inputs=(Field("event", "tns:EventName"), Field("steps", "tns:TransformStepList")),
                  outputs=(Field("event"), Field("record", "tns:RecordFieldList"), Field("stepsApplied", "xsd:int")),
                  permission="automation.edit"),
    ],
    types="""      <xsd:simpleType name="EventName">
        <xsd:restriction base="xsd:string">
          <xsd:enumeration value="invoice.paid"/>
          <xsd:enumeration value="invoice.overdue"/>
          <xsd:enumeration value="purchase_request.approved"/>
        </xsd:restriction>
      </xsd:simpleType>
      <xsd:complexType name="EventSummary">
        <xsd:sequence>
          <xsd:element name="name" type="tns:EventName"/>
          <xsd:element name="description" type="xsd:string"/>
        </xsd:sequence>
      </xsd:complexType>
      <xsd:complexType name="TransformStepList">
        <xsd:sequence>
          <xsd:element name="step" type="tns:TransformStep" maxOccurs="20"/>
        </xsd:sequence>
      </xsd:complexType>
      <xsd:complexType name="TransformStep">
        <xsd:annotation>
          <xsd:documentation>One step of the pipeline. map renames fields (field from= to=), set adds a constant
            value (field name= with the value as text), pick keeps only the listed fields (field name=). script steps
            (pipelines created before 2.0) compute the record with an expression in source: record and event are
            available and the expression returns the new record object.</xsd:documentation>
        </xsd:annotation>
        <xsd:sequence>
          <xsd:element name="field" type="tns:StepField" minOccurs="0" maxOccurs="50"/>
          <xsd:element name="source" type="xsd:string" minOccurs="0"/>
        </xsd:sequence>
        <xsd:attribute name="kind" type="tns:StepKind" use="required"/>
      </xsd:complexType>
      <xsd:simpleType name="StepKind">
        <xsd:restriction base="xsd:string">
          <xsd:enumeration value="map"/>
          <xsd:enumeration value="set"/>
          <xsd:enumeration value="pick"/>
          <xsd:enumeration value="script"/>
        </xsd:restriction>
      </xsd:simpleType>
      <xsd:complexType name="StepField">
        <xsd:simpleContent>
          <xsd:extension base="xsd:string">
            <xsd:attribute name="name" type="xsd:string"/>
            <xsd:attribute name="from" type="xsd:string"/>
            <xsd:attribute name="to" type="xsd:string"/>
          </xsd:extension>
        </xsd:simpleContent>
      </xsd:complexType>
      <xsd:complexType name="RecordFieldList">
        <xsd:sequence>
          <xsd:element name="field" type="tns:RecordField" minOccurs="0" maxOccurs="unbounded"/>
        </xsd:sequence>
      </xsd:complexType>
      <xsd:complexType name="RecordField">
        <xsd:simpleContent>
          <xsd:extension base="xsd:string">
            <xsd:attribute name="name" type="xsd:string" use="required"/>
          </xsd:extension>
        </xsd:simpleContent>
      </xsd:complexType>
""",
)


SERVICES = {s.name: s for s in (DOCUMENT_SERVICE, TEMPLATE_SERVICE, REPORT_SERVICE, RATING_SERVICE, CONTRACT_SERVICE,
                                AUTOMATION_SERVICE)}
