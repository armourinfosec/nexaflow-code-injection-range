"""The report builder API (/graphql) with the workspace's newer fields: document layout and email block previews,
help centre themes, dashboard captions and shared dashboards, automation guards and inbound event replays,
approval document checks, and the parts of the schema a connected helpdesk or a delegated approver sees.

The schema is the report builder schema (public.py) extended with the fields below. Two variants add more:
requests with a valid helpdesk integration token (X-Integration-Token) see the reply template fields the
helpdesk keeps in sync, and an account holding an approval delegation sees the legacy routing simulator.

Requests are screened before they run (check_document): the document designer's and the campaign editor's
request rules, and a cap on caption checks per query. Resolvers read NexaFlow records and call the service that
owns a feature (workers.call). Nothing here compiles or evaluates a template, formula, condition or script.
"""
from __future__ import annotations

import json
import re
import unicodedata
from datetime import date, timedelta

from flask import g
from graphql.language import FieldNode, StringValueNode, visit
from graphql.language.visitor import Visitor

from .. import db, samples, workers
from ..api import v2
from ..api.core import ApiError
from ..api.firewall import RuleSet, screen, values_of
from ..views import support as support_views
from . import public
from .common import ApiProblem, Context, RequestProblem, bad_input, not_found, plain, service_result, text

LAYOUT_LIMIT = 300
BLOCK_LIMIT = 4_000
THEME_PART_LIMIT = 4_096
CAPTION_CHECKS_PER_QUERY = 20

