"""Automation imports and dry runs, and intake form rules (REST API v2).

Automations exported from another NexaFlow workspace are imported as a file: a JSON document whose bundle is
the automation itself, base64-encoded. Imported and signed automations are kept by the automation services;
a dry run plays one against a recent event without changing anything. Intake forms expose their field rules,
and a rule can be tested against a sample value before it is saved.
"""
from __future__ import annotations

import base64
import binascii
import json

from .. import db, workers
from .core import ApiRequest, bad_request, not_found, router, service_failure, text_field
from .v2 import _event_payload

EXPORT_FORMAT = "nexaflow.automation-export"
EVENTS = ("invoice.paid", "invoice.overdue", "purchase_request.approved")
STEP_TYPES = ("set", "tag", "notify", "script")
MAX_STEPS = 20
MAX_BUNDLE = 64 * 1024
MAX_SCRIPT = 8000


def _bundle(document) -> dict:
    """The automation inside an export file, decoded and checked."""
    if not isinstance(document, dict) or document.get("format") != EXPORT_FORMAT:
        raise bad_request(f'This is not a NexaFlow automation export (format must be "{EXPORT_FORMAT}").', "format")
    if document.get("version") not in (1, 2):
        raise bad_request("This export was made by a NexaFlow version that cannot be imported here (version 1 "
                          "or 2).", "version")
    raw = document.get("bundle")
    if not isinstance(raw, str) or not raw or len(raw) > MAX_BUNDLE:
        raise bad_request("bundle must be the base64-encoded automation.", "bundle")
    try:
        bundle = json.loads(base64.b64decode(raw, validate=True).decode("utf-8"))
    except (binascii.Error, ValueError, UnicodeDecodeError):
        raise bad_request("bundle is not a base64-encoded JSON automation.", "bundle") from None
    if not isinstance(bundle, dict):
        raise bad_request("bundle must hold an automation object.", "bundle")
    name = bundle.get("name")
    if not isinstance(name, str) or not name.strip() or len(name) > 120:
        raise bad_request("The automation needs a name (up to 120 characters).", "bundle.name")
    if bundle.get("event") not in EVENTS:
        raise bad_request(f"event must be one of {', '.join(EVENTS)}.", "bundle.event")
    steps = bundle.get("steps")
    if not isinstance(steps, list) or not 1 <= len(steps) <= MAX_STEPS:
        raise bad_request(f"steps must be a list of 1 to {MAX_STEPS} steps.", "bundle.steps")
    clean = []
    for i, step in enumerate(steps):
        where = f"bundle.steps[{i}]"
        if not isinstance(step, dict) or step.get("type") not in STEP_TYPES:
            raise bad_request(f"Every step needs a type: {', '.join(STEP_TYPES)}.", where)
        kind = step["type"]
        if kind == "script":
            source = step.get("source")
            if not isinstance(source, str) or not source.strip() or len(source) > MAX_SCRIPT:
                raise bad_request(f"A script step needs its source (up to {MAX_SCRIPT:,} characters).", where)
            clean.append({"type": "script", "source": source.replace("\r\n", "\n")})
        else:
            fields = {k: v for k, v in step.items() if k != "type"}
            if any(not isinstance(v, (str, int, float, bool)) or (isinstance(v, str) and len(v) > 500)
                   for v in fields.values()) or len(fields) > 4:
                raise bad_request("Step settings must be short text, numbers or true/false.", where)
            clean.append({"type": kind, **fields})
    return {"name": name.strip(), "event": bundle["event"], "steps": clean}


@router.route("POST", "/v2/automations/import", batch=False)
def automation_import(req: ApiRequest):
    req.require("automation.edit")
    bundle = _bundle(req.json_object())
    res = workers.call("automation_bundle.import", bundle,
                       inputs={"steps": json.dumps(bundle["steps"]), "name": bundle["name"]}, actor=req.actor,
                       request_ref="automation-import")
    if not res.ok:
        raise service_failure(res, "invalid_automation")
    return 201, {**res.result, "status": "imported",
                 "dry_run": f"/api/v2/automations/{res.result.get('id', '')}/dry-run"}


