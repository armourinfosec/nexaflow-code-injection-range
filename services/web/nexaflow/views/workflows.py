"""Workflows: steps, notification templates, approval routing rules and intake forms."""
from __future__ import annotations

import json
from decimal import Decimal, InvalidOperation

from flask import Blueprint, flash, g, redirect, render_template, request, url_for

from .. import audit, db, samples, workers
from ..auth import can, permission_required
from ._util import form_text, get_or_404

bp = Blueprint("workflows", __name__, url_prefix="/workflows")
NOTIFY_FIELDS = ["request.number", "request.amount", "request.currency", "request.department", "request.cost_center",
                 "request.vendor", "request.description", "request.requester", "approver.full_name", "workflow.name",
                 "workflow.step", "tenant.name", "tenant.support_email"]
CATEGORIES = ["Consumables", "Facilities", "Fleet", "IT Hardware", "Marketing", "Professional Services", "Software",
              "Warehouse Equipment"]
DEPARTMENTS = ["Customer Success", "Facilities", "Finance", "Fleet", "IT", "Marketing", "Operations", "Warehouse"]


@bp.get("")
@permission_required("workflows.view")
def index():
    rows = db.query("SELECT w.*, u.full_name AS owner, (SELECT COUNT(*) FROM workflow_steps s WHERE s.workflow_id = w.id) "
                    "AS steps FROM workflows w LEFT JOIN users u ON u.id = w.owner_id ORDER BY w.name")
    forms = db.query("SELECT f.*, (SELECT COUNT(*) FROM form_fields x WHERE x.form_id = f.id) AS fields FROM intake_forms f "
                     "ORDER BY f.name")
    rules = db.scalar("SELECT COUNT(*) FROM approval_rules WHERE enabled")
    return render_template("workflows/index.html", rows=rows, forms=forms, rules=rules)


@bp.get("/<int:workflow_id>")
@permission_required("workflows.view")
def detail(workflow_id: int):
    wf = get_or_404("SELECT w.*, u.full_name AS owner FROM workflows w LEFT JOIN users u ON u.id = w.owner_id "
                    "WHERE w.id = %s", (workflow_id,))
    steps = db.query("SELECT * FROM workflow_steps WHERE workflow_id = %s ORDER BY position", (workflow_id,))
    notifications = db.query("SELECT n.*, s.name AS step, (SELECT COUNT(*) FROM notification_deliveries d WHERE "
                             "d.notification_template_id = n.id) AS deliveries FROM notification_templates n LEFT JOIN "
                             "workflow_steps s ON s.id = n.step_id WHERE n.workflow_id = %s ORDER BY n.id", (workflow_id,))
    rules = db.query("SELECT * FROM approval_rules WHERE workflow_id = %s ORDER BY priority", (workflow_id,))
    return render_template("workflows/detail.html", wf=wf, steps=steps, notifications=notifications, rules=rules)


# ----------------------------------------------------------------------------- notification templates
def _notification(workflow_id: int, notification_id: int) -> dict:
    return get_or_404("SELECT n.*, s.name AS step, w.name AS workflow FROM notification_templates n JOIN workflows w ON "
                      "w.id = n.workflow_id LEFT JOIN workflow_steps s ON s.id = n.step_id WHERE n.id = %s AND "
                      "n.workflow_id = %s", (notification_id, workflow_id))


def _recipients(text: str) -> list[str]:
    return [r.strip() for r in text.replace(",", "\n").splitlines() if r.strip()][:20]


def _notification_page(n: dict, subject: str, body: str, recipients: str, outcome=None, status: int = 200):
    reqs = db.query("SELECT id, request_number, department, amount FROM purchase_requests ORDER BY created_at DESC LIMIT 20")
    deliveries = db.query("SELECT d.*, u.full_name AS by_name FROM notification_deliveries d LEFT JOIN users u ON "
                          "u.id = d.triggered_by WHERE d.notification_template_id = %s ORDER BY d.created_at DESC "
                          "LIMIT 10", (n["id"],))
    raw = request.form.get("sample_request") or ""
    return render_template("workflows/notification.html", n=n, subject=subject, body=body, recipients=recipients,
                           outcome=outcome, requests=reqs, sample_request=int(raw) if raw.isdigit() else None,
                           deliveries=deliveries, fields=NOTIFY_FIELDS), status


@bp.get("/<int:workflow_id>/notifications/<int:notification_id>")
@permission_required("workflows.view")
def notification(workflow_id: int, notification_id: int):
    n = _notification(workflow_id, notification_id)
    return _notification_page(n, n["subject"], n["body"], "\n".join(n["recipients"]))


