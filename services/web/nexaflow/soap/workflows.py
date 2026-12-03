"""Approval, contract-office, rate-card and trigger operations of the SOAP integration services.

ApprovalService (/soap/ApprovalService) is new. The other operations extend ContractService, RatingService and
AutomationService. Countersigned contract layouts, partner rate cards and partner triggers are kept by the
service that owns them (the contract, rating and trigger services); these handlers only read the request
elements and NexaFlow records and call that service.
"""
from __future__ import annotations

import re
from datetime import date, timedelta

from .. import db, samples, workers
from ..api import v2
from .envelope import SOAP11, SoapFault, detail_code, el, integer, decimal
from .services import (ACCOUNT_LIMIT, AUTOMATION_SERVICE, CONTRACT_SERVICE, EVENTS, RATING_SERVICE, SERVICES, Call,
                       customer, display_date, not_found, result_of, _rating_customer)
from .wsdl import Field, Operation, Service

LAYOUT_ID = re.compile(r"^cl_[0-9a-f]{8}$")
RATE_CARD_ID = re.compile(r"^rc_[0-9a-f]{8}$")
TRIGGER_ID = re.compile(r"^trg_[0-9a-f]{8}$")
PARTNER_CODE = re.compile(r"^[A-Z0-9-]{3,20}$")


def _id(call: Call, name: str, pattern: re.Pattern, message: str) -> str:
    value = call.text(name, 40, required=True).strip()
    if not pattern.match(value):
        raise not_found(message, name)
    return value


# ============================================================================ ContractService: contracts office
OFFICE = {"name": "Kestrel Ridge Contracts Office", "location": "Leeds", "approvalLimit": "250000.00",
          "currency": "GBP", "countersignedBy": "Head of Commercial"}


def _contract(cust: dict) -> dict:
    return {"number": f"MSA-{cust['account_number'][4:]}-26", "start_date": display_date(date.today() + timedelta(days=14)),
            "term_months": 24, "value": f"{float(cust['credit_limit']) * 2.4:,.2f}", "currency": "GBP",
            "payment_days": cust["payment_terms_days"]}


def contracts_office(call: Call) -> list:
    return [el("office", [el("name", OFFICE["name"]), el("location", OFFICE["location"]),
                          el("approvalLimit", OFFICE["approvalLimit"]), el("currency", OFFICE["currency"]),
                          el("countersignedBy", OFFICE["countersignedBy"]), el("countersignKey", "********")])]


def check_approval_condition(call: Call) -> list:
    account = call.text("customerAccount", ACCOUNT_LIMIT, required=True)
    cust = customer(account)
    condition = call.text("condition", 500, required=True)
    contract = _contract(cust)
    approval = {
        "contract": {"number": contract["number"], "value": round(float(cust["credit_limit"]) * 2.4, 2),
                     "termMonths": contract["term_months"], "currency": "GBP",
                     "paymentDays": int(cust["payment_terms_days"]), "startDate": contract["start_date"]},
        "customer": {"name": cust["name"], "accountNumber": cust["account_number"], "segment": cust["segment"]},
        "requestedBy": call.username,
    }
    res = workers.call("contract.approval_check", {"condition": condition, "approval": approval},
                       inputs={"customerAccount": account, "condition": condition}, actor=call.actor,
                       request_ref=contract["number"])
    if res.status == "error":
        raise SoapFault("Client", res.message, detail_code("invalid_condition"))
    result = result_of(res)
    return [el("contractNumber", contract["number"]), el("approved", bool(result.get("approved")))]


