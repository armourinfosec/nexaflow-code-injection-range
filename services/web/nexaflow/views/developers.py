"""Developers: the REST API, its documents, the JavaScript client and the signed-in user's API key."""
from __future__ import annotations

from flask import Blueprint, g, render_template, request

from ..api.keys import api_key
from ..auth import login_required

bp = Blueprint("developers", __name__)


@bp.get("/developers")
@login_required
def index():
    base = request.host_url.rstrip("/")
    return render_template("developers.html", api_key=api_key(g.user["username"]), base_url=base)
