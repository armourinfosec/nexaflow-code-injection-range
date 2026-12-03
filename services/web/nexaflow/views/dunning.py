"""Dunning letters: payment reminders for overdue invoices, written as letter templates (finance)."""
from __future__ import annotations

from flask import Blueprint, g, render_template, request

from .. import audit, db, samples, workers
from ..auth import permission_required
from ._util import form_text

bp = Blueprint("dunning", __name__, url_prefix="/invoices/dunning-letters")
DEFAULT_LETTER = (
    "<p>{{ customer.name }}<br>{{ customer.address_line1 }}<br>{{ customer.city }} {{ customer.postcode }}</p>\n"
    "<p>Dear {{ customer.contact_name }},</p>\n"
    "<p>Invoice {{ invoice.number }} for {{ invoice.currency }} {{ invoice.balance }} was due on {{ invoice.due_date }} "
    "and is now {{ invoice.days_overdue }} days overdue. Please arrange payment within seven days.</p>\n"
    "<p>Interest may be charged at {{ tenant.settings.late_interest }}. Questions: {{ tenant.settings.accounts_email }}."
    "</p>\n<p>Yours sincerely,<br>Credit control, {{ tenant.name }}</p>")


def _overdue() -> list[dict]:
    return db.query("SELECT b.invoice_number, b.due_date, b.balance, b.days_overdue, c.name AS customer FROM "
                    "v_invoice_balances b JOIN customers c ON c.id = b.customer_id WHERE b.status = 'overdue' AND "
                    "b.balance > 0 ORDER BY b.days_overdue DESC LIMIT 25")


def _letter_data(number: str) -> tuple[dict, dict] | None:
    row = db.query("SELECT b.*, c.name AS customer_name, c.address_line1, c.city, c.postcode, c.id AS cid FROM "
                   "v_invoice_balances b JOIN customers c ON c.id = b.customer_id WHERE b.invoice_number = %s",
                   (number,), one=True)
    if row is None:
        return None
    contact = samples.customer_contact(row["cid"]) or {"full_name": "Accounts Team"}
    invoice = {"number": row["invoice_number"], "issue_date": row["issue_date"].strftime("%d %b %Y"),
               "due_date": row["due_date"].strftime("%d %b %Y"), "currency": row["currency"],
               "total": samples.money_str(row["total"]), "balance": samples.money_str(row["balance"]),
               "days_overdue": int(row["days_overdue"] or 0)}
    customer = {"name": row["customer_name"], "contact_name": contact["full_name"],
                "address_line1": row["address_line1"], "city": row["city"], "postcode": row["postcode"]}
    return invoice, customer


def _page(template: str, selected: str, preview=None, status: int = 200):
    invoices = _overdue()
    return render_template("dunning/index.html", template=template, invoices=invoices,
                           selected=selected or (invoices[0]["invoice_number"] if invoices else ""),
                           preview=preview), status


@bp.get("")
@permission_required("invoices.edit")
def index():
    return _page(DEFAULT_LETTER, request.args.get("invoice", ""))


@bp.post("/preview")
@permission_required("invoices.edit")
def preview():
    template = form_text("letter_template", 8000)
    number = form_text("invoice", 40).strip()
    data = _letter_data(number) if number else None
    if data is None:
        overdue = _overdue()
        data = _letter_data(overdue[0]["invoice_number"]) if overdue else None
    if data is None:
        return _page(template, number, None, 400)
    invoice, customer = data
    res = workers.call("dunning.preview", {"template": template, "invoice": invoice, "customer": customer},
                       inputs={"letter_template": template}, actor=g.user["username"], request_ref=invoice["number"])
    audit.record("dunning_letter.previewed", "invoice", invoice["number"])
    return _page(template, invoice["number"], res)
