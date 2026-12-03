"""The notifications API (/graphql/notifications): workflow notification templates and delivery checks.

The workflow designer and the integrations that manage notifications in bulk use it. Every operation is held to
a field cost (a delivery check costs 10, any other field 1, at most 50) and to 5 aliases; delivery checks are
limited per API key and HTTP request. Bulk tools send several operations in one request as a JSON array (at
most 20), answered as an array in the same order.

Resolvers read NexaFlow records and call the notification service (workers.call). Nothing here renders a
template.
"""
from __future__ import annotations

from graphql import build_schema
from graphql.language import FieldNode, FragmentDefinitionNode, FragmentSpreadNode, InlineFragmentNode

from .. import db, samples, workers
from .common import Context, RequestProblem, not_found, service_result, text, to_global_id

TEMPLATE_LIMIT = 20_000
ALIAS_LIMIT = 5
COST_LIMIT = 50
COSTS = {"deliverabilityCheck": 10}
BATCH_LIMIT = 20

SDL = '''
"""
NexaFlow notifications API: the notification templates of the workspace's workflows, and checks that a
notification would be delivered. Authenticate with your NexaFlow API key in the X-API-Key header or as a bearer
token. An operation can use at most 5 aliases and cost at most 50: a delivery check costs 10, any other field 1.
Requests with delivery checks are limited to 10 a minute per API key.
"""
schema {
  query: Query
}

type Query {
  """Notification templates of the workspace's workflows, and the system notices NexaFlow sends itself."""
  notificationTemplates: [NotificationTemplate!]!

  """
  Whether a workflow notification would be delivered: true when the message renders with text for a sample
  approval request, false when it renders empty or cannot be rendered. Messages use the workflow notification
  syntax, for example {{ request.number }}. Variables: request.number, request.amount, request.currency,
  request.department, request.cost_center, request.vendor, request.description, request.requester,
  approver.full_name, approver.email, workflow.name, workflow.step, tenant.name, tenant.support_email,
  relay.host and relay.port. Costs 10.
  """
  deliverabilityCheck(
    """The notification message."""
    template: String!
    """Subject line."""
    subject: String
    """Purchase request used as the sample, for example PR-2026-0042. Default: the latest request."""
    request: String
  ): Boolean!
}

type NotificationTemplate {
  id: ID!
  name: String!
  """The workflow the notification belongs to, or system for NexaFlow's own notices."""
  workflow: String!
  """email or teams."""
  channel: String!
  subject: String!
  body: String!
}
'''

SYSTEM_NOTICES = [
    {"id": to_global_id("NotificationTemplate", "system-relay-failure"), "name": "Relay delivery failure",
     "workflow": "system", "channel": "email", "subject": "Notification for {{ request.number }} not delivered",
     "body": "<p>NexaFlow could not hand the notification for {{ request.number }} to the mail relay "
             "{{ relay.host }}:{{ relay.port }}. {{ approver.full_name }} has not been notified yet; NexaFlow "
             "tries again every 15 minutes.</p><p>{{ tenant.name }} · {{ tenant.support_email }}</p>"},
]


def _ctx(info) -> Context:
    return info.context


def resolve_templates(_, info):
    _ctx(info).require("workflows.view")
    rows = db.query("SELECT n.id, n.name, n.channel, n.subject, n.body, w.name AS workflow FROM "
                    "notification_templates n JOIN workflows w ON w.id = n.workflow_id ORDER BY w.name, n.id")
    return [{"id": to_global_id("NotificationTemplate", r["id"]), "name": r["name"], "workflow": r["workflow"],
             "channel": r["channel"], "subject": r["subject"], "body": r["body"]} for r in rows] + SYSTEM_NOTICES


def resolve_deliverability_check(_, info, template, subject=None, request=None):
    ctx = _ctx(info)
    ctx.require("workflows.view")
    body = text(template, "template", TEMPLATE_LIMIT, required=True)
    subject = text(subject, "subject", 300)
    number = text(request, "request", 40).strip()
    if number:
        pr = db.query("SELECT * FROM purchase_requests WHERE request_number = %s", (number,), one=True)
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
    res = workers.call("deliverability.check", {"subject": subject, "body": body, "sample": sample},
                       inputs={"subject": subject, "template": body}, actor=ctx.actor, request_ref=pr["request_number"])
    return bool(service_result(res, "INVALID_TEMPLATE", "The template could not be checked.").get("deliverable"))


# ============================================================================ per-operation limits
def check_operation(document, operation) -> None:
    """At most 5 aliases and a cost of 50 per operation, fragments expanded."""
    fragments = {d.name.value: d for d in document.definitions if isinstance(d, FragmentDefinitionNode)}
    aliases = cost = 0

    def walk(selection_set, path: frozenset):
        nonlocal aliases, cost
        for sel in selection_set.selections:
            if isinstance(sel, FieldNode):
                if sel.name.value.startswith("__"):
                    continue
                aliases += sel.alias is not None
                cost += COSTS.get(sel.name.value, 1)
                if sel.selection_set is not None:
                    walk(sel.selection_set, path)
            elif isinstance(sel, InlineFragmentNode):
                walk(sel.selection_set, path)
            elif isinstance(sel, FragmentSpreadNode) and sel.name.value in fragments and sel.name.value not in path:
                walk(fragments[sel.name.value].selection_set, path | {sel.name.value})

    walk(operation.selection_set, frozenset())
    if aliases > ALIAS_LIMIT:
        raise RequestProblem(400, "QUERY_TOO_COMPLEX", f"An operation can use at most {ALIAS_LIMIT} aliases.")
    if cost > COST_LIMIT:
        raise RequestProblem(400, "QUERY_TOO_COMPLEX", f"The operation costs {cost}; the limit is {COST_LIMIT} "
                                                       "(a delivery check costs 10, any other field 1).")


def build():
    schema = build_schema(SDL)
    schema.query_type.fields["notificationTemplates"].resolve = resolve_templates
    schema.query_type.fields["deliverabilityCheck"].resolve = resolve_deliverability_check
    return schema


SCHEMA = build()
RATE_LIMITED_FIELDS = {"deliverabilityCheck": "notification-checks"}
