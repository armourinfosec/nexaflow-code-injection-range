"""Reports: definitions, generation with calculated columns, and report layouts."""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal

from flask import Blueprint, flash, g, redirect, render_template, request, url_for

from .. import audit, db, workers
from ..auth import permission_required
from ._util import form_text, get_or_404

bp = Blueprint("reports", __name__, url_prefix="/reports")
MAX_CALCULATED = 3
FIELDS = {
    "invoices": ["invoice_number", "customer", "issue_date", "due_date", "status", "amount", "paid", "balance",
                 "days_overdue", "tax"],
    "customers": ["account_number", "name", "industry", "segment", "region", "credit_limit"],
    "approvals": ["request_number", "department", "category", "amount", "status", "routed_to"],
    "tickets": ["ticket_number", "customer", "priority", "status", "age_days"],
}
STATUS_FILTERS = {"open": ("sent", "overdue"), "overdue": ("overdue",), "paid": ("paid",),
                  "all": ("sent", "overdue", "paid")}


def _num(v):
    return float(v) if isinstance(v, Decimal) else v


def _rows(dataset: str, status: str, limit: int) -> list[dict]:
    if dataset == "invoices":
        rows = db.query("SELECT b.invoice_number, c.name AS customer, b.issue_date, b.due_date, b.status, b.total AS amount, "
                        "b.paid, b.balance, b.days_overdue, i.tax_total AS tax FROM v_invoice_balances b JOIN invoices i ON "
                        "i.id = b.id JOIN customers c ON c.id = b.customer_id WHERE b.status = ANY(%s) "
                        "ORDER BY b.due_date LIMIT %s", (list(STATUS_FILTERS.get(status, STATUS_FILTERS["all"])), limit))
    elif dataset == "customers":
        rows = db.query("SELECT account_number, name, industry, segment, region, credit_limit FROM customers "
                        "ORDER BY credit_limit DESC, name LIMIT %s", (limit,))
    elif dataset == "approvals":
        rows = db.query("SELECT request_number, department, category, amount, status, routed_to FROM purchase_requests "
                        "ORDER BY created_at DESC LIMIT %s", (limit,))
    else:
        rows = db.query("SELECT t.ticket_number, c.name AS customer, t.priority, t.status, "
                        "(CURRENT_DATE - t.created_at::date) AS age_days FROM support_tickets t JOIN customers c ON "
                        "c.id = t.customer_id ORDER BY t.created_at DESC LIMIT %s", (limit,))
    return [{k: (v.isoformat() if hasattr(v, "isoformat") else _num(v)) for k, v in r.items()} for r in rows]


@bp.get("")
@permission_required("reports.view")
def index():
    reports = db.query("SELECT d.*, u.full_name AS owner, l.name AS layout FROM report_definitions d LEFT JOIN users u "
                       "ON u.id = d.owner_id LEFT JOIN report_layouts l ON l.id = d.layout_id ORDER BY d.name")
    runs = db.query("SELECT r.*, u.full_name AS run_by_name FROM report_runs r LEFT JOIN users u ON u.id = r.run_by "
                    "ORDER BY r.started_at DESC LIMIT 12")
    layouts = db.query("SELECT l.*, u.full_name AS editor FROM report_layouts l LEFT JOIN users u ON u.id = l.updated_by "
                       "ORDER BY l.name")
    return render_template("reports/index.html", reports=reports, runs=runs, layouts=layouts)


def _definition(report_id) -> dict | None:
    if report_id and str(report_id).isdigit():
        return db.query("SELECT * FROM report_definitions WHERE id = %s", (int(report_id),), one=True)
    return None