SDL = '''
extend type Query {
  """
  A document layout as the document designer previews it, filled with a customer's details. Merge fields are
  written in braces: {customer.name}, {customer.account_number}, {customer.contact_name}, {customer.city},
  {customer.country}, {document.title}, {document.reference}, {document.date}, {sender.full_name},
  {sender.title}, {sender.company}, {org.name} and {org.legal_name}.
  """
  layoutPreview(input: LayoutPreviewInput!): LayoutPreview!

  """
  A campaign email block (a reusable section of campaign emails) filled with a contact's details. Merge tags:
  {contact.first_name}, {contact.last_name}, {contact.company}, {contact.email}, {campaign.name},
  {campaign.offer_code}, {campaign.expires}, {sender.name}, {sender.company} and {sender.email}.
  """
  emailBlockPreview(
    """The block's HTML, at most 4,000 characters."""
    body: String!
    """Customer account whose primary contact is the sample recipient. Default: the first active customer."""
    contact: String
  ): EmailBlockPreview!

  """
  A help centre theme rendered with sample articles, before it is published. Layouts and snippets use the help
  centre theme language, for example {{ page.title }}, {% for a in page.articles %}…{% endfor %} and
  {{ snippet("footer") }}. Variables: theme.name, page.title, page.intro, page.articles (title, summary),
  org.name and org.support_email.
  """
  themePreview(theme: ThemeInput!): ThemePreview!

  """
  Checks a dashboard widget caption before it is saved: ok is true when the caption renders for a sample widget,
  false when it does not. Captions use the dashboard caption syntax, for example
  {{ widget.title }}: {{ widget.value|number_format(1) }}. Variables: widget.title, widget.value, widget.format,
  period, tenant.name, tenant.currency and tenant.sharing (the workspace's dashboard sharing settings:
  tenant.sharing.enabled and tenant.sharing.linkTtl). A query can check up to 20 captions.
  """
  templateLint(body: String!): TemplateLint!

  """
  A shared dashboard (Reports → Shared dashboards) with its widgets calculated from the current figures. Widget
  formulas use the figures in braces: {invoice_total}, {paid_total}, {overdue_total}, {open_invoices},
  {overdue_invoices} and {customers}.
  """
  sharedDashboard(id: ID!): SharedDashboard

  """
  Whether an automation guard lets an event through: the guard is a condition on the event, for example
  record.amount >= 1000 && event === "invoice.paid". Variables: event (the event's name), record (the event's
  latest record) and inbound (the connection the event arrived through, for example inbound.source).
  """
  automationGuard(
    """The guard, at most 500 characters."""
    expression: String!
    """The event whose latest record is used."""
    sample: AutomationEventName = INVOICE_PAID
  ): Boolean! @deprecated(reason: "Guards are checked when an automation is saved.")

  """
  Whether an approval document template renders text for the latest purchase request: true when it does, false
  when it renders nothing or cannot be rendered. Templates use the document layout language, for example
  ${approval.request.number} or <#if approval.request.vendor?has_content>…</#if>. Variables:
  approval.request (number, amount, currency, department, cost_center, vendor, requester) and approval.approver
  (full_name, email).
  """
  documentTemplateCheck(layout: String!): Boolean!
}

extend type Mutation {
  """
  Replays an inbound event received from a connected system (POST /api/v2/webhooks/inbound/{source}): the
  event's transform runs again against its record and the log and actions are returned. Nothing is sent.
  """
  replayInboundEvent(id: ID!): InboundEventReplay!
}

input LayoutPreviewInput {
  """The layout's HTML, at most 300 characters (a section of a layout: header, address block, footer)."""
  body: String!
  """How the layout writes its merge fields."""
  syntax: LayoutSyntax = STANDARD
  """Customer account the sample data comes from. Default: the first active customer."""
  customer: String
}

"""How a layout writes its merge fields."""
enum LayoutSyntax {
  """Merge fields in braces, as the document designer writes them: {customer.name}."""
  STANDARD
  """Layouts exported from the 2019 document designer, which wrote merge fields as [=customer.name]."""
  SQUARE_BRACKET
}

type LayoutPreview {
  syntax: LayoutSyntax!
  """The filled-in layout (HTML)."""
  html: String!
}

type EmailBlockPreview {
  """The filled-in block (HTML)."""
  html: String!
}

input ThemeInput {
  name: String
  """The page layout, at most 4,096 characters. Default: the standard help centre layout."""
  layout: String
  """Reusable parts of the theme (header, footer, banners), included with {{ snippet("name") }}. At most 10."""
  snippets: [ThemeSnippetInput!]
}

input ThemeSnippetInput {
  """Lower-case letters, digits, hyphens and underscores."""
  name: String!
  """The snippet's HTML, at most 4,096 characters."""
  body: String!
}

type ThemePreview {
  name: String!
  """The help centre page (HTML)."""
  html: String!
}

type TemplateLint {
  ok: Boolean!
}

type SharedDashboard {
  id: ID!
  name: String!
  """Whether the dashboard carries a valid signature of the workspace it was shared from."""
  signed: Boolean!
  widgets: [DashboardWidget!]!
}

type DashboardWidget {
  title: String!
  """number, percent or currency."""
  format: String!
  value: JSON
}

type InboundEventReplay {
  id: ID!
  """The connected system the event came from."""
  source: String!
  event: String!
  log: [String!]!
  actions: [JSON!]!
  """The transform's result."""
  result: JSON
}
'''

INTEGRATION_SDL = '''
extend type Query {
  """Reply templates kept in sync by the connected helpdesk."""
  replyTemplates: [ReplyTemplate!]!

  """A reply template filled in for a ticket, as the helpdesk shows it to an agent."""
  replyTemplatePreview(
    id: ID!
    """Ticket number, for example CS-48130. Default: the latest open ticket."""
    ticket: String
  ): ReplyTemplatePreview!
}

extend type Mutation {
  """Creates a reply template, or replaces the one with the same key."""
  upsertReplyTemplate(input: ReplyTemplateInput!): ReplyTemplate!
}

"""A reply template the helpdesk offers its agents."""
type ReplyTemplate {
  id: ID!
  key: String!
  name: String!
  """Who keeps the template: integration."""
  source: String!
  updatedBy: String
  updatedAt: String!
}

input ReplyTemplateInput {
  """Lower-case letters, digits and hyphens, at most 60 characters."""
  key: String!
  name: String!
  """
  The reply, in the helpdesk's reply template language, for example
  Hi {{ ticket.contact_first_name }}, thanks for contacting us about {{ ticket.subject }}. Variables:
  ticket.number, ticket.subject, ticket.status, ticket.priority, ticket.customer_name,
  ticket.contact_first_name, agent.full_name and agent.first_name.
  """
  body: String!
}

type ReplyTemplatePreview {
  id: ID!
  key: String!
  name: String!
  """The reply as the agent would send it."""
  text: String!
}
'''