def render_countersigned(call: Call) -> list:
    layout = _id(call, "layoutId", LAYOUT_ID, "Unknown contract layout.")
    account = call.text("customerAccount", ACCOUNT_LIMIT, required=True)
    cust = customer(account)
    o = samples.org()
    contract = _contract(cust)
    params = {"id": layout, "signatory": call.username,
              "customer": samples.plain(cust, ("name", "account_number", "address_line1", "city", "postcode")),
              "contract": contract, "org": {"name": o["name"], "legal_name": o["legal_name"], "address": o["address"]},
              "generated_on": display_date(date.today())}
    res = workers.call("contract.render_countersigned", params,
                       inputs={"layoutId": layout, "customerAccount": account, "username": call.username},
                       actor=call.actor, request_ref=layout)
    result = result_of(res)
    return [el("layoutId", layout), el("name", result.get("name", "")),
            el("countersigned", bool(result.get("countersigned"))), el("contractNumber", contract["number"]),
            el("html", result.get("html", ""))]


CONTRACT_SERVICE.operations.extend([
    Operation("GetContractsOffice", contracts_office,
              "The contracts office that approves and countersigns agreements, with its approval policy.",
              outputs=(Field("office", "tns:ContractsOffice"),), permission="layouts.edit"),
    Operation("CheckApprovalCondition", check_approval_condition,
              "Checks an approval condition against a draft master services agreement for a customer, before the "
              "condition is added to the contracts office's approval policy. The condition is an expression over "
              "the approval request: contract.value, contract.termMonths, contract.paymentDays, contract.currency, "
              "customer.segment, customer.name, requestedBy and office (the contracts office as GetContractsOffice "
              "returns it). Example: contract.value > office.approvalLimit or contract.termMonths > 36",
              inputs=(Field("customerAccount"), Field("condition", doc="Approval condition, at most 500 characters.")),
              outputs=(Field("contractNumber"), Field("approved", "xsd:boolean")), permission="layouts.edit"),
    Operation("RenderCountersigned", render_countersigned,
              "Prints a customer's agreement with a contract layout of the contract service. Layouts countersigned "
              "by the contracts office are printed as approved.",
              inputs=(Field("layoutId", doc="Contract layout id, for example cl_4f2a9c10."), Field("customerAccount")),
              outputs=(Field("layoutId"), Field("name"), Field("countersigned", "xsd:boolean"),
                       Field("contractNumber"), Field("html")),
              permission="layouts.edit"),
])
CONTRACT_SERVICE.types += """      <xsd:complexType name="ContractsOffice">
        <xsd:sequence>
          <xsd:element name="name" type="xsd:string"/>
          <xsd:element name="location" type="xsd:string"/>
          <xsd:element name="approvalLimit" type="xsd:decimal"/>
          <xsd:element name="currency" type="xsd:string"/>
          <xsd:element name="countersignedBy" type="xsd:string"/>
          <xsd:element name="countersignKey" type="xsd:string"/>
        </xsd:sequence>
      </xsd:complexType>
"""


# ============================================================================ RatingService: partner rate cards
def validate_rate_card(call: Call) -> list:
    partner = call.text("partnerCode", 20, required=True).strip().upper()
    if not PARTNER_CODE.match(partner):
        raise not_found("Unknown partner.", "partnerCode")
    name = call.text("name", 120).strip() or "Rate card"
    tier = call.text("tier", 40).strip() or "Standard"
    description = call.text("description", 1_000, required=True)
    res = workers.call("rate_card.validate", {"description": description, "partner": partner,
                                              "card": {"name": name, "tier": tier, "currency": "GBP"}},
                       inputs={"partnerCode": partner, "name": name, "tier": tier, "description": description},
                       actor=call.actor, request_ref=partner)
    if res.status == "error":
        raise SoapFault("Client", res.message, detail_code("invalid_rate_card"))
    result_of(res)
    return [el("partnerCode", partner), el("valid", True)]


