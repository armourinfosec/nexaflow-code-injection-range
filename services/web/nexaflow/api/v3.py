"""NexaFlow REST API v3 (preview): partner message rendering, notification dry runs and routing rule tests.

v3 routes sit behind the API firewall (firewall.py): each route has a rule set a partner request must pass
before anything else happens. As everywhere in the API, handlers only check the request, load NexaFlow records
and call the service that owns the feature (workers.call); nothing here renders or evaluates anything.
"""
from __future__ import annotations

from flask import request

from .. import db, samples, workers
from . import firewall
from .core import ApiError, ApiRequest, bad_request, not_found, router, service_failure, text_field
from .v2 import _check_sample, _message_fields

V1_SUNSET = "Wed, 31 Mar 2027 00:00:00 GMT"


@router.route("GET", "/v3", public=True, batch=False)
def index(req: ApiRequest):
    return {"name": "NexaFlow API", "version": "3.0-preview", "documentation": "/api/v3/openapi.json",
            "authentication": "X-API-Key header or Authorization: Bearer <key>",
            "notes": "v3 is in preview for partner integrations. Requests pass the API firewall first."}


# ---------------------------------------------------------------------------- partner messages
PARTNER_RULES = firewall.RuleSet("PM", max_length=240, substrings=(
    ("PM-1001", "{{"), ("PM-1002", "{%"), ("PM-1003", "{#")))
DIALECTS = ("standard", "legacy")


def _dialect() -> str:
    raw = (request.headers.get("X-Template-Dialect") or "standard").strip().lower()
    if raw not in DIALECTS:
        raise bad_request("X-Template-Dialect must be standard or legacy.", "X-Template-Dialect")
    return raw


def render_partner_message(req: ApiRequest) -> dict:
    """POST /api/v3/partner/messages/render (and the v1 route it replaces)."""
    req.require("templates.view")
    firewall.screen(req.body, PARTNER_RULES)            # every decoded value of the request, whatever its format
    data = _message_fields(req)
    dialect = _dialect()
    key = text_field(data, "template", 80, required=True)
    tpl = db.query("SELECT * FROM email_templates WHERE key = %s", (key,), one=True)
    if tpl is None:
        raise not_found("Unknown message template. GET /api/v2/messages/templates lists them.")
    subject = text_field(data, "subject", 240) if "subject" in data else tpl["subject"]
    body = text_field(data, "body", 240) if "body" in data else tpl["body"]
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
    res = workers.call("partner_message.render", {"format": fmt, "dialect": dialect, "subject": subject,
                                                  "body": body, "sample": sample},
                       inputs={"subject": subject, "body": body, "dialect": dialect}, actor=req.actor, request_ref=key)
    if not res.ok:
        raise service_failure(res)
    return {"template": key, "format": fmt, "dialect": dialect, "subject": res.result.get("subject", ""),
            "html": res.result.get("html", "")}


@router.route("POST", "/v3/partner/messages/render", formats=("json", "form", "xml"), batch=False)
def partner_message_render(req: ApiRequest):
    return render_partner_message(req)


@router.route("POST", "/v1/partner/messages/render", formats=("json", "form", "xml"), batch=False)
def partner_message_render_v1(req: ApiRequest):
    req.response_headers.update({"Deprecation": "true", "Sunset": V1_SUNSET,
                                 "Link": '</api/v3/partner/messages/render>; rel="successor-version"'})
    return render_partner_message(req)


# ---------------------------------------------------------------------------- notification dry runs
DRY_RUN_RULES = firewall.RuleSet("NF", max_length=200, substrings=(
    ("NF-2001", "password"), ("NF-2002", "relay"), ("NF-2003", "["), ("NF-2004", "__")))
MERGE_PATCH = "application/merge-patch+json"
PATCHABLE = ("subject", "body")