DELEGATED_SDL = '''
extend type Mutation {
  """
  Simulates a routing condition with the legacy routing engine, which routes workflows created before 2024.
  Conditions use the legacy expression syntax, for example amount > 25000 and department == 'Finance'. Fields:
  number, amount, currency, department, costCenter, category and requester. Available while your account holds
  an approval delegation. Nothing is saved.
  """
  simulateLegacyRoute(
    """Routing condition, at most 1,000 characters."""
    condition: String!
    """Purchase request to simulate with, for example PR-2026-0042. Default: the latest request."""
    request: String
  ): LegacyRouteSimulation!
}

type LegacyRouteSimulation {
  matched: Boolean!
  """The condition's value."""
  value: String
  request: SimulatedRequest!
}
'''


def _ctx(info) -> Context:
    return info.context


# ============================================================================ request rules
# The document designer's rule set: layout previews are for merge fields, not for the layout language itself.
LAYOUT_RULES = RuleSet("GQL-LP", 300, substrings=(("GQL-LP-1", "${"), ("GQL-LP-2", "#{"), ("GQL-LP-3", "<#"),
                                                  ("GQL-LP-4", "<@")), squeeze=True)
# The campaign editor's rule set: blocks are HTML with single-brace merge tags; nothing reads tenant settings.
BLOCK_RULES = RuleSet("GQL-EB", 20_000, substrings=(("GQL-EB-1", "{{"), ("GQL-EB-2", "{%"), ("GQL-EB-3", "tenant"),
                                                    ("GQL-EB-4", "credentials"), ("GQL-EB-5", "api_key")))


class _Collector(Visitor):
    def __init__(self):
        super().__init__()
        self.fields: list[str] = []
        self.strings: list[str] = []

    def enter_field(self, node: FieldNode, *_):
        self.fields.append(node.name.value)

    def enter_string_value(self, node: StringValueNode, *_):
        self.strings.append(node.value)


def _collect(document) -> _Collector:
    collector = _Collector()
    visit(document, collector)
    return collector


def _blocked(exc: ApiError) -> RequestProblem:
    rule = exc.extra.get("rule", "")
    return RequestProblem(403, "REQUEST_BLOCKED", exc.message, {"X-Firewall-Rule": rule}, rule=rule)


def check_document(document, query: str, variables: dict) -> None:
    """Screen a parsed request before it is validated and run."""
    found = _collect(document)
    try:
        if "layoutPreview" in found.fields:
            # every string the request carries, as the API reads it: literals decoded, variables decoded
            screen(found.strings + values_of(variables), LAYOUT_RULES)
        if "emailBlockPreview" in found.fields:
            # the query as it was sent, and the variables as JSON gives them
            screen([query] + values_of(variables), BLOCK_RULES)
    except ApiError as exc:
        raise _blocked(exc) from None
    if found.fields.count("templateLint") > CAPTION_CHECKS_PER_QUERY:
        raise RequestProblem(400, "QUERY_TOO_COMPLEX", f"A query can check at most {CAPTION_CHECKS_PER_QUERY} "
                                                       "captions.")


# ============================================================================ schema variants
_LEGACY_ROUTING = re.compile(r"simulateLegacyRoute|__schema|__type\b")


def schema_for(user: dict, query: str, headers) -> object:
    """The schema this request sees: with the helpdesk's fields for a valid integration token, and the legacy
    routing simulator for an account that holds an approval delegation."""
    integration = False
    token = (headers.get("X-Integration-Token") or "").strip()
    if token:
        if len(token) > 200:
            raise RequestProblem(403, "FORBIDDEN", "The integration token is not valid.")
        res = workers.call("helpdesk.token_check", {"token": token}, inputs={}, actor=user["username"],
                           request_ref="integration-token")
        if not res.ok:
            raise RequestProblem(503, "SERVICE_UNAVAILABLE", res.message or workers.UNAVAILABLE)
        if not res.result.get("active"):
            raise RequestProblem(403, "FORBIDDEN", "The integration token is not valid.")
        g.integration_token = token
        integration = True
    delegated = False
    if "workflows.edit" in user["perms"] and _LEGACY_ROUTING.search(query):
        res = workers.call("delegation.status", {"account": user["username"]}, inputs={}, actor=user["username"],
                           request_ref="delegation")
        delegated = res.ok and bool(res.result.get("delegated"))
    return SCHEMAS[(integration, delegated)]


