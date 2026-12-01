"""Customers and their accounts."""
from __future__ import annotations

from flask import Blueprint, render_template, request

from .. import db
from ..auth import permission_required
from ._util import get_or_404, paginate

bp = Blueprint("customers", __name__, url_prefix="/customers")
SEGMENTS = ["Standard", "Silver", "Gold", "Strategic"]


@bp.get("")
@permission_required("customers.view")
def index():
    q = (request.args.get("q") or "").strip()
    segment = request.args.get("segment") or ""
    region = request.args.get("region") or ""
    where, params = ["TRUE"], []
    if q:
        where.append("(c.name ILIKE %s OR c.account_number ILIKE %s OR c.city ILIKE %s)")
        params += [f"%{q}%"] * 3
    if segment in SEGMENTS:
        where.append("c.segment = %s")
        params.append(segment)
    if region:
        where.append("c.region = %s")
        params.append(region)
    clause = " AND ".join(where)
    rows, page, pages, total = paginate(
        f"SELECT COUNT(*) FROM customers c WHERE {clause}",
        f"SELECT c.*, u.full_name AS manager, a.total_outstanding FROM customers c LEFT JOIN users u ON "
        f"u.id = c.account_manager_id LEFT JOIN v_ar_aging a ON a.customer_id = c.id WHERE {clause} ORDER BY c.name",
        params)
    regions = [r["region"] for r in db.query("SELECT DISTINCT region FROM customers ORDER BY region")]
    return render_template("customers/list.html", rows=rows, page=page, pages=pages, total=total, q=q,
                           segment=segment, region=region, segments=SEGMENTS, regions=regions)


@bp.get("/<int:customer_id>")
@permission_required("customers.view")
def detail(customer_id: int):
    c = get_or_404("SELECT c.*, u.full_name AS manager FROM customers c LEFT JOIN users u ON u.id = c.account_manager_id "
                   "WHERE c.id = %s", (customer_id,))
    tab = request.args.get("tab", "overview")
    contacts = db.query("SELECT * FROM contacts WHERE customer_id = %s ORDER BY is_primary DESC, full_name", (customer_id,))
    invoices = db.query("SELECT * FROM v_invoice_balances WHERE customer_id = %s ORDER BY issue_date DESC", (customer_id,))
    documents = db.query("SELECT d.*, l.name AS layout FROM customer_documents d LEFT JOIN document_layouts l ON "
                         "l.id = d.layout_id WHERE d.customer_id = %s ORDER BY d.updated_at DESC", (customer_id,))
    tickets = db.query("SELECT * FROM support_tickets WHERE customer_id = %s ORDER BY created_at DESC", (customer_id,))
    aging = db.query("SELECT * FROM v_ar_aging WHERE customer_id = %s", (customer_id,), one=True)
    return render_template("customers/detail.html", c=c, tab=tab, contacts=contacts, invoices=invoices,
                           documents=documents, tickets=tickets, aging=aging)
