"""Administration: users, document layouts, automation, audit log and company settings."""
from __future__ import annotations

from datetime import date, timedelta

from flask import Blueprint, flash, g, redirect, render_template, request, url_for

from .. import audit, db, samples, workers
from ..auth import permission_required
from ._util import form_text, get_or_404, paginate

bp = Blueprint("admin", __name__, url_prefix="/admin")
TRIGGERS = ["invoice.paid", "invoice.overdue", "ticket.created", "purchase_request.approved"]


@bp.get("/users")
@permission_required("users.view")
def users():
    rows = db.query("SELECT * FROM users ORDER BY full_name")
    perms = db.query("SELECT role, COUNT(*) AS n FROM role_permissions GROUP BY role ORDER BY role")
    return render_template("admin/users.html", rows=rows, perms=perms)


# ----------------------------------------------------------------------------- document layouts
@bp.get("/templates")
@permission_required("layouts.edit")
def layouts():
    rows = db.query("SELECT l.*, u.full_name AS editor, (SELECT COUNT(*) FROM customer_documents d WHERE d.layout_id = l.id) "
                    "AS documents FROM document_layouts l LEFT JOIN users u ON u.id = l.updated_by ORDER BY l.name")
    return render_template("admin/layouts.html", rows=rows)


def _contract_sample(customer_id: int | None) -> dict:
    cust = None
    if customer_id:
        cust = db.query("SELECT * FROM customers WHERE id = %s", (customer_id,), one=True)
    if cust is None:
        cust = db.query("SELECT * FROM customers ORDER BY id LIMIT 1", one=True)
    contact = samples.customer_contact(cust["id"])
    o = samples.org()
    return {"customer": {"name": cust["name"], "account_number": cust["account_number"], "city": cust["city"],
                         "address_line1": cust["address_line1"], "postcode": cust["postcode"],
                         "contact_name": contact["full_name"] if contact else ""},
            "contract": {"number": f"MSA-{cust['account_number'][4:]}-26", "start_date": (date.today() + timedelta(days=14)).strftime("%d %b %Y"),
                         "term_months": 24, "value": f"{float(cust['credit_limit']) * 2.4:,.2f}", "currency": "GBP"},
            "org": {"name": o["name"], "legal_name": o["legal_name"], "address": o["address"]}}


def _layout_page(layout: dict, source: str, preview=None, status: int = 200):
    customers = db.query("SELECT id, name FROM customers WHERE status = 'active' ORDER BY name")
    raw = request.form.get("sample_customer") or ""
    return render_template("admin/layout.html", layout=layout, source=source, preview=preview, customers=customers,
                           sample_customer=int(raw) if raw.isdigit() else None), status


@bp.get("/templates/<int:layout_id>")
@permission_required("layouts.edit")
def layout(layout_id: int):
    lay = get_or_404("SELECT * FROM document_layouts WHERE id = %s", (layout_id,))
    return _layout_page(lay, lay["source"])


@bp.post("/templates/<int:layout_id>/preview")
@permission_required("layouts.edit")
def layout_preview(layout_id: int):
    lay = get_or_404("SELECT * FROM document_layouts WHERE id = %s", (layout_id,))
    source = form_text("source", 20000)
    raw = request.form.get("sample_customer") or ""
    res = workers.call("layout.preview", {"source": source, "sample": _contract_sample(int(raw) if raw.isdigit() else None)},
                       inputs={"source": source}, actor=g.user["username"], request_ref=lay["key"])
    audit.record("document_layout.previewed", "document_layout", layout_id)
    return _layout_page(lay, source, preview=res)


@bp.post("/templates/<int:layout_id>")
@permission_required("layouts.edit")
def layout_save(layout_id: int):
    lay = get_or_404("SELECT * FROM document_layouts WHERE id = %s", (layout_id,))
    source = form_text("source", 20000)
    if not source.strip():
        flash("A layout cannot be empty.", "error")
        return _layout_page(lay, source, status=400)
    db.execute("UPDATE document_layouts SET source = %s, version = version + 1, updated_by = %s, updated_at = now() "
               "WHERE id = %s", (source, g.user["id"], layout_id))
    audit.record("document_layout.updated", "document_layout", layout_id)
    flash(f"“{lay['name']}” saved as version {lay['version'] + 1}.", "success")
    return redirect(url_for("admin.layout", layout_id=layout_id))