# Imported automations (imp_…) and signed partner automations (sig_…) are kept by different services.
DRY_RUN_OPERATIONS = {"imp_": "automation_bundle.dry_run", "sig_": "signed_automation.dry_run"}


@router.route("POST", "/v2/automations/{automation_id}/dry-run", batch=False)
def automation_dry_run(req: ApiRequest, automation_id: str):
    req.require("automation.edit")
    operation = next((op for prefix, op in DRY_RUN_OPERATIONS.items() if automation_id.startswith(prefix)), None)
    if operation is None or len(automation_id) > 40:
        raise not_found("Unknown automation. Imported automations have ids starting imp_ or sig_.")
    body = req.json_object()
    event = text_field(body, "event", 64)
    if event and event not in EVENTS:
        raise bad_request(f"event must be one of {', '.join(EVENTS)}.", "event")
    payloads = {name: _event_payload(name) for name in EVENTS}
    res = workers.call(operation, {"id": automation_id, "event": event, "payloads": payloads},
                       inputs={"id": automation_id, "event": event}, actor=req.actor, request_ref=automation_id,
                       trigger="manual")
    if not res.ok:
        raise service_failure(res, "dry_run_failed")
    return {"automation": automation_id, **res.result}


# ---------------------------------------------------------------------------- intake form rules
def _form(form_id: str) -> dict:
    if not form_id.isdigit():
        raise not_found("Unknown form.")
    form = db.query("SELECT * FROM intake_forms WHERE id = %s", (int(form_id),), one=True)
    if form is None:
        raise not_found("Unknown form.")
    return form


@router.route("GET", "/v2/forms", batch=False)
def forms(req: ApiRequest):
    req.require("automation.edit")
    rows = db.query("SELECT id, key, name, description, active FROM intake_forms ORDER BY id")
    return {"forms": rows}


def _rule_links(form_id: str) -> list[str]:
    return [f'</api/v2/forms/{form_id}/rules:test>; rel="https://api.nexaflow.example/rels/rule-test"; '
            f'title="Test a field rule against this form"; method="POST"']


@router.route("GET", "/v2/forms/{form_id}/rules", batch=False, links=_rule_links)
def form_rules(req: ApiRequest, form_id: str):
    req.require("automation.edit")
    form = _form(form_id)
    fields = db.query("SELECT name, label, field_type, required, validation_rule, error_message FROM form_fields "
                      "WHERE form_id = %s ORDER BY position", (form["id"],))
    return {"form": {"id": form["id"], "key": form["key"], "name": form["name"],
                     "integration": {"automations": "signed", "events": ["form.submitted"],
                                     "signingKey": "********"}},
            "rules": [{"field": f["name"], "label": f["label"], "type": f["field_type"], "required": f["required"],
                       "rule": f["validation_rule"], "message": f["error_message"]} for f in fields]}


@router.route("POST", "/v2/forms/{form_id}/rules:test", batch=False)
def form_rule_test(req: ApiRequest, form_id: str):
    req.require("automation.edit")
    form = _form(form_id)
    body = req.json_object()
    rule = text_field(body, "rule", 500, required=True)
    value = text_field(body, "value", 2000)
    record = body.get("record") or {}
    if not isinstance(record, dict) or len(record) > 30 or not all(
            isinstance(k, str) and isinstance(v, (str, int, float, bool)) for k, v in record.items()):
        raise bad_request("record must be an object of field values.", "record")
    res = workers.call("form.rule_test", {"rule": rule, "value": value, "record": record,
                                          "form": {"id": form["id"], "key": form["key"], "name": form["name"]}},
                       inputs={"rule": rule, "value": value}, actor=req.actor, request_ref=f"form-{form['id']}")
    if not res.ok:
        raise service_failure(res, "invalid_rule")
    return {"valid": bool(res.result.get("valid"))}
