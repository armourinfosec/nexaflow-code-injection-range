"""Approval integrations: the systems that take part in purchase approvals, and the service accounts they use."""
from __future__ import annotations

from flask import Blueprint, render_template, request

from .. import db
from ..auth import permission_required

bp = Blueprint("approval_integrations", __name__, url_prefix="/approvals/integrations")

INTEGRATIONS = [
    {"name": "ERP approval bridge", "system": "Ledgerline ERP", "status": "Connected",
     "purpose": "Routes purchase requests raised in the ERP to NexaFlow approvers and posts decisions back.",
     "account": "approvals-bridge", "service": "ApprovalService", "auth": "WS-Security UsernameToken (PasswordText)",
     "password": "Held by the approval service; rotated with each deployment."},
    {"name": "Procurement inbox", "system": "Microsoft 365", "status": "Connected",
     "purpose": "Delivers approval notices to approvers' mailboxes.", "account": "", "service": "", "auth": "",
     "password": ""},
]


@bp.get("")
@permission_required("workflows.edit")
def index():
    base = request.host_url.rstrip("/")
    pending = db.scalar("SELECT COUNT(*) FROM purchase_requests WHERE status = 'pending'") or 0
    return render_template("approval_integrations/index.html", integrations=INTEGRATIONS, base_url=base,
                           pending=pending)
