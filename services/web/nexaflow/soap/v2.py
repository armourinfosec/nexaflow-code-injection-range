"""Version 2 of the document, report, template and rating services (/soap/v2/<Service>).

The version 2 addresses sit behind the platform's XML firewall (see firewall.py): each service has its own rule
set, applied before the request reaches the service. Handlers only read the request elements, load NexaFlow
records and call the service that owns the feature.
"""
from __future__ import annotations

import secrets
from datetime import date, datetime, timezone

from .. import db, samples, workers
from .envelope import SOAP11, SoapFault, detail_code, el, integer, decimal
from .firewall import BodyRules, MessageRules
from .services import (ACCOUNT_LIMIT, SERVICES, Call, contact_name, customer, customer_rating, display_date,
                       list_documents, list_reports, not_found, result_of, _rating_customer)
from .wsdl import Field, Operation, Service

MTOM_POLICY_NS = "http://schemas.xmlsoap.org/ws/2004/09/policy/optimizedmimeserialization"


# ============================================================================ DocumentService v2
DOCUMENTS_V2 = "urn:nexaflow:documents:v2"
NOTE_LIMIT = 4_000


def render_cover_note(call: Call) -> list:
    account = call.text("customerAccount", ACCOUNT_LIMIT, required=True)
    cust = customer(account)
    subject = call.text("subject", 200, required=True)
    note = call.text("note", NOTE_LIMIT, required=True)
    today = date.today()
    reference = f"{cust['account_number']}/C{today:%y%m%d}"
    sender = samples.sender(call.user)
    params = {
        "subject": subject, "note": note,
        "letter": {"date": display_date(today), "reference": reference},
        "customer": {**samples.plain(cust, ("name", "address_line1", "city", "postcode", "country")),
                     "contact_name": contact_name(cust["id"])},
        "sender": {k: sender[k] for k in ("full_name", "title", "company", "email")},
        "org": samples.org(),
    }
    res = workers.call("cover_note.render", params,
                       inputs={"customerAccount": account, "subject": subject, "note": note},
                       actor=call.actor, request_ref=reference)
    result = result_of(res)
    return [el("reference", reference), el("coverNoteHtml", result.get("html", ""))]


DOCUMENT_POLICY = """  <wsp:Policy wsu:Id="DocumentServiceBindingPolicy">
    <wsoma:OptimizedMimeSerialization wsp:Optional="true"/>
  </wsp:Policy>
"""

DOCUMENT_SERVICE_V2 = Service(
    name="DocumentService", namespace=DOCUMENTS_V2, path="v2/DocumentService", mtom=True,
    policy=DOCUMENT_POLICY, binding_policy="DocumentServiceBindingPolicy", namespaces=(("wsoma", MTOM_POLICY_NS),),
    firewall=MessageRules("DS", max_bytes=4_096, max_length=NOTE_LIMIT,
                          substrings=(("DS-1101", "{{"), ("DS-1102", "{%"))),
    doc="NexaFlow DocumentService 4.0: customer documents and cover notes for CRM and mailroom integrations. SOAP 1.1. "
        "Authenticate with your NexaFlow API key in the X-API-Key HTTP header. Messages pass the XML gateway: at most "
        "4 KB, and no template markup in any value.",
    types="""      <xsd:complexType name="DocumentSummary">
        <xsd:sequence>
          <xsd:element name="id" type="xsd:int"/>
          <xsd:element name="title" type="xsd:string"/>
          <xsd:element name="status" type="xsd:string"/>
          <xsd:element name="layout" type="xsd:string"/>
          <xsd:element name="updatedAt" type="xsd:dateTime"/>
        </xsd:sequence>
      </xsd:complexType>
""",
    operations=[
        Operation("ListDocuments", list_documents, "Documents on file for a customer account, newest first.",
                  inputs=(Field("customerAccount", doc="Customer account number, for example KRD-10053."),),
                  outputs=(Field("document", "tns:DocumentSummary", min=0, max="unbounded"),),
                  bindings=(SOAP11,), permission="documents.view"),
        Operation("RenderCoverNote", render_cover_note,
                  "Prints a cover note for a mailing to a customer on the company letterhead and returns it as HTML. "
                  "The sender is the account the API key belongs to.",
                  inputs=(Field("customerAccount", doc="Customer account number."),
                          Field("subject", doc="Subject line of the cover note."),
                          Field("note", doc="The note. Separate paragraphs with a blank line.")),
                  outputs=(Field("reference"), Field("coverNoteHtml", doc="The cover note (HTML).")),
                  bindings=(SOAP11,), permission="documents.view"),
    ],
)


# ============================================================================ ReportService v2
REPORTS_V2 = "urn:nexaflow:reports:v2"


