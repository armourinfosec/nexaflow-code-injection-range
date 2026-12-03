"""Agent signature: the signature the helpdesk adds under a support agent's replies, previewed by the helpdesk
integration service before the helpdesk picks it up (support agents)."""
from __future__ import annotations

from flask import Blueprint, g, render_template

from .. import audit, workers
from ..auth import permission_required
from ._util import form_text

bp = Blueprint("agent_signature", __name__, url_prefix="/support/signature")

HELPDESK = {"name": "Brightdesk", "portal": "https://help.kestrelridge.example", "client_id": "nexaflow-helpdesk",
            "status": "connected", "api_url": "/graphql", "header": "X-Integration-Token", "scope": "reply_templates"}
DEFAULT_SIGNATURE = ("<p><strong>{{ agent.full_name }}</strong><br>{{ agent.title }} · {{ org.name }}<br>\n"
                     "<a href=\"{{ helpdesk.portal }}\">{{ helpdesk.name }} help centre</a></p>")


def _agent() -> dict:
    user = g.user
    return {"full_name": user["full_name"], "first_name": user["full_name"].split(" ")[0],
            "title": user.get("title") or "Customer Success", "email": user["email"], "team": "Customer Success"}


def _page(template: str, preview=None, status: int = 200):
    return render_template("agent_signature/index.html", helpdesk=HELPDESK, template=template, preview=preview,
                           agent=_agent()), status


@bp.get("")
@permission_required("support.edit")
def index():
    return _page(DEFAULT_SIGNATURE)


@bp.post("/preview")
@permission_required("support.edit")
def preview():
    template = form_text("signature", 4000)
    res = workers.call("helpdesk.signature_preview", {"template": template, "agent": _agent()},
                       inputs={"signature": template}, actor=g.user["username"], request_ref="agent-signature")
    audit.record("agent_signature.previewed", "user", g.user["id"])
    return _page(template, res)