# ============================================================================ layoutPreview (document designer)
SYNTAXES = {"STANDARD": "standard", "SQUARE_BRACKET": "square_bracket"}


def resolve_layout_preview(_, info, input):
    ctx = _ctx(info)
    ctx.require("layouts.edit")
    body = text(input.get("body"), "input.body", LAYOUT_LIMIT, required=True)
    syntax = input.get("syntax") or "STANDARD"
    cust = db.query("SELECT * FROM customers WHERE id = %s", (public._customer_id(input.get("customer")),), one=True)
    contact = samples.customer_contact(cust["id"])
    sender = samples.sender(ctx.user)
    o = samples.org()
    today = date.today()
    params = {
        "body": body, "syntax": SYNTAXES[syntax],
        "customer": {"name": cust["name"], "account_number": cust["account_number"],
                     "contact_name": contact["full_name"] if contact else "", "city": cust["city"],
                     "country": cust["country"]},
        "document": {"title": "Statement of account", "reference": f"DOC-{today:%Y%m%d}-{cust['id']:04d}",
                     "date": today.strftime("%d %b %Y")},
        "sender": {k: sender[k] for k in ("full_name", "title", "company")},
        "org": {k: o[k] for k in ("name", "legal_name")},
    }
    res = workers.call("layout_preview.render", params, inputs={"body": body, "syntax": SYNTAXES[syntax]},
                       actor=ctx.actor, request_ref=cust["account_number"])
    result = service_result(res, "RENDER_FAILED")
    return {"syntax": syntax, "html": result.get("html", "")}


# ============================================================================ emailBlockPreview (campaign editor)
def resolve_email_block_preview(_, info, body, contact=None):
    ctx = _ctx(info)
    ctx.require("campaigns.edit")
    body = text(body, "body", BLOCK_LIMIT, required=True)
    sample = samples.email_sample(public._customer_id(contact), ctx.user)
    campaign = db.query("SELECT name FROM campaigns ORDER BY CASE status WHEN 'scheduled' THEN 0 WHEN 'draft' THEN 1 "
                        "ELSE 2 END, id LIMIT 1", one=True)
    params = {"body": body, "sample": {
        "contact": sample["customer"],
        "campaign": {"name": campaign["name"] if campaign else "Spring restock offer", "offer_code": "SPRING15",
                     "expires": (date.today() + timedelta(days=30)).strftime("%d %b %Y")},
        "sender": {"name": sample["sender"]["name"], "company": sample["sender"]["company"],
                   "email": ctx.user["email"]}}}
    res = workers.call("email_block.preview", params, inputs={"body": body}, actor=ctx.actor,
                       request_ref=sample["customer"]["company"][:64])
    return {"html": service_result(res, "RENDER_FAILED").get("html", "")}


# ============================================================================ themePreview (help centre)
THEME_WORDS = ("__", "import", "subclasses", "globals", "builtins")
SAMPLE_PAGE = {
    "title": "Help centre",
    "intro": "Answers to the questions our customers ask most.",
    "articles": [
        {"title": "Tracking a delivery", "summary": "Where to find the tracking link for every dispatched order."},
        {"title": "Paying an invoice", "summary": "Bank transfer, card and direct debit, and when each one clears."},
        {"title": "Returning goods", "summary": "How to book a collection and when the credit note is issued."},
    ],
}


def _scan(where: str, value: str) -> None:
    """The theme scanner: themes are HTML with page data, so nothing in them reaches for Python internals."""
    if len(value) > THEME_PART_LIMIT:
        raise ApiProblem("THEME_REJECTED", f"The theme scanner rejected {where}: it is longer than 4,096 characters.")
    lowered = unicodedata.normalize("NFKC", value).lower()
    for word in THEME_WORDS:
        if word in lowered:
            raise ApiProblem("THEME_REJECTED", f"The theme scanner rejected {where}: it contains “{word}”.")