def render_footer(call: Call) -> list:
    report_id = integer(call.body, "reportId", call.ns, low=1)
    now = datetime.now(timezone.utc)
    period = call.text("period", 60).strip() or now.strftime("%B %Y")
    footer = call.text("footer", 1_000, required=True)
    report = db.query("SELECT d.*, u.full_name AS owner FROM report_definitions d LEFT JOIN users u ON u.id = d.owner_id "
                      "WHERE d.id = %s", (report_id,), one=True)
    if report is None:
        raise not_found("Unknown report.", "reportId")
    row_count = db.scalar("SELECT row_count FROM report_runs WHERE report_id = %s AND status = 'completed' "
                          "ORDER BY started_at DESC LIMIT 1", (report_id,)) or 0
    meta = {"id": str(report["id"]), "title": report["name"], "dataset": report["dataset"], "period": period,
            "row_count": str(row_count), "generated_at": now.strftime("%d %b %Y %H:%M"),
            "owner": report["owner"] or call.user["full_name"]}
    res = workers.call("report_footer.render", {"footer": footer, "report": meta},
                       inputs={"reportId": str(report_id), "period": period, "footer": footer}, actor=call.actor,
                       request_ref=f"report-{report_id}")
    result = result_of(res)
    return [el("reportId", report_id), el("title", report["name"]), el("footerHtml", result.get("footer_html", ""))]


REPORT_SERVICE_V2 = Service(
    name="ReportService", namespace=REPORTS_V2, path="v2/ReportService",
    body_policy=BodyRules("RF", max_bytes=2_048, substrings=(("RF-2101", "{{"), ("RF-2102", "org"),
                                                             ("RF-2103", "credentials"), ("RF-2104", "api_key"))),
    doc="NexaFlow ReportService 3.0: saved reports and their page footers for board-pack and BI integrations. SOAP 1.1. "
        "Authenticate with your NexaFlow API key in the X-API-Key HTTP header. Requests pass the XML gateway: at most "
        "2 KB, and no template syntax or organisation settings in the message text.",
    types="""      <xsd:complexType name="ReportSummary">
        <xsd:sequence>
          <xsd:element name="id" type="xsd:int"/>
          <xsd:element name="name" type="xsd:string"/>
          <xsd:element name="dataset" type="xsd:string"/>
          <xsd:element name="layout" type="xsd:string"/>
        </xsd:sequence>
      </xsd:complexType>
""",
    operations=[
        Operation("ListReports", list_reports, "Saved reports and their layouts.",
                  outputs=(Field("report", "tns:ReportSummary", min=0, max="unbounded"),),
                  bindings=(SOAP11,), permission="reports.view"),
        Operation("RenderFooter", render_footer,
                  "The page footer of a saved report, rendered for one run. Footers use merge tags in single braces: "
                  "{report.title}, {report.period}, {report.row_count}, {report.dataset}, {report.owner} and "
                  "{report.generated_at}. Example: {report.title} · {report.period} · Confidential",
                  inputs=(Field("reportId", "xsd:int"), Field("period", min=0, doc="Default: the current month."),
                          Field("footer", doc="Footer text with merge tags, at most 1,000 characters.")),
                  outputs=(Field("reportId", "xsd:int"), Field("title"), Field("footerHtml")),
                  bindings=(SOAP11,), permission="reports.view"),
    ],
)


# ============================================================================ TemplateService v2
TEMPLATES_V2 = "urn:nexaflow:templates:v2"
DIGEST_LIMIT = 300


def digest_schedule(call: Call) -> list:
    pending = db.scalar("SELECT COUNT(*) FROM purchase_requests WHERE status = 'pending'") or 0
    return [el("frequency", "daily"), el("sendAt", "07:30"), el("timezone", "Europe/London"),
            el("recipients", "approvers"), el("pendingRequests", int(pending))]


def queue_digest(call: Call) -> list:
    subject = call.text("subject", DIGEST_LIMIT, required=True)
    body = call.text("body", DIGEST_LIMIT, required=True)
    rows = db.query("SELECT * FROM purchase_requests WHERE status = 'pending' ORDER BY created_at DESC, id LIMIT 5")
    workflow = db.query("SELECT name FROM workflows WHERE key = 'purchase-approval'", one=True) or {"name": "Purchase approval"}
    sample = {"approvals": [samples.request_sample(r) for r in rows],
              "approver": {"full_name": call.user["full_name"], "email": call.user["email"]},
              "workflow": {"name": workflow["name"]}}
    reference = f"DG-{date.today():%y%m%d}-{secrets.token_hex(3).upper()}"
    # The digest is rendered before it is queued; the caller only learns that it was accepted.
    workers.call("digest.queue", {"subject": subject, "body": body, "sample": sample},
                 inputs={"subject": subject, "body": body}, actor=call.actor, request_ref=reference)
    return [el("accepted", True), el("reference", reference)]


