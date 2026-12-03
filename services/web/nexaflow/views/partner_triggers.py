"""Partner triggers: scripts a connected integration runs on NexaFlow events, kept by the trigger service."""
from __future__ import annotations

import re

from flask import Blueprint, flash, g, redirect, render_template, url_for

from .. import audit, workers
from ..auth import permission_required
from ._util import form_text

bp = Blueprint("partner_triggers", __name__, url_prefix="/automation/partner-triggers")
EVENTS = ("invoice.paid", "invoice.overdue", "purchase_request.approved")
SECRET = re.compile(r"^[0-9a-f]{8,64}$")
EXAMPLE = ("log(`Payment of ${record.amount} ${record.currency} received for ${record.invoice_number}`);\n"
           "actions.tag('erp-paid');\n"
           "if (record.amount >= 10000) actions.notify('cfo', 'large-payment');")


def _triggers():
    res = workers.call("trigger.list", {}, inputs={}, actor=g.user["username"], request_ref="partner-triggers")
    return (res.result.get("triggers") or []) if res.ok else None


def _page(form: dict, status: int = 200):
    return render_template("partner_triggers/index.html", triggers=_triggers(), events=EVENTS, example=EXAMPLE,
                           form=form), status


@bp.get("")
@permission_required("automation.edit")
def index():
    return _page({})


@bp.post("")
@permission_required("automation.edit")
def register():
    name = form_text("name", 120).strip()
    event = form_text("event", 64).strip()
    script = form_text("script", 8000)
    secret = form_text("secret", 200).strip().lower()
    form = {"name": name, "event": event, "script": script, "secret": secret}
    if not name or not script.strip() or event not in EVENTS:
        flash("A partner trigger needs a name, an event and its script.", "error")
        return _page(form, 400)
    if secret and not SECRET.match(secret):
        flash("The webhook secret is the hexadecimal value from the integration's settings, or empty.", "error")
        return _page(form, 400)
    res = workers.call("trigger.register", {"name": name, "event": event, "script": script, "secret": secret,
                                            "registered_by": g.user["full_name"]},
                       inputs={"name": name, "event": event, "script": script, "secret": secret},
                       actor=g.user["username"], request_ref="partner-trigger-register")
    if not res.ok:
        flash(res.message, "error")
        return _page(form, 400)
    audit.record("partner_trigger.registered", "automation", res.result.get("id"))
    kind = "verified" if res.result.get("verified") else "unverified"
    flash(f"“{name}” registered as {res.result.get('id')} ({kind}).", "success")
    return redirect(url_for("partner_triggers.index"))