def quote_with_rate_card(call: Call) -> list:
    card = _id(call, "rateCardId", RATE_CARD_ID, "Unknown rate card.")
    account = call.text("customerAccount", ACCOUNT_LIMIT, required=True)
    cust = customer(account)
    subtotal = decimal(call.body, "subtotal", call.ns, high=10_000_000)
    quantity = integer(call.body, "quantity", call.ns, low=1, high=1_000_000)
    quote = {"subtotal": subtotal, "quantity": quantity, "customer": _rating_customer(cust)}
    res = workers.call("rate_card.quote", {"id": card, "quote": quote},
                       inputs={"rateCardId": card, "customerAccount": account, "subtotal": str(subtotal),
                               "quantity": str(quantity)},
                       actor=call.actor, request_ref=card)
    result = result_of(res)
    value = result.get("value")
    shown = ("true" if value else "false") if isinstance(value, bool) else str(value)
    return [el("rateCardId", card), el("tier", result.get("tier", "")), el("discount", shown),
            el("numeric", bool(result.get("numeric"))), el("currency", "GBP")]


RATING_SERVICE.operations.extend([
    Operation("ValidateRateCard", validate_rate_card,
              "Checks a partner rate card's description before the card is imported. Descriptions are shown to the "
              "partner's resellers and use the price list template syntax, for example {{ partner.name }} "
              "{{ card.tier }} prices. Answers valid=true, or a fault when the description cannot be rendered.",
              inputs=(Field("partnerCode", doc="Partner code, for example KRP-NORD."),
                      Field("name", min=0), Field("tier", min=0),
                      Field("description", doc="Description, at most 1,000 characters.")),
              outputs=(Field("partnerCode"), Field("valid", "xsd:boolean")), permission="pricing.view"),
    Operation("QuoteWithRateCard", quote_with_rate_card,
              "Quotes a discount with an imported partner rate card: the card's tier for the quantity, and its "
              "discount formula's value for the quote.",
              inputs=(Field("rateCardId", doc="Rate card id, for example rc_1c9e04ab."), Field("customerAccount"),
                      Field("subtotal", "xsd:decimal"), Field("quantity", "xsd:int")),
              outputs=(Field("rateCardId"), Field("tier"), Field("discount"), Field("numeric", "xsd:boolean"),
                       Field("currency")),
              permission="pricing.view"),
])


# ============================================================================ AutomationService: partner triggers
def _event(call: Call) -> str:
    event = call.text("event", 64, required=True).strip()
    if event not in EVENTS:
        raise SoapFault("Client", f"Unknown event. Use {', '.join(EVENTS)}.", detail_code("invalid_value", field="event"))
    return event


def describe_trigger(call: Call) -> list:
    event = _event(call)
    description = call.text("description", 1_000, required=True)
    res = workers.call("trigger.describe", {"event": event, "description": description,
                                            "record": v2._event_payload(event)},
                       inputs={"event": event, "description": description}, actor=call.actor, request_ref=event)
    result = result_of(res)
    return [el("event", event), el("text", result.get("text", ""))]


def fire_trigger(call: Call) -> list:
    trigger = _id(call, "triggerId", TRIGGER_ID, "Unknown trigger.")
    records = {event: v2._event_payload(event) for event in EVENTS}
    res = workers.call("trigger.fire", {"id": trigger, "records": records}, inputs={"triggerId": trigger},
                       actor=call.actor, request_ref=trigger)
    result = result_of(res)
    log = [el("entry", str(line)) for line in (result.get("log") or [])[:50]]
    actions = [el("action", str(action)) for action in (result.get("actions") or [])[:50]]
    value = result.get("result")
    return [el("triggerId", trigger), el("name", result.get("name", "")), el("event", result.get("event", "")),
            el("verified", bool(result.get("verified"))), el("log", log), el("actions", actions),
            el("result", "" if value is None else str(value))]


