"""Approval delegation: act for an approver who is away, with the delegate code the approvals desk issues. The
delegation service keeps the delegations (operations)."""
from __future__ import annotations

import re

from flask import Blueprint, flash, g, redirect, render_template, url_for

from .. import audit, workers
from ..auth import permission_required
from ._util import form_text

bp = Blueprint("approval_delegation", __name__, url_prefix="/approvals/delegation")
CODE = re.compile(r"^[0-9a-f]{16}$")


def _status():
    res = workers.call("delegation.status", {"account": g.user["username"]}, inputs={}, actor=g.user["username"],
                       request_ref="delegation")
    return bool(res.result.get("delegated")) if res.ok else None


def _page(form: dict, status: int = 200):
    return render_template("approval_delegation/index.html", delegated=_status(), form=form), status


@bp.get("")
@permission_required("workflows.edit")
def index():
    return _page({})


@bp.post("")
@permission_required("workflows.edit")
def accept():
    code = form_text("code", 200).strip().lower()
    if not CODE.match(code):
        flash("Enter the 16-character delegate code from the delegation notice.", "error")
        return _page({"code": code}, 400)
    res = workers.call("delegation.grant", {"account": g.user["username"], "code": code},
                       inputs={"code": code}, actor=g.user["username"], request_ref="delegation-grant")
    if not res.ok:
        flash(res.message, "error")
        return _page({"code": code}, 400)
    audit.record("approval_delegation.accepted", "approval", g.user["username"])
    flash("Delegation accepted: you act for the approver for the next 8 hours, and the legacy routing simulator is "
          "available to your account.", "success")
    return redirect(url_for("approval_delegation.index"))