# ----------------------------------------------------------------------------- automation
@bp.get("/automation")
@permission_required("automation.view")
def automations():
    rows = db.query("SELECT a.*, c.full_name AS creator, p.full_name AS approver, (SELECT COUNT(*) FROM automation_runs r "
                    "WHERE r.automation_id = a.id) AS runs, (SELECT MAX(finished_at) FROM automation_runs r WHERE "
                    "r.automation_id = a.id) AS last_run FROM automations a LEFT JOIN users c ON c.id = a.created_by "
                    "LEFT JOIN users p ON p.id = a.approved_by ORDER BY a.name")
    return render_template("admin/automations.html", rows=rows)


def _automation(automation_id: int) -> dict:
    return get_or_404("SELECT a.*, c.full_name AS creator, p.full_name AS approver FROM automations a LEFT JOIN users c ON "
                      "c.id = a.created_by LEFT JOIN users p ON p.id = a.approved_by WHERE a.id = %s", (automation_id,))


def _automation_page(a: dict | None, script: str, lint=None, status: int = 200):
    runs = db.query("SELECT * FROM automation_runs WHERE automation_id = %s ORDER BY queued_at DESC, id DESC LIMIT 15",
                    (a["id"],)) if a else []
    return render_template("admin/automation.html", a=a, script=script, lint=lint, runs=runs, triggers=TRIGGERS), status


@bp.get("/automation/new")
@permission_required("automation.edit")
def automation_new():
    return _automation_page(None, "log(`Payment received for ${record.invoice_number}`);\nactions.tag('paid-in-full');\n")


@bp.post("/automation")
@permission_required("automation.edit")
def automation_create():
    name = (request.form.get("name") or "").strip()[:120]
    trigger = request.form.get("trigger_event", "invoice.paid")
    script = form_text("script", 8000)
    if not name or not script.strip() or trigger not in TRIGGERS:
        flash("An automation needs a name, a trigger and a script.", "error")
        return _automation_page(None, script, status=400)
    row = db.execute("INSERT INTO automations (name, description, trigger_event, script, status, created_by) VALUES "
                     "(%s, %s, %s, %s, 'draft', %s) RETURNING id",
                     (name, (request.form.get("description") or "").strip()[:300], trigger, script, g.user["id"]),
                     returning=True)
    audit.record("automation.created", "automation", row["id"])
    flash(f"Automation “{name}” created as a draft.", "success")
    return redirect(url_for("admin.automation", automation_id=row["id"]))


@bp.get("/automation/<int:automation_id>")
@permission_required("automation.view")
def automation(automation_id: int):
    a = _automation(automation_id)
    return _automation_page(a, a["script"])


@bp.post("/automation/<int:automation_id>")
@permission_required("automation.edit")
def automation_save(automation_id: int):
    a = _automation(automation_id)
    script = form_text("script", 8000)
    if not script.strip():
        flash("The script cannot be empty.", "error")
        return _automation_page(a, script, status=400)
    new_status = "draft" if a["status"] in ("active", "pending_approval") else a["status"]
    db.execute("UPDATE automations SET script = %s, status = %s, approved_by = CASE WHEN %s = 'draft' THEN NULL ELSE "
               "approved_by END, updated_at = now() WHERE id = %s", (script, new_status, new_status, automation_id))
    audit.record("automation.updated", "automation", automation_id)
    msg = "Script saved."
    if a["status"] in ("active", "pending_approval"):
        msg += " The automation is back in draft and needs to be approved again."
    flash(msg, "success")
    return redirect(url_for("admin.automation", automation_id=automation_id))


