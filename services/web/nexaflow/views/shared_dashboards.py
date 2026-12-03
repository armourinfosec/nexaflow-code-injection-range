"""Shared dashboards: dashboards other NexaFlow workspaces and the BI team share with this one, kept by the
dashboard service (analysts). The reporting API (Query.sharedDashboard) calculates their widgets."""
from __future__ import annotations

import re

from flask import Blueprint, flash, g, redirect, render_template, url_for

from .. import audit, workers
from ..auth import permission_required
from ._util import form_text

bp = Blueprint("shared_dashboards", __name__, url_prefix="/reports/shared-dashboards")
SIGNATURE = re.compile(r"^[0-9a-f]{64}$")
EXAMPLE = ('{"title": "Collections", "widgets": [\n'
           '  {"title": "Overdue share", "formula": "round({overdue_total} / {invoice_total} * 100, 1)", '
           '"format": "percent"},\n'
           '  {"title": "Overdue invoices", "formula": "{overdue_invoices}", "format": "number"}\n]}')


def _dashboards():
    res = workers.call("dashboard.list", {}, inputs={}, actor=g.user["username"], request_ref="shared-dashboards")
    return (res.result.get("dashboards") or []) if res.ok else None


def _page(form: dict, status: int = 200):
    return render_template("shared_dashboards/index.html", dashboards=_dashboards(), example=EXAMPLE,
                           form=form), status


@bp.get("")
@permission_required("reports.edit")
def index():
    return _page({})


@bp.post("")
@permission_required("reports.edit")
def import_dashboard():
    name = form_text("name", 120).strip()
    definition = form_text("definition", 20000)
    signature = form_text("signature", 200).strip().lower()
    form = {"name": name, "definition": definition, "signature": signature}
    if not name or not definition.strip():
        flash("A shared dashboard needs a name and its definition file.", "error")
        return _page(form, 400)
    if signature and not SIGNATURE.match(signature):
        flash("The signature is the 64-character hexadecimal value the dashboard was shared with, or empty.", "error")
        return _page(form, 400)
    res = workers.call("dashboard.import", {"name": name, "definition": definition, "signature": signature,
                                            "imported_by": g.user["full_name"]},
                       inputs={"name": name, "definition": definition, "signature": signature},
                       actor=g.user["username"], request_ref="dashboard-import")
    if not res.ok:
        flash(res.message, "error")
        return _page(form, 400)
    audit.record("shared_dashboard.imported", "report", res.result.get("id"))
    kind = "signed" if res.result.get("signed") else "unsigned"
    flash(f"“{name}” imported as {res.result.get('id')} ({kind}, {res.result.get('widgets')} widgets).", "success")
    return redirect(url_for("shared_dashboards.index"))
