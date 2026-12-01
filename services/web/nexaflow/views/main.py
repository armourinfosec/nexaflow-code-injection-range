"""Dashboard, global search and analytics."""
from __future__ import annotations

from flask import Blueprint, g, redirect, render_template, request, url_for

from .. import charts, db
from ..auth import can, login_required, permission_required

bp = Blueprint("main", __name__)


def _month_series(rows) -> list[tuple[str, float]]:
    return [(r["month"].strftime("%b"), charts.to_float(r["gross_amount"])) for r in rows]


@bp.get("/")
def index():
    return redirect(url_for("main.dashboard"))


@bp.get("/dashboard")
@login_required
def dashboard():
    ctx: dict = {}
    if can("invoices.view"):
        ctx["kpi"] = db.query(
            "SELECT COALESCE(SUM(balance) FILTER (WHERE status IN ('sent','overdue')), 0) AS outstanding, "
            "COALESCE(SUM(balance) FILTER (WHERE status = 'overdue'), 0) AS overdue, "
            "COUNT(*) FILTER (WHERE status = 'overdue') AS overdue_count, "
            "COALESCE(SUM(total) FILTER (WHERE status = 'paid' AND issue_date >= date_trunc('month', CURRENT_DATE)), 0) AS paid_month "
            "FROM v_invoice_balances", one=True)
        months = db.query("SELECT * FROM v_monthly_revenue WHERE month > (CURRENT_DATE - interval '12 months') ORDER BY month")
        ctx["revenue_chart"] = charts.bar_chart(_month_series(months))
        aging = db.query("SELECT SUM(current_amount) AS c, SUM(days_1_30) AS a, SUM(days_31_60) AS b, "
                         "SUM(days_61_90) AS d, SUM(days_90_plus) AS e FROM v_ar_aging", one=True)
        ctx["aging"] = charts.hbars([("Not yet due", aging["c"]), ("1–30 days", aging["a"]), ("31–60 days", aging["b"]),
                                     ("61–90 days", aging["d"]), ("Over 90 days", aging["e"])])
        ctx["recent_invoices"] = db.query(
            "SELECT b.*, c.name AS customer FROM v_invoice_balances b JOIN customers c ON c.id = b.customer_id "
            "WHERE b.status IN ('sent','overdue') ORDER BY b.due_date LIMIT 6")
    ctx["pending_count"] = db.scalar("SELECT COUNT(*) FROM purchase_requests WHERE status = 'pending'")
    ctx["open_tickets"] = db.scalar("SELECT COUNT(*) FROM support_tickets WHERE status IN ('open','pending')")
    if can("approvals.act"):
        ctx["pending"] = db.query(
            "SELECT r.*, u.full_name AS requester FROM purchase_requests r LEFT JOIN users u ON u.id = r.requester_id "
            "WHERE r.status = 'pending' ORDER BY r.created_at LIMIT 5")
    else:
        ctx["pending"] = db.query(
            "SELECT r.*, u.full_name AS requester FROM purchase_requests r LEFT JOIN users u ON u.id = r.requester_id "
            "WHERE r.requester_id = %s ORDER BY r.created_at DESC LIMIT 5", (g.user["id"],))
    ctx["activity"] = db.query("SELECT occurred_at, actor_name, action, entity_type, entity_id FROM audit_log "
                               "ORDER BY occurred_at DESC LIMIT 8") if can("audit.view") or can("invoices.view") else []
    ctx["exports_running"] = db.scalar("SELECT COUNT(*) FROM document_exports WHERE status IN ('queued','rendering')")
    return render_template("dashboard.html", **ctx)


@bp.get("/search")
@login_required
def search():
    q = (request.args.get("q") or "").strip()
    results: dict[str, list] = {}
    if len(q) >= 2:
        like = f"%{q}%"
        if can("customers.view"):
            results["Customers"] = [(r["name"], r["account_number"], url_for("customers.detail", customer_id=r["id"]))
                                    for r in db.query("SELECT id, name, account_number FROM customers WHERE name ILIKE %s "
                                                      "OR account_number ILIKE %s ORDER BY name LIMIT 10", (like, like))]
        if can("invoices.view"):
            results["Invoices"] = [(r["invoice_number"], r["name"], url_for("invoices.detail", number=r["invoice_number"]))
                                   for r in db.query("SELECT i.invoice_number, c.name FROM invoices i JOIN customers c "
                                                     "ON c.id = i.customer_id WHERE i.invoice_number ILIKE %s OR c.name ILIKE %s "
                                                     "ORDER BY i.issue_date DESC LIMIT 10", (like, like))]
        if can("support.view"):
            results["Tickets"] = [(r["ticket_number"], r["subject"], url_for("support.ticket", ticket_id=r["id"]))
                                  for r in db.query("SELECT id, ticket_number, subject FROM support_tickets WHERE "
                                                    "ticket_number ILIKE %s OR subject ILIKE %s ORDER BY created_at DESC "
                                                    "LIMIT 10", (like, like))]
        results["Purchase requests"] = [(r["request_number"], r["description"], url_for("approvals.detail", request_id=r["id"]))
                                        for r in db.query("SELECT id, request_number, description FROM purchase_requests "
                                                          "WHERE request_number ILIKE %s OR description ILIKE %s "
                                                          "ORDER BY created_at DESC LIMIT 10", (like, like))
                                        if can("approvals.act") or True]
    return render_template("search.html", q=q, results=results)


@bp.get("/analytics")
@permission_required("analytics.view")
def analytics():
    months = db.query("SELECT * FROM v_monthly_revenue WHERE month > (CURRENT_DATE - interval '12 months') ORDER BY month")
    by_segment = db.query("SELECT c.segment, SUM(i.total) AS total FROM invoices i JOIN customers c ON c.id = i.customer_id "
                          "WHERE i.status NOT IN ('void','draft') GROUP BY c.segment ORDER BY total DESC")
    by_region = db.query("SELECT c.region, SUM(i.total) AS total FROM invoices i JOIN customers c ON c.id = i.customer_id "
                         "WHERE i.status NOT IN ('void','draft') GROUP BY c.region ORDER BY total DESC")
    cycle = db.query("SELECT * FROM v_approval_cycle_times ORDER BY avg_hours DESC")
    tickets = db.query("SELECT priority, COUNT(*) AS n, COUNT(*) FILTER (WHERE status IN ('open','pending')) AS open_n "
                       "FROM support_tickets GROUP BY priority ORDER BY n DESC")
    top = db.query("SELECT c.id, c.name, c.segment, SUM(i.total) AS total, COUNT(*) AS invoices FROM invoices i "
                   "JOIN customers c ON c.id = i.customer_id WHERE i.status NOT IN ('void','draft') "
                   "GROUP BY c.id ORDER BY total DESC LIMIT 8")
    dso = db.scalar("SELECT ROUND(AVG(EXTRACT(EPOCH FROM (p.paid_at - i.issue_date::timestamptz)) / 86400)::numeric, 1) "
                    "FROM payments p JOIN invoices i ON i.id = p.invoice_id")
    return render_template("analytics.html", revenue_chart=charts.bar_chart(_month_series(months), height=240),
                           by_segment=charts.hbars([(r["segment"], r["total"]) for r in by_segment]),
                           by_region=charts.hbars([(r["region"], r["total"]) for r in by_region]),
                           cycle=charts.hbars([(r["department"], r["avg_hours"]) for r in cycle]),
                           tickets=tickets, top=top, dso=dso,
                           total_12m=sum(charts.to_float(m["gross_amount"]) for m in months))