@bp.post("/automation/<int:automation_id>/validate")
@permission_required("automation.edit")
def automation_validate(automation_id: int):
    a = _automation(automation_id)
    script = form_text("script", 8000)
    res = workers.call("automation.lint", {"script": script}, inputs={"script": script}, actor=g.user["username"],
                       request_ref=f"automation-{automation_id}")
    lint = ("success", "Script is valid.") if res.ok else ("error", res.message)
    return _automation_page(a, script, lint=lint)


@bp.post("/automation/<int:automation_id>/request-activation")
@permission_required("automation.edit")
def automation_request(automation_id: int):
    a = _automation(automation_id)
    if a["status"] not in ("draft", "paused"):
        flash("Only draft or paused automations can be submitted for approval.", "error")
    else:
        db.execute("UPDATE automations SET status = 'pending_approval', updated_at = now() WHERE id = %s", (automation_id,))
        audit.record("automation.activation_requested", "automation", automation_id)
        flash("Submitted for approval. An administrator will review it.", "success")
    return redirect(url_for("admin.automation", automation_id=automation_id))


@bp.post("/automation/<int:automation_id>/approve")
@permission_required("automation.approve")
def automation_approve(automation_id: int):
    a = _automation(automation_id)
    if a["status"] != "pending_approval":
        flash("This automation is not waiting for approval.", "error")
    else:
        db.execute("UPDATE automations SET status = 'active', approved_by = %s, approved_at = now(), updated_at = now() "
                   "WHERE id = %s", (g.user["id"], automation_id))
        audit.record("automation.approved", "automation", automation_id)
        flash(f"“{a['name']}” approved and active.", "success")
    return redirect(url_for("admin.automation", automation_id=automation_id))


@bp.post("/automation/<int:automation_id>/pause")
@permission_required("automation.edit")
def automation_pause(automation_id: int):
    a = _automation(automation_id)
    if a["status"] == "active":
        db.execute("UPDATE automations SET status = 'paused', updated_at = now() WHERE id = %s", (automation_id,))
        audit.record("automation.paused", "automation", automation_id)
        flash("Automation paused.", "success")
    return redirect(url_for("admin.automation", automation_id=automation_id))


@bp.get("/automation/<int:automation_id>/runs/<int:run_id>")
@permission_required("automation.view")
def automation_run(automation_id: int, run_id: int):
    a = _automation(automation_id)
    run = get_or_404("SELECT * FROM automation_runs WHERE id = %s AND automation_id = %s", (run_id, automation_id))
    return render_template("admin/run.html", a=a, run=run)


# ----------------------------------------------------------------------------- audit and settings
@bp.get("/audit", endpoint="audit")
@permission_required("audit.view")
def audit_log():
    q = (request.args.get("q") or "").strip()
    where, params = "TRUE", []
    if q:
        where = "(action ILIKE %s OR actor_name ILIKE %s OR entity_id ILIKE %s)"
        params = [f"%{q}%"] * 3
    rows, page, pages, total = paginate(f"SELECT COUNT(*) FROM audit_log WHERE {where}",
                                        f"SELECT * FROM audit_log WHERE {where} ORDER BY occurred_at DESC, id DESC", params)
    return render_template("admin/audit.html", rows=rows, page=page, pages=pages, total=total, q=q)


@bp.route("/settings", methods=["GET", "POST"])
@permission_required("settings.edit")
def settings():
    profile = db.setting("company_profile", {}) or {}
    keys = ["name", "legal_name", "address", "vat_number", "company_number", "website", "support_email", "phone"]
    if request.method == "POST":
        updated = {k: (request.form.get(k) or "").strip()[:200] for k in keys}
        db.execute("UPDATE settings SET value = %s WHERE key = 'company_profile'", (db.jsonb(updated),))
        audit.record("settings.updated", "settings", "company_profile")
        flash("Company profile saved.", "success")
        return redirect(url_for("admin.settings"))
    relay = db.setting("smtp_relay", {}) or {}
    invoice_defaults = db.setting("invoice_defaults", {}) or {}
    return render_template("admin/settings.html", profile=profile, keys=keys, relay=relay,
                           invoice_defaults=invoice_defaults)
