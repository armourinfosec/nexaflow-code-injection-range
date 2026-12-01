"""Pricing rules: discount formulas applied to quotes and invoices."""
from __future__ import annotations

from decimal import Decimal, InvalidOperation

from flask import Blueprint, flash, g, redirect, render_template, request, url_for

from .. import audit, db, workers
from ..auth import permission_required
from ._util import form_text, get_or_404

bp = Blueprint("pricing", __name__, url_prefix="/pricing")
SEGMENTS = ["Standard", "Silver", "Gold", "Strategic"]
REGIONS = ["Midlands", "North", "Scotland", "South East"]
SCOPES = ["all", "segment", "region", "product"]


@bp.get("/rules")
@permission_required("pricing.view")
def index():
    rows = db.query("SELECT p.*, u.full_name AS editor FROM pricing_rules p LEFT JOIN users u ON u.id = p.updated_by "
                    "ORDER BY p.priority")
    return render_template("pricing/list.html", rows=rows)


def _quote_from_form() -> dict:
    def num(name, default):
        try:
            return float(Decimal(request.form.get(name, default)))
        except (InvalidOperation, ValueError):
            return float(default)
    segment = request.form.get("segment", "Gold")
    region = request.form.get("region", "North")
    return {"subtotal": num("subtotal", "12500"), "quantity": int(num("quantity", "60")),
            "customer": {"segment": segment if segment in SEGMENTS else "Standard",
                         "region": region if region in REGIONS else "North", "years": int(num("years", "4"))}}


def _rule_page(rule: dict | None, formula: str, quote: dict | None = None, outcome=None, status: int = 200):
    quote = quote or {"subtotal": 12500.0, "quantity": 60, "customer": {"segment": "Gold", "region": "North", "years": 4}}
    return render_template("pricing/rule.html", rule=rule, formula=formula, quote=quote, outcome=outcome,
                           segments=SEGMENTS, regions=REGIONS, scopes=SCOPES), status


@bp.get("/rules/<int:rule_id>")
@permission_required("pricing.view")
def rule(rule_id: int):
    r = get_or_404("SELECT * FROM pricing_rules WHERE id = %s", (rule_id,))
    return _rule_page(r, r["formula"])


@bp.get("/rules/new")
@permission_required("pricing.edit")
def new():
    return _rule_page(None, "subtotal * 0.05 if customer.segment == 'Gold' else 0")


def _test(rule: dict | None):
    formula = form_text("formula", 500).strip()
    quote = _quote_from_form()
    res = workers.call("pricing.test", {"formula": formula, "quote": quote}, inputs={"formula": formula},
                       actor=g.user["username"], request_ref=f"pricing-rule-{rule['id']}" if rule else "pricing-rule-new")
    audit.record("pricing_rule.tested", "pricing_rule", rule["id"] if rule else None)
    if res.ok and res.result.get("numeric"):
        value = Decimal(str(res.result.get("value") or 0)).quantize(Decimal("0.01"))
        outcome = ("ok", f"Discount: £{value:,.2f}",
                   f"On a £{quote['subtotal']:,.2f} quote the customer pays £{Decimal(str(quote['subtotal'])) - value:,.2f} before VAT.")
    elif res.ok:
        outcome = ("bad", f"Rule returned a non-numeric value: {res.result.get('value')}",
                   "Pricing rules must return an amount.")
    else:
        outcome = ("error", res.message, None)
    return _rule_page(rule, formula, quote, outcome)


@bp.post("/rules/<int:rule_id>/test")
@permission_required("pricing.edit")
def rule_test(rule_id: int):
    return _test(get_or_404("SELECT * FROM pricing_rules WHERE id = %s", (rule_id,)))


@bp.post("/rules/new/test")
@permission_required("pricing.edit")
def new_test():
    return _test(None)


@bp.post("/rules/<int:rule_id>")
@permission_required("pricing.edit")
def rule_save(rule_id: int):
    r = get_or_404("SELECT * FROM pricing_rules WHERE id = %s", (rule_id,))
    formula = form_text("formula", 500).strip()
    if not formula:
        flash("Enter a formula.", "error")
        return _rule_page(r, formula, status=400)
    db.execute("UPDATE pricing_rules SET formula = %s, enabled = %s, updated_by = %s, updated_at = now() WHERE id = %s",
               (formula, request.form.get("enabled") == "on", g.user["id"], rule_id))
    audit.record("pricing_rule.updated", "pricing_rule", rule_id)
    flash(f"“{r['name']}” saved.", "success")
    return redirect(url_for("pricing.rule", rule_id=rule_id))


@bp.post("/rules")
@permission_required("pricing.edit")
def create():
    name = (request.form.get("name") or "").strip()[:120]
    formula = form_text("formula", 500).strip()
    scope = request.form.get("scope", "all")
    if not name or not formula:
        flash("A rule needs a name and a formula.", "error")
        return _rule_page(None, formula, status=400)
    row = db.execute("INSERT INTO pricing_rules (name, scope, scope_value, formula, priority, updated_by) VALUES "
                     "(%s, %s, %s, %s, 100, %s) RETURNING id",
                     (name, scope if scope in SCOPES else "all", (request.form.get("scope_value") or "").strip()[:40] or None,
                      formula, g.user["id"]), returning=True)
    audit.record("pricing_rule.created", "pricing_rule", row["id"])
    flash(f"“{name}” created.", "success")
    return redirect(url_for("pricing.rule", rule_id=row["id"]))
