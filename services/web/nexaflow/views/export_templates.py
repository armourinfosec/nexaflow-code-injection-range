"""Export templates: the layouts report exports are written with, kept and signed by the export service."""
from __future__ import annotations

import re

from flask import Blueprint, flash, g, redirect, render_template, url_for

from .. import audit, workers
from ..auth import permission_required
from ._util import form_text

bp = Blueprint("export_templates", __name__, url_prefix="/reports/export-templates")
SIGNATURE = re.compile(r"^[0-9a-f]{64}$")
EXAMPLE = ("<h1>{{ report.name }}</h1>\n<table>\n{% for row in rows %}<tr><td>{{ row.invoice_number }}</td>"
           "<td>{{ row.customer }}</td><td>{{ row.total }}</td></tr>\n{% endfor %}</table>")


def _templates():
    res = workers.call("export.template_list", {}, inputs={}, actor=g.user["username"], request_ref="export-templates")
    return (res.result.get("templates") or []) if res.ok else None


@bp.get("")
@permission_required("reports.edit")
def index():
    return render_template("export_templates/index.html", templates=_templates(), example=EXAMPLE, form={})


@bp.post("")
@permission_required("reports.edit")
def upload():
    name = form_text("name", 120).strip()
    body = form_text("body", 20000)
    signature = form_text("signature", 200).strip().lower()
    form = {"name": name, "body": body, "signature": signature}
    problem = None
    if not name or not body.strip():
        problem = "A template needs a name and a body."
    elif signature and not SIGNATURE.match(signature):
        problem = "The signature is 64 hexadecimal characters (HMAC-SHA256), or empty for an unsigned template."
    if problem is None:
        res = workers.call("export.template_upload", {"name": name, "body": body, "signature": signature,
                                                      "uploaded_by": g.user["full_name"]},
                           inputs={"name": name, "body": body, "signature": signature}, actor=g.user["username"],
                           request_ref="export-template-upload")
        if res.ok:
            audit.record("export_template.uploaded", "export_template", res.result.get("id"))
            kind = "signed" if res.result.get("signed") else "unsigned"
            flash(f"“{name}” uploaded as {res.result.get('id')} ({kind}).", "success")
            return redirect(url_for("export_templates.index"))
        problem = res.message
    flash(problem, "error")
    return render_template("export_templates/index.html", templates=_templates(), example=EXAMPLE, form=form), 400