@bp.post("/<int:workflow_id>/notifications/<int:notification_id>/test")
@permission_required("workflows.edit")
def notification_test(workflow_id: int, notification_id: int):
    n = _notification(workflow_id, notification_id)
    subject, body = form_text("subject", 300), form_text("body", 20000)
    recipients_text = form_text("recipients", 2000)
    raw = request.form.get("sample_request") or ""
    req = None
    if raw.isdigit():
        req = db.query("SELECT * FROM purchase_requests WHERE id = %s", (int(raw),), one=True)
    if req is None:
        req = db.query("SELECT * FROM purchase_requests ORDER BY created_at DESC LIMIT 1", one=True)
    sample = {"request": samples.request_sample(req),
              "approver": {"full_name": g.user["full_name"], "email": g.user["email"]},
              "workflow": {"name": n["workflow"], "step": n["step"] or n["name"]}}
    recipients = _recipients(recipients_text)
    res = workers.call("notification.test", {"subject": subject, "body": body, "recipients": recipients, "sample": sample},
                       inputs={"subject": subject, "body": body}, actor=g.user["username"],
                       request_ref=f"notification-{notification_id}")
    if res.ok and res.result.get("status") == "sent":
        count = int(res.result.get("recipient_count") or len(recipients))
        outcome = ("success", f"Test notification sent to {count} recipient{'s' if count != 1 else ''}.")
        status, detail = "sent", None
    elif res.ok:
        outcome = ("warning", "Skipped: the rendered message is empty, so nothing was sent.")
        status, count, detail = "skipped", 0, "Rendered message was empty"
    elif res.status == "error":
        outcome = ("error", "The template could not be rendered. Check the template and try again.")
        status, count, detail = "failed", 0, "Template could not be rendered"
    else:
        outcome = ("error", res.message)
        status, count, detail = "failed", 0, res.message
    db.execute("INSERT INTO notification_deliveries (notification_template_id, triggered_by, kind, status, "
               "recipient_count, detail) VALUES (%s, %s, 'test', %s, %s, %s)", (n["id"], g.user["id"], status, count, detail))
    audit.record("notification.tested", "notification_template", n["id"], {"status": status})
    return _notification_page(n, subject, body, recipients_text, outcome=outcome)


@bp.post("/<int:workflow_id>/notifications/<int:notification_id>")
@permission_required("workflows.edit")
def notification_save(workflow_id: int, notification_id: int):
    n = _notification(workflow_id, notification_id)
    subject, body = form_text("subject", 300).strip(), form_text("body", 20000)
    recipients = _recipients(form_text("recipients", 2000))
    if not subject or not body.strip():
        flash("A notification needs a subject and a message.", "error")
        return _notification_page(n, subject, body, "\n".join(recipients), status=400)
    db.execute("UPDATE notification_templates SET subject = %s, body = %s, recipients = %s, updated_by = %s, "
               "updated_at = now() WHERE id = %s", (subject, body, db.jsonb(recipients), g.user["id"], n["id"]))
    audit.record("notification.updated", "notification_template", n["id"])
    flash(f"Notification “{n['name']}” saved.", "success")
    return redirect(url_for("workflows.notification", workflow_id=workflow_id, notification_id=notification_id))


# ----------------------------------------------------------------------------- approval routing rules
def _sample_request_from_form() -> dict:
    try:
        amount = float(Decimal(request.form.get("amount", "12500")))
    except (InvalidOperation, ValueError):
        amount = 0.0
    return {"amount": amount, "currency": "GBP", "department": request.form.get("department", "Finance")[:40],
            "costCenter": (request.form.get("cost_center") or "FIN-100")[:20],
            "vendor": (request.form.get("vendor") or "").strip()[:80] or None,
            "category": request.form.get("category", "Software")[:40], "requester": g.user["full_name"]}


def _rules_page(selected=None, condition: str | None = None, outcome=None, sample=None, status: int = 200):
    rules = db.query("SELECT r.*, u.full_name AS editor FROM approval_rules r LEFT JOIN users u ON u.id = r.updated_by "
                     "ORDER BY r.priority")
    if selected is None and rules:
        selected = rules[0]
    sample = sample or {"amount": 27500, "department": "Finance", "costCenter": "FIN-100", "vendor": "Greyfriars Software",
                        "category": "Software"}
    return render_template("workflows/rules.html", rules=rules, selected=selected,
                           condition=condition if condition is not None else (selected["condition"] if selected else ""),
                           outcome=outcome, sample=sample, categories=CATEGORIES, departments=DEPARTMENTS), status


@bp.get("/rules")
@permission_required("workflows.view")
def rules():
    raw = request.args.get("rule", "")
    selected = db.query("SELECT * FROM approval_rules WHERE id = %s", (int(raw),), one=True) if raw.isdigit() else None
    return _rules_page(selected)