def _merge_patch(template: dict, patch) -> dict:
    """RFC 7396 on the template's {subject, body}: a string replaces a field, null restores the saved text."""
    if not isinstance(patch, dict):
        raise bad_request("The merge patch must be a JSON object.")
    unknown = sorted(set(patch) - set(PATCHABLE))
    if unknown:
        raise bad_request(f"{unknown[0][:40]} cannot be changed in a dry run. Patchable fields: subject, body.",
                          unknown[0][:40])
    doc = {"subject": template["subject"], "body": template["body"]}
    for name, value in patch.items():
        if value is None:
            continue
        if not isinstance(value, str):
            raise bad_request(f"{name} must be a string or null.", name)
        doc[name] = value.replace("\r\n", "\n")
    return doc


@router.route("POST", "/v3/notifications/dry-run", limit="dry-run", batch=False)
def notification_dry_run(req: ApiRequest):
    req.require("workflows.view")
    if (request.mimetype or "").lower() != MERGE_PATCH:
        raise ApiError(415, "unsupported_media_type", f"Send the changes as a JSON merge patch ({MERGE_PATCH}).")
    patch = req.body if req.body_format == "json" else {}
    firewall.screen(patch, DRY_RUN_RULES)
    template_id = req.args.get("template", "1")
    if not template_id.isdigit():
        raise not_found("Unknown notification template.")
    template = db.query("SELECT * FROM notification_templates WHERE id = %s", (int(template_id),), one=True)
    if template is None:
        raise not_found("Unknown notification template.")
    doc = _merge_patch(template, patch)
    sample = _check_sample(req, {"request": req.args.get("request", ""), "workflow": template["workflow_id"]})
    res = workers.call("notification.dry_run", {"subject": doc["subject"], "body": doc["body"], "sample": sample},
                       inputs={k: v for k, v in patch.items() if isinstance(v, str)}, actor=req.actor,
                       request_ref=f"notification-{template['id']}")
    if res.ok:
        return (204, None) if res.result.get("deliverable") else (422, None)
    if res.status == "error":
        return 422, None
    raise service_failure(res)


# ---------------------------------------------------------------------------- routing rules
ROUTING_RULES = firewall.RuleSet("RT", max_length=500, squeeze=True, substrings=(
    ("RT-3002", "forname"), ("RT-3003", "runtime"), ("RT-3004", "processbuilder"), ("RT-3005", "exec")),
    patterns=(("RT-3001", r"\bT\s*\("), ("RT-3006", r"\bnew\s")))
MAX_CONDITIONS = 10


def _conditions(when) -> tuple[str, list[dict]]:
    schema = ('when must be {"all": [{"expr": "..."}]} or {"any": [{"expr": "..."}]} with 1 to '
              f'{MAX_CONDITIONS} conditions.')
    if not isinstance(when, dict) or len(when) != 1 or next(iter(when)) not in ("all", "any"):
        raise bad_request(schema, "when")
    combinator, items = next(iter(when.items()))
    if not isinstance(items, list) or not 1 <= len(items) <= MAX_CONDITIONS:
        raise bad_request(schema, f"when.{combinator}")
    out = []
    for i, item in enumerate(items):
        path = f"when.{combinator}[{i}].expr"
        if not isinstance(item, dict) or set(item) - {"expr", "label"} or not isinstance(item.get("expr"), str):
            raise bad_request(schema, f"when.{combinator}[{i}]")
        if not item["expr"].strip():
            raise bad_request("expr is required.", path)
        out.append({"path": path, "expr": item["expr"]})
    return combinator, out


@router.route("POST", "/v3/routing/rules:test", batch=False)
def routing_rule_test(req: ApiRequest):
    req.require("workflows.edit")
    body = req.json_object()
    firewall.screen(body, ROUTING_RULES)
    combinator, conditions = _conditions(body.get("when"))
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
    res = workers.call("routing.rule_test", {"combinator": combinator, "conditions": conditions, "request": sample},
                       inputs={c["path"]: c["expr"] for c in conditions}, actor=req.actor,
                       request_ref=pr["request_number"])
    if not res.ok:
        raise service_failure(res, "invalid_condition")
    return {"request": pr["request_number"], "combinator": combinator, "matched": bool(res.result.get("matched")),
            "conditions": res.result.get("conditions") or []}

