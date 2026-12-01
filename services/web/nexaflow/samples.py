"""Build the data passed to the rendering and rules services from NexaFlow records."""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from . import db


def _plain(value):
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, datetime):
        return value.strftime("%d %b %Y %H:%M")
    if isinstance(value, date):
        return value.strftime("%d %b %Y")
    return value


def plain(row: dict | None, keys=None) -> dict:
    if not row:
        return {}
    return {k: _plain(v) for k, v in row.items() if keys is None or k in keys}


def org() -> dict:
    p = db.setting("company_profile", {}) or {}
    return {"name": p.get("name", "Kestrel Ridge Distribution"), "legal_name": p.get("legal_name", ""),
            "address": p.get("address", ""), "support_email": p.get("support_email", ""),
            "vat_number": p.get("vat_number", ""), "website": p.get("website", "")}


def money_str(value) -> str:
    return f"{Decimal(str(value or 0)):,.2f}"


def invoice(inv: dict) -> dict:
    cust = db.query("SELECT * FROM customers WHERE id = %s", (inv["customer_id"],), one=True)
    lines = db.query("SELECT description, quantity, unit_price, tax_rate, line_total FROM invoice_lines "
                     "WHERE invoice_id = %s ORDER BY position", (inv["id"],))
    return {
        "number": inv["invoice_number"], "issue_date": _plain(inv["issue_date"]), "due_date": _plain(inv["due_date"]),
        "currency": inv["currency"], "status": inv["status"], "terms": inv["terms"],
        "subtotal": money_str(inv["subtotal"]), "tax_total": money_str(inv["tax_total"]),
        "discount_total": money_str(inv["discount_total"]), "total": money_str(inv["total"]),
        "customer": plain(cust, ("name", "account_number", "address_line1", "city", "postcode", "country",
                                 "billing_email")),
        "lines": [{"description": l["description"], "quantity": float(l["quantity"]),
                   "unit_price": money_str(l["unit_price"]), "tax_rate": float(l["tax_rate"]),
                   "line_total": money_str(l["line_total"])} for l in lines],
    }


def sender(user: dict) -> dict:
    o = org()
    return {"name": user["full_name"], "full_name": user["full_name"], "title": user.get("title") or "",
            "company": o["name"], "support_email": o["support_email"], "email": user["email"]}


def customer_contact(customer_id) -> dict | None:
    return db.query("SELECT * FROM contacts WHERE customer_id = %s ORDER BY is_primary DESC, id LIMIT 1",
                    (customer_id,), one=True)


def email_sample(customer_id, user: dict) -> dict:
    cust = db.query("SELECT * FROM customers WHERE id = %s", (customer_id,), one=True)
    contact = customer_contact(customer_id) or {"full_name": "Accounts Team", "email": cust["billing_email"]}
    first, _, last = contact["full_name"].partition(" ")
    inv = db.query("SELECT * FROM invoices WHERE customer_id = %s AND status <> 'draft' ORDER BY issue_date DESC LIMIT 1",
                   (customer_id,), one=True)
    s = sender(user)
    return {
        "customer": {"first_name": first, "last_name": last, "company": cust["name"], "email": contact["email"]},
        "invoice": {"number": inv["invoice_number"] if inv else "INV-2026-0000",
                    "total": money_str(inv["total"]) if inv else "0.00", "currency": "GBP",
                    "due_date": _plain(inv["due_date"]) if inv else ""},
        "sender": {"name": s["name"], "company": s["company"], "support_email": s["support_email"]},
    }


def request_sample(req: dict) -> dict:
    requester = db.query("SELECT full_name FROM users WHERE id = %s", (req["requester_id"],), one=True)
    return {"number": req["request_number"], "amount": money_str(req["amount"]), "currency": req["currency"],
            "department": req["department"], "cost_center": req["cost_center"], "vendor": req["vendor"] or "",
            "description": req["description"], "requester": requester["full_name"] if requester else "Unknown"}