TEMPLATE_SERVICE_V2 = Service(
    name="TemplateService", namespace=TEMPLATES_V2, path="v2/TemplateService",
    firewall=MessageRules("TS", max_bytes=8_192, max_length=DIGEST_LIMIT,
                          substrings=(("TS-3101", "password"), ("TS-3102", "mail_relay"), ("TS-3103", "["))),
    doc="NexaFlow TemplateService 3.0: the approvals digest, the daily e-mail that lists the purchase requests waiting "
        "for each approver. SOAP 1.1. Authenticate with your NexaFlow API key in the X-API-Key HTTP header. Messages "
        "pass the XML gateway: values of at most 300 characters, no credentials and no index expressions.",
    operations=[
        Operation("GetDigestSchedule", digest_schedule, "When the approvals digest is sent, and to whom.",
                  outputs=(Field("frequency"), Field("sendAt"), Field("timezone"), Field("recipients"),
                           Field("pendingRequests", "xsd:int")),
                  bindings=(SOAP11,), permission="workflows.view"),
        Operation("QueueDigest", queue_digest,
                  "Queues the approvals digest with your subject and body for the next send window. The digest is "
                  "rendered when it is queued; the answer only confirms that it was accepted. Templates use the "
                  "workflow notification syntax, for example {{ approvals|length }} requests are waiting. Variables: "
                  "approvals (a list; each with number, amount, currency, department, requester, vendor), "
                  "approver.full_name, approver.email, workflow.name, tenant.name and tenant.support_email.",
                  inputs=(Field("subject", doc="Subject, at most 300 characters."),
                          Field("body", doc="Body, at most 300 characters.")),
                  outputs=(Field("accepted", "xsd:boolean"), Field("reference")),
                  bindings=(SOAP11,), permission="workflows.edit"),
    ],
)


# ============================================================================ RatingService v2
RATING_V2 = "urn:nexaflow:rating:v2"
FORMULA_LIMIT = 400


def quote_discount_v2(call: Call) -> list:
    account = call.text("customerAccount", ACCOUNT_LIMIT, required=True)
    cust = customer(account)
    subtotal = decimal(call.body, "subtotal", call.ns, high=10_000_000)
    quantity = integer(call.body, "quantity", call.ns, low=1, high=1_000_000)
    formula = call.text("formula", FORMULA_LIMIT, required=True)
    quote = {"subtotal": subtotal, "quantity": quantity, "customer": _rating_customer(cust)}
    res = workers.call("rating.quote_v2", {"formula": formula, "quote": quote},
                       inputs={"customerAccount": account, "subtotal": str(subtotal), "quantity": str(quantity),
                               "formula": formula},
                       actor=call.actor, request_ref=cust["account_number"])
    result = result_of(res)
    value = result.get("value")
    shown = ("true" if value else "false") if isinstance(value, bool) else str(value)
    return [el("customerAccount", cust["account_number"]), el("discount", shown),
            el("numeric", bool(result.get("numeric"))), el("currency", "GBP")]


RATING_FIREWALL = MessageRules(
    "RT2", max_bytes=8_192, max_length=FORMULA_LIMIT, normalise=False,
    substrings=tuple((f"RT2-{4101 + n}", word) for n, word in enumerate(
        ("__", "import", "open", "eval", "exec", "getattr", "subclasses", "globals", "builtins"))))

RATING_SERVICE_V2 = Service(
    name="RatingService", namespace=RATING_V2, path="v2/RatingService", firewall=RATING_FIREWALL,
    doc="NexaFlow RatingService 2.0: customer ratings and deal-desk discount formulas for quoting tools and "
        "distributor portals. SOAP 1.1. Authenticate with your NexaFlow API key in the X-API-Key HTTP header. "
        "Messages pass the XML gateway, which refuses values that look like code: at most 400 characters.",
    operations=[
        Operation("GetCustomerRating", customer_rating, "The rating data discount formulas can use for a customer.",
                  inputs=(Field("customerAccount"),),
                  outputs=(Field("customerAccount"), Field("name"), Field("segment"), Field("region"),
                           Field("customerYears", "xsd:int"), Field("creditLimit", "xsd:decimal"),
                           Field("paymentTermsDays", "xsd:int")),
                  bindings=(SOAP11,), permission="pricing.view"),
        Operation("QuoteDiscountV2", quote_discount_v2,
                  "Evaluates a discount formula for a quote. Formulas use subtotal, quantity, customer.segment, "
                  "customer.region and customer.years, arithmetic, comparisons, x if condition else y, and min, "
                  "max, round and abs. Example: subtotal * 0.05 if customer.segment == 'Gold' else 0",
                  inputs=(Field("customerAccount"), Field("subtotal", "xsd:decimal"), Field("quantity", "xsd:int"),
                          Field("formula", doc="Discount formula, at most 400 characters.")),
                  outputs=(Field("customerAccount"), Field("discount", doc="The formula's value."),
                           Field("numeric", "xsd:boolean"), Field("currency")),
                  bindings=(SOAP11,), permission="pricing.view"),
    ],
)


V2_SERVICES = (DOCUMENT_SERVICE_V2, REPORT_SERVICE_V2, TEMPLATE_SERVICE_V2, RATING_SERVICE_V2)
SERVICES.update({s.address: s for s in V2_SERVICES})
