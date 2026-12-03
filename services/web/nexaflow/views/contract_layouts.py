"""Contract layouts: agreement layouts kept by the contract service; the contracts office countersigns approved ones."""
from __future__ import annotations

import re

from flask import Blueprint, flash, g, redirect, render_template, url_for

from .. import audit, workers
from ..auth import permission_required
from ._util import form_text

bp = Blueprint("contract_layouts", __name__, url_prefix="/contracts/layouts")
SIGNATURE = re.compile(r"^[0-9a-f]{64}$")
EXAMPLE = ("<h1>Master services agreement ${contract.number}</h1>\n"
           "<p>Between ${org.legal_name} and ${customer.name} (${customer.account_number}), from "
           "${contract.start_date} for ${contract.term_months} months.</p>\n"
           "<p>Contract value: ${contract.currency} ${contract.value}. Payment within ${contract.payment_days} days.</p>")


def _layouts():
    res = workers.call("contract_layout.list", {}, inputs={}, actor=g.user["username"], request_ref="contract-layouts")
    return (res.result.get("layouts") or []) if res.ok else None


def _page(form: dict, status: int = 200):
    return render_template("contract_layouts/index.html", layouts=_layouts(), example=EXAMPLE, form=form), status


@bp.get("")
@permission_required("layouts.edit")
def index():
    return _page({})


@bp.post("")
@permission_required("layouts.edit")
def upload():
    name = form_text("name", 120).strip()
    body = form_text("body", 20000)
    countersignature = form_text("countersignature", 200).strip().lower()
    form = {"name": name, "body": body, "countersignature": countersignature}
    problem = None
    if not name or not body.strip():
        problem = "A contract layout needs a name and a body."
    elif countersignature and not SIGNATURE.match(countersignature):
        problem = "The countersignature is 64 hexadecimal characters (HMAC-SHA256), or empty for a draft layout."
    if problem is None:
        res = workers.call("contract_layout.upload", {"name": name, "body": body, "countersignature": countersignature,
                                                      "uploaded_by": g.user["full_name"]},
                           inputs={"name": name, "body": body, "countersignature": countersignature},
                           actor=g.user["username"], request_ref="contract-layout-upload")
        if res.ok:
            audit.record("contract_layout.uploaded", "contract_layout", res.result.get("id"))
            kind = "countersigned" if res.result.get("countersigned") else "draft"
            flash(f"“{name}” uploaded as {res.result.get('id')} ({kind}).", "success")
            return redirect(url_for("contract_layouts.index"))
        problem = res.message
    flash(problem, "error")
    return _page(form, 400)
