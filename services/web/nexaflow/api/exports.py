"""Report exports (REST API v2): recent export files, file name patterns and export templates.

The export service names each file from a pattern such as {{ report.slug }}-{{ period }}.{{ exports.format }}
and lays the file out with an export template. Templates are uploaded on the Export templates page; the
service keeps them, checks their signatures and renders them. These handlers only read NexaFlow records and
call it.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone

from .. import db, workers
from .core import ApiRequest, not_found, router, service_failure, text_field

DEFAULT_PATTERN = "{{ report.slug }}-{{ period }}.{{ exports.format }}"
TEMPLATE_ID = re.compile(r"^et_[0-9a-f]{8}$")


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")[:60]


def report_rows(report_id: int | None = None, limit: int = 25) -> tuple[dict | None, list[dict]]:
    """A report definition and the rows of its latest completed run (invoice reports are read live)."""
    report = db.query("SELECT id, name, dataset FROM report_definitions WHERE id = %s", (report_id or 1,), one=True)
    rows = db.query("SELECT i.invoice_number, c.name AS customer, i.issue_date, i.due_date, i.status, i.total "
                    "FROM invoices i JOIN customers c ON c.id = i.customer_id WHERE i.status <> 'draft' "
                    "ORDER BY i.issue_date DESC, i.invoice_number LIMIT %s", (limit,))
    return report, [{"invoice_number": r["invoice_number"], "customer": r["customer"],
                     "issue_date": r["issue_date"].isoformat(), "due_date": r["due_date"].isoformat(),
                     "status": r["status"], "total": float(r["total"])} for r in rows]


def _exports_link() -> str:
    return '</api/v2/exports/patterns:validate>; rel="https://api.nexaflow.example/rels/validate-pattern"'


@router.route("GET", "/v2/exports", batch=False)
def exports(req: ApiRequest):
    req.require("reports.view")
    runs = db.query("SELECT r.id, d.id AS report_id, d.name, r.started_at, r.row_count, r.status FROM report_runs r "
                    "JOIN report_definitions d ON d.id = r.report_id ORDER BY r.started_at DESC LIMIT 10")
    files = []
    for r in runs:
        period = r["started_at"].strftime("%Y-%m") if r["started_at"] else ""
        files.append({"run": r["id"], "report": r["report_id"], "report_name": r["name"], "status": r["status"],
                      "rows": r["row_count"], "created_at": r["started_at"].astimezone(timezone.utc).strftime(
                          "%Y-%m-%dT%H:%M:%SZ") if r["started_at"] else None,
                      "file_name": f"{_slug(r['name'])}-{period}.csv"})
    req.response_headers["Link"] = _exports_link()
    return {"exports": files, "settings": {"format": "csv", "delimiter": ",", "timezone": "Europe/London",
                                           "file_name_pattern": DEFAULT_PATTERN, "signed": True,
                                           "signing_key": "********"},
            "templates": "/api/v2/exports/templates"}


@router.route("POST", "/v2/exports/patterns:validate", batch=False)
def pattern_validate(req: ApiRequest):
    req.require("reports.view")
    body = req.json_object()
    pattern = text_field(body, "pattern", 1000, required=True)
    report, _ = report_rows(None, 1)
    period = text_field(body, "period", 20) or datetime.now(timezone.utc).strftime("%Y-%m")
    res = workers.call("export.pattern_check", {"pattern": pattern, "period": period,
                                                "report": {"id": report["id"], "name": report["name"],
                                                           "slug": _slug(report["name"]),
                                                           "dataset": report["dataset"]}},
                       inputs={"pattern": pattern}, actor=req.actor, request_ref="export-pattern")
    if not res.ok:
        raise service_failure(res, "invalid_pattern")
    return {"valid": True}


@router.route("GET", "/v2/exports/templates", batch=False)
def export_templates(req: ApiRequest):
    req.require("reports.view")
    res = workers.call("export.template_list", {}, inputs={}, actor=req.actor, request_ref="export-templates")
    if not res.ok:
        raise service_failure(res)
    return {"templates": res.result.get("templates") or []}


@router.route("POST", "/v2/exports/{template_id}/render", batch=False)
def export_render(req: ApiRequest, template_id: str):
    req.require("reports.view")
    if not TEMPLATE_ID.match(template_id):
        raise not_found("Unknown export template. GET /api/v2/exports/templates lists them.")
    body = req.json_object()
    report_id = body.get("report", 1)
    if isinstance(report_id, bool) or not isinstance(report_id, int):
        report_id = 1
    report, rows = report_rows(report_id)
    if report is None:
        raise not_found("Unknown report.")
    res = workers.call("export.render", {"id": template_id, "report": {"id": report["id"], "name": report["name"],
                                                                       "dataset": report["dataset"]},
                                         "rows": rows},
                       inputs={"id": template_id}, actor=req.actor, request_ref=template_id)
    if not res.ok:
        raise service_failure(res, "render_failed")
    return {"template": template_id, **res.result}