@bp.route("/generate", methods=["GET", "POST"])
@permission_required("reports.view")
def generate():
    layouts = db.query("SELECT id, name, header_template, footer_template FROM report_layouts ORDER BY name")
    definitions = db.query("SELECT id, name, dataset FROM report_definitions ORDER BY name")
    source = request.form if request.method == "POST" else request.args
    definition = _definition(source.get("report")) or db.query("SELECT * FROM report_definitions ORDER BY id LIMIT 1", one=True)
    dataset = definition["dataset"]
    field_cols = [c for c in definition["columns"] if "field" in c and c["field"] in FIELDS[dataset]]
    if request.method == "POST":
        calculated = []
        for i in range(MAX_CALCULATED):
            label = (request.form.get(f"columns[{i}][label]") or "").strip()[:60]
            formula = form_text(f"columns[{i}][formula]", 500).strip()
            if formula:
                calculated.append({"label": label or f"Column {i + 1}", "formula": formula})
        layout_id = request.form.get("layout_id") or ""
        status = request.form.get("status", (definition["filters"] or {}).get("status", "all"))
    else:
        calculated = [c for c in definition["columns"] if "formula" in c][:MAX_CALCULATED]
        layout_id = str(definition["layout_id"] or "")
        status = (definition["filters"] or {}).get("status", "all")
    layout = next((l for l in layouts if str(l["id"]) == layout_id), layouts[0])
    ctx = {"layouts": layouts, "definitions": definitions, "definition": definition, "dataset": dataset,
           "field_cols": field_cols, "calculated": calculated, "layout": layout, "status": status,
           "fields": FIELDS[dataset], "slots": MAX_CALCULATED, "result": None}
    if request.method == "GET":
        return render_template("reports/generate.html", **ctx)

    started = datetime.now(timezone.utc)
    rows = _rows(dataset, status, 40)
    errors: list[str] = []
    values: list[list] = [[] for _ in rows]
    if calculated:
        inputs = {}
        for i, c in enumerate(calculated):
            inputs[f"columns[{i}][label]"] = c["label"]
            inputs[f"columns[{i}][formula]"] = c["formula"]
        res = workers.call("report.compute", {"rows": rows, "columns": calculated}, inputs=inputs,
                           actor=g.user["username"], request_ref=f"report-{definition['id']}")
        if res.ok:
            values = res.result.get("values") or values
        else:
            errors.append(res.message)
    report_meta = {"title": definition["name"], "period": started.strftime("%B %Y"),
                   "generated_at": started.strftime("%d %b %Y %H:%M"), "row_count": len(rows),
                   "owner": g.user["full_name"], "dataset": dataset}
    header = workers.call("report_layout.preview", {"header_template": layout["header_template"],
                                                    "footer_template": layout["footer_template"], "report": report_meta},
                          inputs={"header_template": layout["header_template"],
                                  "footer_template": layout["footer_template"]},
                          actor=g.user["username"], request_ref=f"layout-{layout['id']}")
    if not header.ok:
        errors.append(header.message)
    db.execute("INSERT INTO report_runs (report_id, report_name, run_by, started_at, finished_at, row_count, status) "
               "VALUES (%s, %s, %s, %s, now(), %s, %s)", (definition["id"], definition["name"], g.user["id"], started,
                                                           len(rows), "failed" if errors else "completed"))
    audit.record("report.generated", "report", definition["id"], {"rows": len(rows), "calculated": len(calculated)})
    ctx["result"] = {"rows": rows, "values": values, "errors": errors,
                     "header_html": header.result.get("header_html", "") if header.ok else "",
                     "footer_html": header.result.get("footer_html", "") if header.ok else ""}
    return render_template("reports/generate.html", **ctx), (422 if errors else 200)


# ----------------------------------------------------------------------------- layouts
def _layout_page(layout: dict, header: str, footer: str, preview=None, status: int = 200):
    return render_template("reports/layout.html", layout=layout, header=header, footer=footer, preview=preview,
                           sample_rows=_rows("invoices", "open", 5)), status


@bp.get("/layouts/<int:layout_id>")
@permission_required("reports.view")
def layout(layout_id: int):
    lay = get_or_404("SELECT * FROM report_layouts WHERE id = %s", (layout_id,))
    return _layout_page(lay, lay["header_template"], lay["footer_template"])


@bp.post("/layouts/<int:layout_id>/preview")
@permission_required("reports.edit")
def layout_preview(layout_id: int):
    lay = get_or_404("SELECT * FROM report_layouts WHERE id = %s", (layout_id,))
    header, footer = form_text("header_template", 20000), form_text("footer_template", 20000)
    now = datetime.now(timezone.utc)
    report_meta = {"title": "Aged receivables", "period": now.strftime("%B %Y"), "generated_at": now.strftime("%d %b %Y %H:%M"),
                   "row_count": 5, "owner": g.user["full_name"], "dataset": "invoices"}
    res = workers.call("report_layout.preview", {"header_template": header, "footer_template": footer,
                                                 "report": report_meta},
                       inputs={"header_template": header, "footer_template": footer}, actor=g.user["username"],
                       request_ref=f"layout-{layout_id}")
    audit.record("report_layout.previewed", "report_layout", layout_id)
    return _layout_page(lay, header, footer, preview=res)


@bp.post("/layouts/<int:layout_id>")
@permission_required("reports.edit")
def layout_save(layout_id: int):
    lay = get_or_404("SELECT * FROM report_layouts WHERE id = %s", (layout_id,))
    header, footer = form_text("header_template", 20000), form_text("footer_template", 20000)
    db.execute("UPDATE report_layouts SET header_template = %s, footer_template = %s, updated_by = %s, updated_at = now() "
               "WHERE id = %s", (header, footer, g.user["id"], layout_id))
    audit.record("report_layout.updated", "report_layout", layout_id)
    flash(f"Layout “{lay['name']}” saved.", "success")
    return redirect(url_for("reports.layout", layout_id=layout_id))


@bp.get("/runs/<int:run_id>")
@permission_required("reports.view")
def run(run_id: int):
    r = get_or_404("SELECT r.*, u.full_name AS run_by_name FROM report_runs r LEFT JOIN users u ON u.id = r.run_by "
                   "WHERE r.id = %s", (run_id,))
    return render_template("reports/run.html", r=r)


