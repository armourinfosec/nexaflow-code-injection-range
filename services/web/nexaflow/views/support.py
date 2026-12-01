"""Customer support: tickets, replies and saved reply macros."""
from __future__ import annotations

from flask import Blueprint, flash, g, redirect, render_template, request, url_for

from .. import audit, db, workers
from ..auth import permission_required
from ._util import form_text, get_or_404, paginate

bp = Blueprint("support", __name__, url_prefix="/support")
STATUSES = ["open", "pending", "resolved", "closed"]


def _signature(user: dict) -> str:
    return f"{user.get('title') or 'Customer Success'} · Kestrel Ridge Distribution"


def _ticket_sample(ticket_id: int | None, user: dict) -> dict:
    t = None
    if ticket_id:
        t = db.query("SELECT t.*, c.name AS customer_name, p.full_name AS contact FROM support_tickets t JOIN customers c "
                     "ON c.id = t.customer_id LEFT JOIN contacts p ON p.id = t.contact_id WHERE t.id = %s", (ticket_id,), one=True)
    if t is None:
        t = db.query("SELECT t.*, c.name AS customer_name, p.full_name AS contact FROM support_tickets t JOIN customers c "
                     "ON c.id = t.customer_id LEFT JOIN contacts p ON p.id = t.contact_id WHERE t.status = 'open' "
                     "ORDER BY t.created_at DESC LIMIT 1", one=True)
    first = (t["contact"] or "there").split(" ")[0]
    return {"ticket": {"number": t["ticket_number"], "subject": t["subject"], "status": t["status"],
                       "priority": t["priority"], "customer_name": t["customer_name"], "contact_first_name": first},
            "agent": {"full_name": user["full_name"], "first_name": user["full_name"].split(" ")[0],
                      "signature": _signature(user)}}


@bp.get("/tickets")
@permission_required("support.view")
def tickets():
    status = request.args.get("status", "")
    q = (request.args.get("q") or "").strip()
    where, params = ["TRUE"], []
    if status in STATUSES:
        where.append("t.status = %s")
        params.append(status)
    if q:
        where.append("(t.ticket_number ILIKE %s OR t.subject ILIKE %s OR c.name ILIKE %s)")
        params += [f"%{q}%"] * 3
    clause = " AND ".join(where)
    rows, page, pages, total = paginate(
        f"SELECT COUNT(*) FROM support_tickets t JOIN customers c ON c.id = t.customer_id WHERE {clause}",
        f"SELECT t.*, c.name AS customer, u.full_name AS assignee FROM support_tickets t JOIN customers c ON "
        f"c.id = t.customer_id LEFT JOIN users u ON u.id = t.assignee_id WHERE {clause} ORDER BY t.updated_at DESC", params)
    counts = {r["status"]: r["n"] for r in db.query("SELECT status, COUNT(*) AS n FROM support_tickets GROUP BY status")}
    return render_template("support/tickets.html", rows=rows, page=page, pages=pages, total=total, status=status, q=q,
                           counts=counts, statuses=STATUSES)


def _ticket_page(ticket_id: int, reply: str = "", status: int = 200):
    t = get_or_404("SELECT t.*, c.name AS customer, c.id AS cid, p.full_name AS contact, p.email AS contact_email, "
                   "u.full_name AS assignee FROM support_tickets t JOIN customers c ON c.id = t.customer_id LEFT JOIN "
                   "contacts p ON p.id = t.contact_id LEFT JOIN users u ON u.id = t.assignee_id WHERE t.id = %s", (ticket_id,))
    messages = db.query("SELECT * FROM ticket_messages WHERE ticket_id = %s ORDER BY created_at", (ticket_id,))
    macros = db.query("SELECT id, name, category FROM support_macros ORDER BY category, name")
    return render_template("support/ticket.html", t=t, messages=messages, macros=macros, reply=reply,
                           statuses=STATUSES), status


@bp.get("/tickets/<int:ticket_id>")
@permission_required("support.view")
def ticket(ticket_id: int):
    return _ticket_page(ticket_id)


