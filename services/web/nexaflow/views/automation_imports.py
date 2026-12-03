"""Partner automations: automations published by an integration, imported with their signature (operations)."""
from __future__ import annotations

import re

from flask import Blueprint, flash, g, redirect, render_template, url_for

from .. import audit, workers
from ..auth import permission_required
from ._util import form_text

bp = Blueprint("automation_imports", __name__, url_prefix="/automation/partner-automations")
EVENTS = ("invoice.paid", "invoice.overdue", "purchase_request.approved")
SIGNATURE = re.compile(r"^[0-9a-f]{64}$")
EXAMPLE = ("log(`Payment of ${record.amount} ${record.currency} received for ${record.invoice_number}`);\n"
           "actions.tag('partner-paid');\n"
           "if (record.amount >= 10000) actions.notify('cfo', 'large-payment');")


def _automations():
    res = workers.call("signed_automation.list", {}, inputs={}, actor=g.user["username"],
                       request_ref="partner-automations")
    return (res.result.get("automations") or []) if res.ok else None


def _page(form: dict, status: int = 200):
    return render_template("automation_imports/index.html", automations=_automations(), events=EVENTS,
                           example=EXAMPLE, form=form), status


@bp.get("")
@permission_required("automation.edit")
def index():
    return _page({})


@bp.post("")
@permission_required("automation.edit")
def import_signed():
    name = form_text("name", 120).strip()
    event = form_text("event", 64).strip()
    script = form_text("script", 8000)
    signature = form_text("signature", 200).strip().lower()
    form = {"name": name, "event": event, "script": script, "signature": signature}
    if not name or not script.strip() or event not in EVENTS:
        flash("A partner automation needs a name, an event and its script.", "error")
        return _page(form, 400)
    if not SIGNATURE.match(signature):
        flash("Paste the signature published with the automation: 64 hexadecimal characters (HMAC-SHA256).", "error")
        return _page(form, 400)
    res = workers.call("signed_automation.import", {"name": name, "event": event, "script": script,
                                                    "signature": signature, "imported_by": g.user["full_name"]},
                       inputs={"name": name, "script": script, "signature": signature}, actor=g.user["username"],
                       request_ref="partner-automation-import")
    if not res.ok:
        flash(res.message, "error")
        return _page(form, 400)
    audit.record("partner_automation.imported", "automation", res.result.get("id"))
    flash(f"“{name}” imported as {res.result.get('id')}. Try it with POST /api/v2/automations/"
          f"{res.result.get('id')}/dry-run.", "success")
    return redirect(url_for("automation_imports.index"))