@bp.post("/rules/test")
@permission_required("workflows.edit")
def rules_test():
    raw = request.form.get("rule_id", "")
    selected = db.query("SELECT * FROM approval_rules WHERE id = %s", (int(raw),), one=True) if raw.isdigit() else None
    condition = form_text("condition", 500).strip()
    sample = _sample_request_from_form()
    res = workers.call("routing.test", {"condition": condition, "request": sample}, inputs={"condition": condition},
                       actor=g.user["username"], request_ref=f"rule-{selected['id']}" if selected else "rule-new")
    audit.record("approval_rule.tested", "approval_rule", selected["id"] if selected else None)
    if res.ok:
        value = res.result.get("value")
        matched = bool(res.result.get("matched"))
        shown = json.dumps(value) if not isinstance(value, str) else value
        route = selected["route_to_role"] if selected else "the selected approver"
        outcome = ("info" if matched else "muted", f"Condition returned: {shown}",
                   f"Matched: requests like this route to {route}." if matched else "Not matched: the next rule is checked.")
    else:
        outcome = ("error", res.message, None)
    return _rules_page(selected, condition, outcome, sample)


@bp.post("/rules/<int:rule_id>")
@permission_required("workflows.edit")
def rule_save(rule_id: int):
    rule = get_or_404("SELECT * FROM approval_rules WHERE id = %s", (rule_id,))
    condition = form_text("condition", 500).strip()
    if not condition:
        flash("Enter a condition.", "error")
        return _rules_page(rule, condition, status=400)
    db.execute("UPDATE approval_rules SET condition = %s, updated_by = %s, updated_at = now() WHERE id = %s",
               (condition, g.user["id"], rule_id))
    audit.record("approval_rule.updated", "approval_rule", rule_id)
    flash(f"Rule “{rule['name']}” saved.", "success")
    return redirect(url_for("workflows.rules", rule=rule_id))


# ----------------------------------------------------------------------------- intake forms
def _form(form_id: int) -> dict:
    return get_or_404("SELECT f.*, w.name AS workflow FROM intake_forms f LEFT JOIN workflows w ON w.id = f.workflow_id "
                      "WHERE f.id = %s", (form_id,))


def _form_page(form: dict, field_id: int | None = None, rule: str | None = None, value: str = "", outcome=None,
               status: int = 200):
    fields = db.query("SELECT * FROM form_fields WHERE form_id = %s ORDER BY position", (form["id"],))
    selected = next((f for f in fields if f["id"] == field_id), None)
    if selected is None:
        selected = next((f for f in fields if f["validation_rule"]), fields[0] if fields else None)
    return render_template("workflows/form.html", form=form, fields=fields, selected=selected,
                           rule=rule if rule is not None else (selected["validation_rule"] if selected else ""),
                           value=value, outcome=outcome), status


@bp.get("/forms/<int:form_id>")
@permission_required("workflows.view")
def form(form_id: int):
    raw = request.args.get("field", "")
    return _form_page(_form(form_id), int(raw) if raw.isdigit() else None)


@bp.post("/forms/<int:form_id>/fields/<int:field_id>/test")
@permission_required("workflows.edit")
def field_test(form_id: int, field_id: int):
    f = _form(form_id)
    field = get_or_404("SELECT * FROM form_fields WHERE id = %s AND form_id = %s", (field_id, form_id))
    rule = form_text("validation_rule", 500).strip()
    value = form_text("value", 500)
    record = {"country": (request.form.get("country") or "GB")[:2], field["name"]: value}
    res = workers.call("validation.test", {"rule": rule, "value": value, "record": record},
                       inputs={"validation_rule": rule, "value": value}, actor=g.user["username"],
                       request_ref=f"form-{form_id}-field-{field_id}")
    audit.record("form_field.tested", "form_field", field_id)
    if res.ok:
        returned = res.result.get("value")
        accepted = bool(returned)
        outcome = ("info" if accepted else "muted", f"Rule returned: {json.dumps(returned)}",
                   "The value is accepted." if accepted else f"The value is rejected: “{field['error_message'] or 'Invalid value.'}”")
    else:
        outcome = ("error", res.message, None)
    return _form_page(f, field_id, rule, value, outcome)


@bp.post("/forms/<int:form_id>/fields/<int:field_id>")
@permission_required("workflows.edit")
def field_save(form_id: int, field_id: int):
    f = _form(form_id)
    field = get_or_404("SELECT * FROM form_fields WHERE id = %s AND form_id = %s", (field_id, form_id))
    rule = form_text("validation_rule", 500).strip()
    message = (request.form.get("error_message") or field["error_message"]).strip()[:200]
    db.execute("UPDATE form_fields SET validation_rule = %s, error_message = %s WHERE id = %s", (rule, message, field_id))
    audit.record("form_field.updated", "form_field", field_id)
    flash(f"Validation for “{field['label']}” saved.", "success")
    return redirect(url_for("workflows.form", form_id=f["id"], field=field_id))


@bp.app_template_global()
def can_edit_workflows() -> bool:
    return can("workflows.edit")
