"""Invoices: list, create, edit notes, preview, send and record payments."""
from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation

from flask import Blueprint, flash, g, redirect, render_template, request, url_for

from .. import audit, db, samples, workers
from ..auth import can, permission_required
from ._util import form_text, get_or_404, paginate

bp = Blueprint("invoices", __name__, url_prefix="/invoices")
STATUSES = {"all": None, "open": ("sent", "overdue"), "overdue": ("overdue",), "sent": ("sent",), "paid": ("paid",),
            "draft": ("draft",), "void": ("void",)}
METHODS = ["BACS", "Direct Debit", "Card", "CHAPS", "Cheque"]


def _load(number: str) -> dict:
    return get_or_404("SELECT b.*, i.subtotal, i.tax_total, i.discount_total, i.customer_note, i.terms, i.po_reference, "
                      "i.created_at, i.updated_at, i.created_by FROM v_invoice_balances b JOIN invoices i ON i.id = b.id "
                      "WHERE b.invoice_number = %s", (number,))


def _context(inv: dict) -> dict:
    return {
        "inv": inv,
        "customer": db.query("SELECT * FROM customers WHERE id = %s", (inv["customer_id"],), one=True),
        "lines": db.query("SELECT * FROM invoice_lines WHERE invoice_id = %s ORDER BY position", (inv["id"],)),
        "payments": db.query("SELECT p.*, u.full_name AS recorded_by_name FROM payments p LEFT JOIN users u ON "
                             "u.id = p.recorded_by WHERE p.invoice_id = %s ORDER BY p.paid_at", (inv["id"],)),
        "methods": METHODS, "today": date.today().isoformat(),
    }


@bp.get("")
@permission_required("invoices.view")
def index():
    status = request.args.get("status", "all")
    if status not in STATUSES:
        status = "all"
    q = (request.args.get("q") or "").strip()
    where, params = ["TRUE"], []
    if STATUSES[status]:
        where.append("b.status = ANY(%s)")
        params.append(list(STATUSES[status]))
    if q:
        where.append("(b.invoice_number ILIKE %s OR c.name ILIKE %s)")
        params += [f"%{q}%", f"%{q}%"]
    clause = " AND ".join(where)
    rows, page, pages, total = paginate(
        f"SELECT COUNT(*) FROM v_invoice_balances b JOIN customers c ON c.id = b.customer_id WHERE {clause}",
        f"SELECT b.*, c.name AS customer FROM v_invoice_balances b JOIN customers c ON c.id = b.customer_id "
        f"WHERE {clause} ORDER BY b.issue_date DESC, b.invoice_number DESC", params)
    counts = {r["status"]: r["n"] for r in db.query("SELECT status, COUNT(*) AS n FROM invoices GROUP BY status")}
    return render_template("invoices/list.html", rows=rows, page=page, pages=pages, total=total, status=status, q=q,
                           counts=counts)


@bp.route("/new", methods=["GET", "POST"])
@permission_required("invoices.edit")
def new():
    customers = db.query("SELECT id, name, account_number, payment_terms_days FROM customers WHERE status = 'active' ORDER BY name")
    products = db.query("SELECT * FROM products WHERE active ORDER BY sku")
    if request.method == "POST":
        try:
            customer_id = int(request.form.get("customer_id", ""))
        except ValueError:
            customer_id = 0
        cust = next((c for c in customers if c["id"] == customer_id), None)
        lines = []
        for k in range(5):
            pid, qty = request.form.get(f"product_{k}"), request.form.get(f"quantity_{k}")
            if not pid or not qty:
                continue
            prod = next((p for p in products if str(p["id"]) == pid), None)
            try:
                quantity = Decimal(qty)
            except InvalidOperation:
                quantity = Decimal(0)
            if prod and quantity > 0:
                lines.append((prod, quantity))
        if cust is None or not lines:
            flash("Choose a customer and at least one product line.", "error")
            return render_template("invoices/new.html", customers=customers, products=products), 400
        subtotal = sum((p["unit_price"] * q).quantize(Decimal("0.01")) for p, q in lines)
        tax = (subtotal * Decimal("0.20")).quantize(Decimal("0.01"))
        with db.transaction() as conn:
            seq = conn.execute("SELECT COALESCE(MAX(substring(invoice_number from 10)::int), 0) + 1 AS n FROM invoices "
                               "WHERE invoice_number LIKE 'INV-2026-%%'").fetchone()["n"]
            number = f"INV-2026-{seq:04d}"
            inv = conn.execute(
                "INSERT INTO invoices (invoice_number, customer_id, issue_date, due_date, status, subtotal, tax_total, "
                "total, terms, po_reference, created_by) VALUES (%s, %s, CURRENT_DATE, CURRENT_DATE + %s, 'draft', %s, %s, "
                "%s, %s, %s, %s) RETURNING id",
                (number, cust["id"], cust["payment_terms_days"], subtotal, tax, subtotal + tax,
                 f"Payment due within {cust['payment_terms_days']} days of the invoice date.",
                 (request.form.get("po_reference") or "").strip()[:40] or None, g.user["id"])).fetchone()
            for pos, (prod, quantity) in enumerate(lines, start=1):
                conn.execute("INSERT INTO invoice_lines (invoice_id, product_id, description, quantity, unit_price, tax_rate, "
                             "line_total, position) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
                             (inv["id"], prod["id"], prod["name"], quantity, prod["unit_price"], prod["tax_rate"],
                              (prod["unit_price"] * quantity).quantize(Decimal("0.01")), pos))
            audit.record("invoice.created", "invoice", number, {"customer": cust["name"]}, conn=conn)
        flash(f"Draft invoice {number} created.", "success")
        return redirect(url_for("invoices.detail", number=number))
    return render_template("invoices/new.html", customers=customers, products=products)