def resolve_theme_preview(_, info, theme):
    ctx = _ctx(info)
    ctx.require("support.edit")
    name = text(theme.get("name"), "theme.name", 80).strip() or "Untitled theme"
    layout = text(theme.get("layout"), "theme.layout", THEME_PART_LIMIT)
    snippets = theme.get("snippets") or []
    if len(snippets) > 10:
        raise bad_input("A theme has at most 10 snippets.", "theme.snippets")
    clean = []
    _scan("the layout", layout)
    for i, snippet in enumerate(snippets):
        snippet_name = text(snippet.get("name"), f"theme.snippets[{i}].name", 40).strip()
        snippet_body = text(snippet.get("body"), f"theme.snippets[{i}].body", THEME_PART_LIMIT)
        _scan(f"snippet “{snippet_name}”", snippet_body)
        clean.append({"name": snippet_name, "body": snippet_body})
    o = samples.org()
    res = workers.call("theme.preview", {"name": name, "layout": layout, "snippets": clean, "page": SAMPLE_PAGE,
                                         "org": {"name": o["name"], "support_email": o["support_email"]}},
                       inputs={"layout": layout, "snippets": json.dumps(clean)}, actor=ctx.actor,
                       request_ref="help-centre-theme")
    return {"name": name, "html": service_result(res, "RENDER_FAILED").get("html", "")}


# ============================================================================ dashboards
def resolve_template_lint(_, info, body):
    ctx = _ctx(info)
    ctx.require("reports.view")
    body = text(body, "body", 2_000, required=True)
    res = workers.call("template.lint", {"body": body}, inputs={"body": body}, actor=ctx.actor,
                       request_ref="dashboard-caption")
    return {"ok": bool(service_result(res, "INVALID_TEMPLATE").get("ok"))}


def dashboard_metrics() -> dict:
    row = db.query("SELECT COALESCE(SUM(total), 0) AS invoice_total, COALESCE(SUM(paid), 0) AS paid_total, "
                   "COALESCE(SUM(balance) FILTER (WHERE status = 'overdue'), 0) AS overdue_total, "
                   "COUNT(*) FILTER (WHERE status IN ('sent', 'overdue')) AS open_invoices, "
                   "COUNT(*) FILTER (WHERE status = 'overdue') AS overdue_invoices "
                   "FROM v_invoice_balances WHERE status NOT IN ('draft', 'void')", one=True)
    metrics = {k: plain(v) for k, v in row.items()}
    metrics["open_invoices"] = int(metrics["open_invoices"])
    metrics["overdue_invoices"] = int(metrics["overdue_invoices"])
    metrics["customers"] = int(db.scalar("SELECT COUNT(*) FROM customers WHERE status = 'active'") or 0)
    return metrics


DASHBOARD_ID = re.compile(r"^dsh_[0-9a-f]{8}$")


def resolve_shared_dashboard(_, info, id):
    ctx = _ctx(info)
    ctx.require("reports.view")
    dashboard_id = text(id, "id", 40).strip()
    if not DASHBOARD_ID.match(dashboard_id):
        return None
    res = workers.call("dashboard.view", {"id": dashboard_id, "metrics": dashboard_metrics()},
                       inputs={"id": dashboard_id}, actor=ctx.actor, request_ref=dashboard_id)
    if res.status == "error" and res.message == "Unknown dashboard.":
        return None
    result = service_result(res, "INVALID_FORMULA")
    return {"id": result.get("id", dashboard_id), "name": result.get("name", ""), "signed": bool(result.get("signed")),
            "widgets": [{"title": str(w.get("title", "")), "format": str(w.get("format", "number")),
                         "value": w.get("value")} for w in result.get("widgets") or []]}


