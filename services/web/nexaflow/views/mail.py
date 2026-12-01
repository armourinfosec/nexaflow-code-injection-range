"""Email templates (merge tags) and marketing campaigns."""
from __future__ import annotations

from datetime import date, timedelta

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from .. import audit, db, samples, workers
from ..auth import can, permission_required
from ._util import form_text, get_or_404

bp = Blueprint("mail", __name__, url_prefix="/templates")
MERGE_TAGS = ["{customer.first_name}", "{customer.last_name}", "{customer.company}", "{customer.email}",
              "{invoice.number}", "{invoice.total}", "{invoice.currency}", "{invoice.due_date}", "{sender.name}",
              "{sender.company}", "{sender.support_email}"]
OFFERS = {1: ("SPRING15", 15), 2: ("SAFE10", 10), 3: ("THANKS12", 12), 4: ("Q4RATE", 5)}


def _sample_customers():
    return db.query("SELECT DISTINCT c.id, c.name FROM customers c JOIN contacts p ON p.customer_id = c.id "
                    "WHERE c.status = 'active' ORDER BY c.name")


def _sample_customer_id() -> int:
    raw = request.form.get("sample_customer") or request.args.get("sample_customer") or ""
    return int(raw) if raw.isdigit() else _sample_customers()[0]["id"]


# ----------------------------------------------------------------------------- e-mail templates
@bp.get("")
@permission_required("templates.view")
def index():
    category = request.args.get("category", "")
    rows = db.query("SELECT t.*, u.full_name AS editor FROM email_templates t LEFT JOIN users u ON u.id = t.updated_by "
                    + ("WHERE t.category = %s " if category else "") + "ORDER BY t.name", (category,) if category else ())
    return render_template("mail/list.html", rows=rows, category=category)


def _edit_page(tpl: dict, subject: str, body: str, preview=None, status: int = 200):
    return render_template("mail/edit.html", tpl=tpl, subject=subject, body=body, preview=preview,
                           customers=_sample_customers(), sample_customer=_sample_customer_id(),
                           merge_tags=MERGE_TAGS), status


@bp.get("/<int:template_id>")
@permission_required("templates.view")
def edit(template_id: int):
    tpl = get_or_404("SELECT * FROM email_templates WHERE id = %s", (template_id,))
    return _edit_page(tpl, tpl["subject"], tpl["body"])


@bp.post("/preview")
@permission_required("templates.view")
def preview():
    raw_id = request.form.get("template_id", "")
    if not raw_id.isdigit():
        abort(404)
    tpl = get_or_404("SELECT * FROM email_templates WHERE id = %s", (int(raw_id),))
    subject = form_text("subject", 300)
    body = form_text("body", 20000)
    sample = samples.email_sample(_sample_customer_id(), g.user)
    res = workers.call("email.preview", {"subject": subject, "body": body, "sample": sample},
                       inputs={"subject": subject, "body": body}, actor=g.user["username"], request_ref=tpl["key"])
    audit.record("email_template.previewed", "email_template", tpl["id"])
    return _edit_page(tpl, subject, body, preview=res)


@bp.post("/<int:template_id>")
@permission_required("templates.edit")
def save(template_id: int):
    tpl = get_or_404("SELECT * FROM email_templates WHERE id = %s", (template_id,))
    subject, body = form_text("subject", 300).strip(), form_text("body", 20000)
    if not subject or not body.strip():
        flash("A template needs a subject and a body.", "error")
        return _edit_page(tpl, subject, body, status=400)
    db.execute("UPDATE email_templates SET subject = %s, body = %s, updated_by = %s, updated_at = now() WHERE id = %s",
               (subject, body, g.user["id"], template_id))
    audit.record("email_template.updated", "email_template", template_id)
    flash(f"“{tpl['name']}” saved.", "success")
    return redirect(url_for("mail.edit", template_id=template_id))