@bp.get("/<number>")
@permission_required("invoices.view")
def detail(number: str):
    return render_template("invoices/detail.html", **_context(_load(number)), note=None, preview=None)


@bp.post("/<number>/preview")
@permission_required("invoices.edit")
def preview(number: str):
    inv = _load(number)
    note = form_text("customer_note", 2000)
    res = workers.call("invoice.preview", {"invoice": samples.invoice(inv), "customer_note": note, "org": samples.org()},
                       inputs={"customer_note": note}, actor=g.user["username"], request_ref=number)
    audit.record("invoice.previewed", "invoice", number)
    return render_template("invoices/detail.html", **_context(inv), note=note, preview=res)


@bp.post("/<number>/note")
@permission_required("invoices.edit")
def save_note(number: str):
    inv = _load(number)
    note = form_text("customer_note", 2000)
    db.execute("UPDATE invoices SET customer_note = %s, updated_at = now() WHERE id = %s", (note, inv["id"]))
    audit.record("invoice.note_updated", "invoice", number)
    flash("Customer note saved.", "success")
    return redirect(url_for("invoices.detail", number=number))


@bp.post("/<number>/send")
@permission_required("invoices.edit")
def send(number: str):
    inv = _load(number)
    if inv["status"] != "draft":
        flash("Only draft invoices can be sent.", "error")
    else:
        db.execute("UPDATE invoices SET status = 'sent', issue_date = CURRENT_DATE, updated_at = now() WHERE id = %s",
                   (inv["id"],))
        audit.record("invoice.sent", "invoice", number)
        flash(f"Invoice {number} sent to the customer's billing contact.", "success")
    return redirect(url_for("invoices.detail", number=number))


@bp.post("/<number>/payments")
@permission_required("payments.record")
def record_payment(number: str):
    inv = _load(number)
    if inv["status"] not in ("sent", "overdue"):
        flash("Payments can only be recorded against sent or overdue invoices.", "error")
        return redirect(url_for("invoices.detail", number=number))
    try:
        amount = Decimal(request.form.get("amount", "")).quantize(Decimal("0.01"))
    except InvalidOperation:
        amount = Decimal(0)
    method = request.form.get("method", "BACS")
    if method not in METHODS:
        method = "BACS"
    reference = (request.form.get("reference") or "").strip()[:60] or None
    if amount <= 0 or amount > inv["balance"]:
        flash(f"Enter an amount between £0.01 and the outstanding balance of £{inv['balance']:,.2f}.", "error")
        return redirect(url_for("invoices.detail", number=number))
    paid_in_full = amount == inv["balance"]
    with db.transaction() as conn:
        pay = conn.execute("INSERT INTO payments (invoice_id, amount, paid_at, method, reference, recorded_by) VALUES "
                           "(%s, %s, now(), %s, %s, %s) RETURNING id, paid_at",
                           (inv["id"], amount, method, reference, g.user["id"])).fetchone()
        audit.record("payment.recorded", "invoice", number, {"amount": str(amount), "method": method}, conn=conn)
        queued = 0
        if paid_in_full:
            conn.execute("UPDATE invoices SET status = 'paid', updated_at = now() WHERE id = %s", (inv["id"],))
            customer = conn.execute("SELECT name FROM customers WHERE id = %s", (inv["customer_id"],)).fetchone()
            record = {"invoice_number": number, "customer": customer["name"], "amount": float(inv["total"]),
                      "currency": inv["currency"], "paid_at": pay["paid_at"].strftime("%Y-%m-%d %H:%M"), "method": method}
            for auto in conn.execute("SELECT id FROM automations WHERE status = 'active' AND trigger_event = 'invoice.paid' "
                                     "ORDER BY id").fetchall():
                conn.execute("INSERT INTO automation_runs (automation_id, trigger_event, trigger_ref, payload, status) "
                             "VALUES (%s, 'invoice.paid', %s, %s, 'queued')", (auto["id"], number, db.jsonb(record)))
                queued += 1
    if paid_in_full:
        flash(f"Payment of £{amount:,.2f} recorded. {number} is now paid in full"
              + (f" and {queued} automation{'s' if queued != 1 else ''} queued." if queued else "."), "success")
    else:
        flash(f"Part payment of £{amount:,.2f} recorded against {number}.", "success")
    return redirect(url_for("invoices.detail", number=number))


@bp.app_template_global()
def invoice_can_edit(inv) -> bool:
    return can("invoices.edit") and inv["status"] in ("draft", "sent", "overdue")
