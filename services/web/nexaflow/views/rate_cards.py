"""Partner rate cards: distributor price tiers and discount formulas, kept by the rating service (finance)."""
from __future__ import annotations

from flask import Blueprint, flash, g, redirect, render_template, url_for

from .. import audit, workers
from ..auth import permission_required
from ._util import form_text

bp = Blueprint("rate_cards", __name__, url_prefix="/pricing/rate-cards")
EXAMPLE = ("partner_code,partner_key,tier,min_quantity,discount_formula\n"
           "KRP-NORD,<partner key>,Standard,0,0\n"
           "KRP-NORD,<partner key>,Volume,100,subtotal * 0.04\n"
           "KRP-NORD,<partner key>,Pallet,500,subtotal * 0.07 if customer.years >= 2 else subtotal * 0.05")


def _cards():
    res = workers.call("rate_card.list", {}, inputs={}, actor=g.user["username"], request_ref="rate-cards")
    return res.result if res.ok else None


def _page(form: dict, status: int = 200):
    data = _cards()
    return render_template("rate_cards/index.html", cards=None if data is None else data.get("cards") or [],
                           partners=[] if data is None else data.get("partners") or [], example=EXAMPLE,
                           form=form), status


@bp.get("")
@permission_required("pricing.edit")
def index():
    return _page({})


@bp.post("")
@permission_required("pricing.edit")
def import_card():
    name = form_text("name", 120).strip()
    csv_text = form_text("csv", 20000)
    form = {"name": name, "csv": csv_text}
    if not name or not csv_text.strip():
        flash("A rate card needs a name and its CSV file.", "error")
        return _page(form, 400)
    res = workers.call("rate_card.import", {"name": name, "csv": csv_text, "imported_by": g.user["full_name"]},
                       inputs={"name": name, "csv": csv_text}, actor=g.user["username"], request_ref="rate-card-import")
    if not res.ok:
        flash(res.message, "error")
        return _page(form, 400)
    audit.record("rate_card.imported", "rate_card", res.result.get("id"))
    flash(f"“{name}” imported as {res.result.get('id')} ({res.result.get('tiers')} tiers for "
          f"{res.result.get('partner_code')}).", "success")
    return redirect(url_for("rate_cards.index"))