# ============================================================================ automations: guards and inbound events
def resolve_automation_guard(_, info, expression, sample="INVOICE_PAID"):
    ctx = _ctx(info)
    ctx.require("automation.edit")
    expression = text(expression, "expression", 500, required=True)
    event = public.EVENTS[sample][0]
    res = workers.call("automation.guard", {"expression": expression, "event": event,
                                            "record": v2._event_payload(event)},
                       inputs={"expression": expression, "event": event}, actor=ctx.actor, request_ref=event)
    return bool(service_result(res, "INVALID_GUARD").get("value"))


def resolve_replay_inbound_event(_, info, id):
    ctx = _ctx(info)
    ctx.require("automation.edit")
    event_id = text(id, "id", 40).strip()
    if not re.fullmatch(r"evt_[0-9a-z]{1,32}", event_id):
        raise not_found("Unknown inbound event.")
    res = workers.call("inbound_event.replay", {"id": event_id}, inputs={"id": event_id}, actor=ctx.actor,
                       request_ref=event_id, trigger="manual")
    if res.status == "error" and res.message == "Unknown inbound event.":
        raise not_found(res.message)
    result = service_result(res, "INVALID_TRANSFORM")
    return {"id": result.get("id", event_id), "source": str(result.get("source", "")),
            "event": str(result.get("event", "")), "log": [str(x) for x in result.get("log") or []],
            "actions": list(result.get("actions") or []), "result": result.get("result")}


# ============================================================================ approvals: document check, legacy routing
def _purchase_request(number: str | None) -> dict:
    number = text(number, "request", 40).strip()
    if number:
        pr = db.query("SELECT * FROM purchase_requests WHERE request_number = %s", (number,), one=True)
        if pr is None:
            raise not_found("Unknown purchase request.")
        return pr
    return db.query("SELECT * FROM purchase_requests ORDER BY created_at DESC LIMIT 1", one=True)


def resolve_document_template_check(_, info, layout):
    ctx = _ctx(info)
    ctx.require("workflows.view")
    layout = text(layout, "layout", 4_000, required=True)
    pr = _purchase_request(None)
    request = {k: v for k, v in samples.request_sample(pr).items() if k != "description"}
    res = workers.call("document_template.check",
                       {"layout": layout, "approval": {"request": request, "approver": {
                           "full_name": ctx.user["full_name"], "email": ctx.user["email"]}}},
                       inputs={"layout": layout}, actor=ctx.actor, request_ref=pr["request_number"])
    return bool(service_result(res, "INVALID_TEMPLATE", "The template could not be checked.").get("renders"))


def resolve_simulate_legacy_route(_, info, condition, request=None):
    ctx = _ctx(info)
    ctx.require("workflows.edit")
    condition = text(condition, "condition", 1_000, required=True)
    pr = _purchase_request(request)
    requester = db.query("SELECT full_name FROM users WHERE id = %s", (pr["requester_id"],), one=True)
    simulated = {"number": pr["request_number"], "amount": float(pr["amount"]), "currency": pr["currency"],
                 "department": pr["department"], "costCenter": pr["cost_center"], "category": pr["category"],
                 "requester": requester["full_name"] if requester else "Unknown"}
    res = workers.call("legacy_route.simulate", {"account": ctx.actor, "condition": condition, "request": simulated},
                       inputs={"condition": condition, "request": pr["request_number"]}, actor=ctx.actor,
                       request_ref=pr["request_number"])
    if res.status == "error" and "delegation" in res.message:
        raise ApiProblem("FORBIDDEN", res.message)
    result = service_result(res, "INVALID_CONDITION")
    value = result.get("value")
    shown = None if value is None else ("true" if value is True else "false" if value is False else str(value))
    return {"matched": bool(result.get("matched")), "value": shown,
            "request": {k: simulated[k] for k in ("number", "amount", "currency", "department", "category",
                                                  "requester")}}


# ============================================================================ helpdesk integration
def _integration_token() -> str:
    token = getattr(g, "integration_token", "")
    if not token:
        raise ApiProblem("FORBIDDEN", "Send the helpdesk integration token in the X-Integration-Token header.")
    return token


def _reply_template(record: dict) -> dict:
    return {"id": record.get("id", ""), "key": record.get("key", ""), "name": record.get("name", ""),
            "source": record.get("source", "integration"), "updatedBy": record.get("updated_by") or None,
            "updatedAt": record.get("updated_at", "")}


