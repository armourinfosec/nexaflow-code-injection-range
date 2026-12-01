"""Purchase requests and the approvals inbox."""
from __future__ import annotations

from decimal import Decimal, InvalidOperation

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .. import audit, db, workers
from ..auth import can, login_required
from ._util import get_or_404, paginate

bp = Blueprint("approvals", __name__, url_prefix="/approvals")


@bp.get("")
@login_required
def index():
    view = request.args.get("view", "inbox" if can("approvals.act") else "mine")
    if view == "mine" or not can("approvals.act"):
        view = "mine"
        where, params = "r.requester_id = %s", [g.user["id"]]
    elif view == "decided":
        where, params = "r.status IN ('approved','rejected')", []
    else:
        view = "inbox"
        where, params = "r.status = 'pending'", []
    rows, page, pages, total = paginate(
        f"SELECT COUNT(*) FROM purchase_requests r WHERE {where}",
        f"SELECT r.*, u.full_name AS requester FROM purchase_requests r LEFT JOIN users u ON u.id = r.requester_id "
        f"WHERE {where} ORDER BY r.created_at DESC", params)
    return render_template("approvals/list.html", rows=rows, page=page, pages=pages, total=total, view=view)


@bp.get("/<int:request_id>")
@login_required
def detail(request_id: int):
    r = get_or_404("SELECT r.*, u.full_name AS requester, s.name AS step FROM purchase_requests r LEFT JOIN users u ON "
                   "u.id = r.requester_id LEFT JOIN workflow_steps s ON s.id = r.current_step_id WHERE r.id = %s",
                   (request_id,))
    if not can("approvals.act") and r["requester_id"] != g.user["id"]:
        abort(403)
    actions = db.query("SELECT a.*, u.full_name AS actor FROM approval_actions a LEFT JOIN users u ON u.id = a.actor_id "
                       "WHERE a.request_id = %s ORDER BY a.acted_at", (request_id,))
    return render_template("approvals/detail.html", r=r, actions=actions)


@bp.post("/<int:request_id>/decision")
@login_required
def decide(request_id: int):
    if not can("approvals.act"):
        abort(403)
    r = get_or_404("SELECT * FROM purchase_requests WHERE id = %s", (request_id,))
    decision = request.form.get("decision")
    comment = (request.form.get("comment") or "").strip()[:500] or None
    if r["status"] != "pending" or decision not in ("approved", "rejected"):
        flash("This request can no longer be decided.", "error")
        return redirect(url_for("approvals.detail", request_id=request_id))
    with db.transaction() as conn:
        conn.execute("UPDATE purchase_requests SET status = %s, decided_at = now(), current_step_id = NULL WHERE id = %s",
                     (decision, request_id))
        conn.execute("INSERT INTO approval_actions (request_id, step_id, actor_id, decision, comment) VALUES "
                     "(%s, %s, %s, %s, %s)", (request_id, r["current_step_id"], g.user["id"], decision, comment))
        audit.record(f"approval.{decision}", "purchase_request", r["request_number"], conn=conn)
    flash(f"{r['request_number']} {decision}.", "success")
    return redirect(url_for("approvals.detail", request_id=request_id))


def _form_fields():
    form = db.query("SELECT * FROM intake_forms WHERE key = 'purchase-request'", one=True)
    fields = db.query("SELECT * FROM form_fields WHERE form_id = %s ORDER BY position", (form["id"],))
    return form, fields


@bp.route("/new", methods=["GET", "POST"])
@login_required
def new():
    form, fields = _form_fields()
    values = {f["name"]: "" for f in fields}
    values["requester_email"] = g.user["email"]
    values["department"] = g.user.get("department") or ""
    errors: dict[str, str] = {}
    if request.method == "POST":
        values = {f["name"]: (request.form.get(f["name"]) or "").strip()[:500] for f in fields}
        for f in fields:
            if f["required"] and not values[f["name"]]:
                errors[f["name"]] = "This field is required."
            elif f["field_type"] == "select" and values[f["name"]] and values[f["name"]] not in f["options"]:
                errors[f["name"]] = "Choose one of the options."
        for f in fields:
            if f["name"] in errors or not f["validation_rule"] or not values[f["name"]]:
                continue
            res = workers.call("validation.test", {"rule": f["validation_rule"], "value": values[f["name"]],
                                                   "record": {**values, "country": "GB"}},
                               inputs={"value": values[f["name"]]}, actor=g.user["username"],
                               request_ref=f"form-{form['id']}-field-{f['id']}")
            if res.ok and not res.result.get("value"):
                errors[f["name"]] = f["error_message"] or "Invalid value."
        try:
            amount = Decimal(values.get("amount") or "0").quantize(Decimal("0.01"))
        except InvalidOperation:
            amount = Decimal(0)
            errors.setdefault("amount", "Enter a number.")
        if not errors:
            routed = "Operations Manager"
            for rule in db.query("SELECT * FROM approval_rules WHERE enabled AND workflow_id = %s ORDER BY priority",
                                 (form["workflow_id"],)):
                sample = {"amount": float(amount), "currency": "GBP", "department": values["department"],
                          "costCenter": values["cost_center"], "vendor": values.get("vendor") or None,
                          "category": values["category"], "requester": g.user["full_name"]}
                res = workers.call("routing.test", {"condition": rule["condition"], "request": sample},
                                   inputs={"amount": str(amount), "vendor": values.get("vendor") or ""},
                                   actor=g.user["username"], request_ref=f"rule-{rule['id']}")
                if res.ok and res.result.get("matched"):
                    routed = rule["route_to_role"]
                    break
            step = db.query("SELECT id FROM workflow_steps WHERE workflow_id = %s AND step_type = 'approval' "
                            "ORDER BY position LIMIT 1", (form["workflow_id"],), one=True)
            with db.transaction() as conn:
                seq = conn.execute("SELECT COALESCE(MAX(substring(request_number from 9)::int), 0) + 1 AS n FROM "
                                   "purchase_requests").fetchone()["n"]
                number = f"PR-2026-{seq:04d}"
                row = conn.execute(
                    "INSERT INTO purchase_requests (request_number, requester_id, department, cost_center, category, "
                    "vendor, amount, description, status, routed_to, current_step_id) VALUES (%s, %s, %s, %s, %s, %s, %s, "
                    "%s, 'pending', %s, %s) RETURNING id",
                    (number, g.user["id"], values["department"], values["cost_center"], values["category"],
                     values.get("vendor") or None, amount, values["description"], routed, step["id"] if step else None)
                ).fetchone()
                conn.execute("INSERT INTO approval_actions (request_id, actor_id, decision) VALUES (%s, %s, 'submitted')",
                             (row["id"], g.user["id"]))
                conn.execute("INSERT INTO approval_actions (request_id, decision, comment) VALUES (%s, 'routed', %s)",
                             (row["id"], f"Routed to {routed}"))
                audit.record("purchase_request.submitted", "purchase_request", number, conn=conn)
            flash(f"{number} submitted and routed to {routed}.", "success")
            return redirect(url_for("approvals.detail", request_id=row["id"]))
    return render_template("approvals/new.html", form=form, fields=fields, values=values, errors=errors), \
        (400 if errors else 200)