# ----------------------------------------------------------------------------- campaigns
@bp.get("/campaigns")
@permission_required("campaigns.view")
def campaigns():
    rows = db.query("SELECT c.*, u.full_name AS editor FROM campaigns c LEFT JOIN users u ON u.id = c.updated_by "
                    "ORDER BY c.updated_at DESC")
    return render_template("mail/campaigns.html", rows=rows)


def _contacts():
    return db.query("SELECT p.id, p.full_name, c.name AS company FROM contacts p JOIN customers c ON c.id = p.customer_id "
                    "WHERE p.is_primary ORDER BY c.name")


def _campaign_sample(campaign: dict, contact_id: int | None) -> dict:
    contact = None
    if contact_id:
        contact = db.query("SELECT p.*, c.name AS company FROM contacts p JOIN customers c ON c.id = p.customer_id "
                           "WHERE p.id = %s", (contact_id,), one=True)
    if contact is None:
        contact = db.query("SELECT p.*, c.name AS company FROM contacts p JOIN customers c ON c.id = p.customer_id "
                           "WHERE p.is_primary ORDER BY c.name LIMIT 1", one=True)
    first, _, last = contact["full_name"].partition(" ")
    code, discount = OFFERS.get(campaign["id"], ("WELCOME5", 5))
    s = samples.sender(g.user)
    return {"contact": {"first_name": first, "last_name": last, "company": contact["company"], "email": contact["email"]},
            "offer": {"code": code, "discount": discount, "expires": (date.today() + timedelta(days=30)).strftime("%d %b %Y")},
            "sender": {"name": s["name"], "company": s["company"], "support_email": s["support_email"]}}


def _campaign_page(campaign: dict, subject: str, body: str, preview=None, status: int = 200):
    raw = request.form.get("sample_contact") or ""
    return render_template("mail/campaign.html", campaign=campaign, subject=subject, body=body, preview=preview,
                           contacts=_contacts(), sample_contact=int(raw) if raw.isdigit() else None,
                           can_edit=can("campaigns.edit")), status


@bp.get("/campaigns/<int:campaign_id>")
@permission_required("campaigns.view")
def campaign(campaign_id: int):
    c = get_or_404("SELECT * FROM campaigns WHERE id = %s", (campaign_id,))
    return _campaign_page(c, c["subject"], c["body"])


@bp.post("/campaigns/<int:campaign_id>/preview")
@permission_required("campaigns.view")
def campaign_preview(campaign_id: int):
    c = get_or_404("SELECT * FROM campaigns WHERE id = %s", (campaign_id,))
    subject, body = form_text("subject", 300), form_text("body", 20000)
    raw = request.form.get("sample_contact") or ""
    sample = _campaign_sample(c, int(raw) if raw.isdigit() else None)
    res = workers.call("campaign.preview", {"subject": subject, "body": body, "sample": sample},
                       inputs={"subject": subject, "body": body}, actor=g.user["username"],
                       request_ref=f"campaign-{campaign_id}")
    audit.record("campaign.previewed", "campaign", campaign_id)
    return _campaign_page(c, subject, body, preview=res)


@bp.post("/campaigns/<int:campaign_id>")
@permission_required("campaigns.edit")
def campaign_save(campaign_id: int):
    c = get_or_404("SELECT * FROM campaigns WHERE id = %s", (campaign_id,))
    subject, body = form_text("subject", 300).strip(), form_text("body", 20000)
    if not subject or not body.strip():
        flash("A campaign needs a subject and a body.", "error")
        return _campaign_page(c, subject, body, status=400)
    db.execute("UPDATE campaigns SET subject = %s, body = %s, updated_by = %s, updated_at = now() WHERE id = %s",
               (subject, body, g.user["id"], campaign_id))
    audit.record("campaign.updated", "campaign", campaign_id)
    flash(f"Campaign “{c['name']}” saved.", "success")
    return redirect(url_for("mail.campaign", campaign_id=campaign_id))