AUTOMATION_SERVICE.operations.extend([
    Operation("DescribeTrigger", describe_trigger,
              "Fills a partner trigger's description with the latest record of its event, as it is shown in the "
              "partner's activity feed. Descriptions use ${...} placeholders, for example "
              "Invoice ${record.invoice_number} paid by ${record.customer}.",
              inputs=(Field("event", "tns:EventName"), Field("description", doc="At most 1,000 characters.")),
              outputs=(Field("event"), Field("text")), permission="automation.view"),
    Operation("FireTrigger", fire_trigger,
              "Runs a registered partner trigger once with the latest record of its event and returns its log, "
              "its actions and its result. Nothing is sent.",
              inputs=(Field("triggerId", doc="Trigger id, for example trg_7d01e2aa."),),
              outputs=(Field("triggerId"), Field("name"), Field("event"), Field("verified", "xsd:boolean"),
                       Field("log", "tns:TriggerLog"), Field("actions", "tns:TriggerActions"), Field("result")),
              permission="automation.edit"),
])
AUTOMATION_SERVICE.types += """      <xsd:complexType name="TriggerLog">
        <xsd:sequence>
          <xsd:element name="entry" type="xsd:string" minOccurs="0" maxOccurs="unbounded"/>
        </xsd:sequence>
      </xsd:complexType>
      <xsd:complexType name="TriggerActions">
        <xsd:sequence>
          <xsd:element name="action" type="xsd:string" minOccurs="0" maxOccurs="unbounded"/>
        </xsd:sequence>
      </xsd:complexType>
"""


# ============================================================================ ApprovalService
APPROVALS = "urn:nexaflow:approvals"
BRIDGE_ACCOUNT = "approvals-bridge"


def _request(call: Call, *, pending_only: bool = False) -> dict:
    number = call.text("requestNumber", 40).strip()
    if number:
        row = db.query("SELECT * FROM purchase_requests WHERE request_number = %s", (number,), one=True)
        if row is None:
            raise not_found("Unknown purchase request.", "requestNumber")
        return row
    where = "WHERE status = 'pending' " if pending_only else ""
    row = db.query(f"SELECT * FROM purchase_requests {where}ORDER BY created_at DESC, id DESC LIMIT 1", one=True)
    if row is None:
        raise not_found("There is no purchase request to use.", "requestNumber")
    return row


def list_approvals(call: Call) -> list:
    rows = db.query("SELECT p.request_number, p.department, p.amount, p.currency, p.vendor, p.status, p.created_at, "
                    "u.full_name AS requester FROM purchase_requests p LEFT JOIN users u ON u.id = p.requester_id "
                    "WHERE p.status = 'pending' ORDER BY p.created_at DESC, p.id DESC LIMIT 50")
    return [el("approval", [el("requestNumber", r["request_number"]), el("department", r["department"]),
                            el("amount", f"{float(r['amount']):.2f}"), el("currency", r["currency"]),
                            el("vendor", r["vendor"] or ""), el("requester", r["requester"] or ""),
                            el("status", r["status"]), el("createdAt", v2._iso(r["created_at"]))]) for r in rows]


def preview_notice(call: Call) -> list:
    row = _request(call)
    template = call.text("template", 4_000, required=True)
    notice = {"request": samples.request_sample(row),
              "approver": {"full_name": call.user["full_name"], "email": call.user["email"]}, "channel": "email"}
    res = workers.call("approval.notice_preview", {"template": template, "notice": notice},
                       inputs={"requestNumber": row["request_number"], "template": template}, actor=call.actor,
                       request_ref=row["request_number"])
    result = result_of(res)
    return [el("requestNumber", row["request_number"]), el("html", result.get("html", ""))]


def evaluate_routing(call: Call) -> list:
    row = _request(call)
    condition = call.text("condition", 1_000, required=True)
    sample = samples.request_sample(row)
    request = {"number": row["request_number"], "amount": float(row["amount"]), "currency": row["currency"],
               "department": row["department"], "costCenter": row["cost_center"], "vendor": row["vendor"] or "",
               "category": row["category"], "requester": sample["requester"]}
    res = workers.call("approval.bridge_route", {"account": call.username, "password": call.user["account_secret"],
                                                 "condition": condition, "request": request},
                       inputs={"account": call.username, "requestNumber": row["request_number"],
                               "condition": condition},
                       actor=call.username, request_ref=row["request_number"])
    result = result_of(res)
    if not result.get("authenticated"):
        raise SoapFault("wsse:FailedAuthentication", "The security token could not be authenticated or authorized.")
    return [el("requestNumber", row["request_number"]), el("matched", bool(result.get("matched"))),
            el("result", str(result.get("value", "")))]


