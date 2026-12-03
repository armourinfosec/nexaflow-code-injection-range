"""Partner portal: the distributor portal's welcome message and its OAuth client (marketing)."""
from __future__ import annotations

from flask import Blueprint, g, render_template

from .. import audit, workers
from ..auth import permission_required
from ._util import form_text

bp = Blueprint("partner_portal", __name__, url_prefix="/partner-portal")

PORTAL = {"name": "Kestrel Ridge Partner Portal", "url": "https://partners.kestrelridge.example",
          "support_email": "partners@kestrelridge.example", "client_id": "kr-partner-portal",
          "token_url": "/api/v2/oauth/token", "scope": "partner.quotes", "api_url": "/api/v2/partner"}
SAMPLE_PARTNER = {"company": "Northgate Building Supplies", "contact_name": "Ruth Okonjo", "tier": "Gold"}
DEFAULT_WELCOME = (
    "<h2>Welcome to {{ portal.name }}</h2>\n"
    "<p>Hello {{ partner.contact_name }}, the {{ partner.tier }} partner account of {{ partner.company }} is "
    "ready.</p>\n"
    "<p>Price lists and quote simulation are available in the portal and through the partner API. "
    "Questions? Write to {{ portal.support_email }}.</p>")


def _page(template: str, preview=None, status: int = 200):
    return render_template("partner_portal/index.html", portal=PORTAL, template=template, preview=preview,
                           partner=SAMPLE_PARTNER), status


@bp.get("")
@permission_required("campaigns.edit")
def index():
    return _page(DEFAULT_WELCOME)


@bp.post("/preview")
@permission_required("campaigns.edit")
def preview():
    template = form_text("welcome_template", 4000)
    res = workers.call("portal.welcome_preview", {"template": template, "partner": SAMPLE_PARTNER},
                       inputs={"welcome_template": template}, actor=g.user["username"], request_ref="partner-portal")
    audit.record("partner_portal.previewed", "partner_portal", PORTAL["client_id"])
    return _page(template, res)