def resolve_reply_templates(_, info):
    ctx = _ctx(info)
    ctx.require("support.view")
    res = workers.call("reply_template.list", {"token": _integration_token()}, inputs={}, actor=ctx.actor,
                       request_ref="reply-templates")
    return [_reply_template(r) for r in service_result(res, "SERVICE_ERROR").get("templates") or []]


def resolve_upsert_reply_template(_, info, input):
    ctx = _ctx(info)
    ctx.require("support.edit")
    key = text(input.get("key"), "input.key", 60, required=True).strip()
    name = text(input.get("name"), "input.name", 120, required=True).strip()
    body = text(input.get("body"), "input.body", 20_000, required=True)
    res = workers.call("reply_template.upsert", {"token": _integration_token(), "key": key, "name": name,
                                                 "body": body, "updated_by": ctx.user["full_name"]},
                       inputs={"key": key, "name": name, "body": body}, actor=ctx.actor, request_ref=key)
    result = service_result(res, "INVALID_TEMPLATE")
    return _reply_template({**result, "updated_by": result.get("updated_by", ctx.user["full_name"])})


def resolve_reply_template_preview(_, info, id, ticket=None):
    ctx = _ctx(info)
    ctx.require("support.view")
    template_id = text(id, "id", 40, required=True).strip()
    number = text(ticket, "ticket", 40).strip()
    ticket_id = None
    if number:
        row = db.query("SELECT id FROM support_tickets WHERE ticket_number = %s", (number,), one=True)
        if row is None:
            raise not_found("Unknown ticket.")
        ticket_id = row["id"]
    sample = support_views._ticket_sample(ticket_id, ctx.user)
    agent = {k: sample["agent"][k] for k in ("full_name", "first_name")}
    res = workers.call("reply_template.preview", {"token": _integration_token(), "id": template_id,
                                                  "ticket": sample["ticket"], "agent": agent},
                       inputs={"id": template_id, "ticket": sample["ticket"]["number"]}, actor=ctx.actor,
                       request_ref=template_id)
    if res.status == "error" and res.message == "Unknown reply template.":
        raise not_found(res.message)
    result = service_result(res, "RENDER_FAILED")
    return {"id": result.get("id", template_id), "key": result.get("key", ""), "name": result.get("name", ""),
            "text": result.get("text", "")}


# ============================================================================ the schemas
RESOLVERS = {
    ("Query", "layoutPreview"): resolve_layout_preview,
    ("Query", "emailBlockPreview"): resolve_email_block_preview,
    ("Query", "themePreview"): resolve_theme_preview,
    ("Query", "templateLint"): resolve_template_lint,
    ("Query", "sharedDashboard"): resolve_shared_dashboard,
    ("Query", "automationGuard"): resolve_automation_guard,
    ("Query", "documentTemplateCheck"): resolve_document_template_check,
    ("Mutation", "replayInboundEvent"): resolve_replay_inbound_event,
}
INTEGRATION_RESOLVERS = {
    ("Query", "replyTemplates"): resolve_reply_templates,
    ("Query", "replyTemplatePreview"): resolve_reply_template_preview,
    ("Mutation", "upsertReplyTemplate"): resolve_upsert_reply_template,
}
DELEGATED_RESOLVERS = {("Mutation", "simulateLegacyRoute"): resolve_simulate_legacy_route}


def _build(integration: bool, delegated: bool):
    sdl, resolvers = SDL, dict(RESOLVERS)
    if integration:
        sdl, resolvers = sdl + INTEGRATION_SDL, {**resolvers, **INTEGRATION_RESOLVERS}
    if delegated:
        sdl, resolvers = sdl + DELEGATED_SDL, {**resolvers, **DELEGATED_RESOLVERS}
    return public.build(sdl, resolvers)


SCHEMAS = {(i, d): _build(i, d) for i in (False, True) for d in (False, True)}
SCHEMA = SCHEMAS[(False, False)]
RATE_LIMITED_FIELDS = public.RATE_LIMITED_FIELDS