SERVICE_ACCOUNT_POLICY = """  <wsp:Policy wsu:Id="ServiceAccountPolicy">
    <sp:SupportingTokens>
      <wsp:Policy>
        <sp:UsernameToken sp:IncludeToken="http://docs.oasis-open.org/ws-sx/ws-securitypolicy/200702/IncludeToken/AlwaysToRecipient">
          <wsp:Policy><sp:WssUsernameToken10/></wsp:Policy>
        </sp:UsernameToken>
      </wsp:Policy>
    </sp:SupportingTokens>
  </wsp:Policy>
"""

APPROVAL_SERVICE = Service(
    name="ApprovalService", namespace=APPROVALS, auth="mixed", policy=SERVICE_ACCOUNT_POLICY,
    doc="NexaFlow ApprovalService 1.2: purchase approvals for ERP and procurement integrations. SOAP 1.1. "
        "Authenticate with your NexaFlow API key in the X-API-Key HTTP header. Operations whose binding references "
        "ServiceAccountPolicy are called by an integration's service account instead: a WS-Security header (OASIS "
        "WSS 1.0) with a UsernameToken whose Password (PasswordText) is the account's password.",
    operations=[
        Operation("ListApprovals", list_approvals, "Purchase requests waiting for approval, newest first.",
                  outputs=(Field("approval", "tns:ApprovalSummary", min=0, max="unbounded"),),
                  bindings=(SOAP11,), permission="approvals.view"),
        Operation("PreviewNotice", preview_notice,
                  "Previews an approval notice template with a purchase request. Notices use the document template "
                  "syntax, for example ${notice.request.number} for ${notice.request.amount} "
                  "${notice.request.currency}. Variables: notice.request (number, amount, currency, department, "
                  "cost_center, vendor, description, requester), notice.approver (full_name, email) and "
                  "notice.channel.",
                  inputs=(Field("requestNumber", min=0, doc="Default: the latest purchase request."),
                          Field("template", doc="Notice template, at most 4,000 characters.")),
                  outputs=(Field("requestNumber"), Field("html")), bindings=(SOAP11,), permission="workflows.edit"),
        Operation("EvaluateRouting", evaluate_routing,
                  "Evaluates a routing condition of the ERP approval bridge against a purchase request. Conditions "
                  "are expressions over the request: amount, currency, department, costCenter, vendor, category and "
                  "requester. Example: amount > 5000 and department == 'Operations'",
                  inputs=(Field("requestNumber", min=0, doc="Default: the latest purchase request."),
                          Field("condition", doc="Routing condition, at most 1,000 characters.")),
                  outputs=(Field("requestNumber"), Field("matched", "xsd:boolean"), Field("result")),
                  bindings=(SOAP11,), auth="account", policy="ServiceAccountPolicy"),
    ],
    types="""      <xsd:complexType name="ApprovalSummary">
        <xsd:sequence>
          <xsd:element name="requestNumber" type="xsd:string"/>
          <xsd:element name="department" type="xsd:string"/>
          <xsd:element name="amount" type="xsd:decimal"/>
          <xsd:element name="currency" type="xsd:string"/>
          <xsd:element name="vendor" type="xsd:string"/>
          <xsd:element name="requester" type="xsd:string"/>
          <xsd:element name="status" type="xsd:string"/>
          <xsd:element name="createdAt" type="xsd:dateTime"/>
        </xsd:sequence>
      </xsd:complexType>
""",
)

SERVICES[APPROVAL_SERVICE.name] = APPROVAL_SERVICE

__all__ = ["APPROVAL_SERVICE", "BRIDGE_ACCOUNT", "OFFICE", "EVENTS"]