@bp.post("/tickets/<int:ticket_id>/macro")
@permission_required("support.edit")
def apply_macro(ticket_id: int):
    raw = request.form.get("macro_id", "")
    macro = db.query("SELECT * FROM support_macros WHERE id = %s", (int(raw),), one=True) if raw.isdigit() else None
    if macro is None:
        flash("Choose a macro to insert.", "error")
        return _ticket_page(ticket_id, form_text("reply", 8000), 400)
    res = workers.call("macro.preview", {"body": macro["body"], "sample": _ticket_sample(ticket_id, g.user)},
                       inputs={"body": macro["body"]}, actor=g.user["username"], request_ref=f"macro-{macro['id']}")
    if not res.ok:
        flash(res.message, "error")
        return _ticket_page(ticket_id, form_text("reply", 8000), 422)
    return _ticket_page(ticket_id, res.result.get("text", ""))


@bp.post("/tickets/<int:ticket_id>/reply")
@permission_required("support.edit")
def reply(ticket_id: int):
    t = get_or_404("SELECT * FROM support_tickets WHERE id = %s", (ticket_id,))
    body = form_text("reply", 8000).strip()
    status = request.form.get("status", t["status"])
    if not body:
        flash("Write a reply first.", "error")
        return redirect(url_for("support.ticket", ticket_id=ticket_id))
    with db.transaction() as conn:
        conn.execute("INSERT INTO ticket_messages (ticket_id, author_type, author_id, author_name, body) VALUES "
                     "(%s, 'agent', %s, %s, %s)", (ticket_id, g.user["id"], g.user["full_name"], body))
        conn.execute("UPDATE support_tickets SET status = %s, updated_at = now(), first_response_at = "
                     "COALESCE(first_response_at, now()), resolved_at = CASE WHEN %s IN ('resolved','closed') THEN now() "
                     "ELSE resolved_at END WHERE id = %s", (status if status in STATUSES else t["status"], status, ticket_id))
        audit.record("ticket.replied", "ticket", t["ticket_number"], conn=conn)
    flash("Reply sent to the customer.", "success")
    return redirect(url_for("support.ticket", ticket_id=ticket_id))


# ----------------------------------------------------------------------------- macros
@bp.get("/macros")
@permission_required("support.view")
def macros():
    rows = db.query("SELECT m.*, u.full_name AS author FROM support_macros m LEFT JOIN users u ON u.id = m.created_by "
                    "ORDER BY m.category, m.name")
    return render_template("support/macros.html", rows=rows)


def _macro_page(macro: dict, body: str, preview=None, status: int = 200):
    tickets = db.query("SELECT t.id, t.ticket_number, t.subject FROM support_tickets t WHERE t.status IN ('open','pending') "
                       "ORDER BY t.created_at DESC LIMIT 15")
    raw = request.form.get("sample_ticket") or ""
    return render_template("support/macro.html", macro=macro, body=body, preview=preview, tickets=tickets,
                           sample_ticket=int(raw) if raw.isdigit() else None), status


@bp.get("/macros/<int:macro_id>")
@permission_required("support.view")
def macro(macro_id: int):
    m = get_or_404("SELECT * FROM support_macros WHERE id = %s", (macro_id,))
    return _macro_page(m, m["body"])


@bp.post("/macros/<int:macro_id>/preview")
@permission_required("support.edit")
def macro_preview(macro_id: int):
    m = get_or_404("SELECT * FROM support_macros WHERE id = %s", (macro_id,))
    body = form_text("body", 20000)
    raw = request.form.get("sample_ticket") or ""
    res = workers.call("macro.preview", {"body": body, "sample": _ticket_sample(int(raw) if raw.isdigit() else None, g.user)},
                       inputs={"body": body}, actor=g.user["username"], request_ref=f"macro-{macro_id}")
    audit.record("support_macro.previewed", "support_macro", macro_id)
    return _macro_page(m, body, preview=res)


@bp.post("/macros/<int:macro_id>")
@permission_required("support.edit")
def macro_save(macro_id: int):
    m = get_or_404("SELECT * FROM support_macros WHERE id = %s", (macro_id,))
    body = form_text("body", 20000)
    if not body.strip():
        flash("A macro cannot be empty.", "error")
        return _macro_page(m, body, status=400)
    db.execute("UPDATE support_macros SET body = %s, updated_at = now() WHERE id = %s", (body, macro_id))
    audit.record("support_macro.updated", "support_macro", macro_id)
    flash(f"Macro “{m['name']}” saved.", "success")
    return redirect(url_for("support.macro", macro_id=macro_id))
