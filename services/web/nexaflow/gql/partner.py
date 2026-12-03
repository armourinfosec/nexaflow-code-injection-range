"""The partner API (/graphql/partner): saved reports for reseller portals that show them in their own branding.

Partners receive this schema with their onboarding pack, so the endpoint does not answer introspection. The
header resolver calls the reporting service (workers.call, which also reports the call); nothing here
compiles or renders a header.
"""
from __future__ import annotations

from datetime import datetime, timezone

from graphql import build_schema

from .. import db, samples, workers
from .common import Context, not_found, pk_of, service_result, text, to_global_id

HEADER_LIMIT = 20_000

SDL = '''
"""NexaFlow partner API: saved reports and report headers for partner portals."""
schema {
  query: Query
}

type Query {
  """The partner workspace the API key belongs to."""
  partner: Partner!
  """Saved reports the partner portal can show."""
  reports: [PartnerReport!]!
  """
  The header of a saved report, rendered for a partner portal: the report's saved layout, or the portal's own
  header layout.
  """
  reportHeader(reportId: ID!, period: String, headerTemplate: String): ReportHeader!
}

type Partner {
  workspace: String!
  legalName: String!
  website: String!
  """The account the API key belongs to."""
  account: String!
}

type PartnerReport {
  id: ID!
  name: String!
  description: String!
  dataset: String!
  """Name of the report's saved layout."""
  layout: String
}

type ReportHeader {
  reportId: ID!
  title: String!
  """Name of the saved layout the header comes from, or custom for a portal's own header layout."""
  layout: String
  """The header (HTML)."""
  html: String!
}
'''

REPORT_SQL = ("SELECT d.*, u.full_name AS owner, l.name AS layout, l.header_template FROM report_definitions d "
              "LEFT JOIN users u ON u.id = d.owner_id LEFT JOIN report_layouts l ON l.id = d.layout_id")


def _ctx(info) -> Context:
    return info.context


def resolve_partner(_, info):
    o = samples.org()
    return {"workspace": o["name"], "legalName": o["legal_name"], "website": o["website"],
            "account": _ctx(info).user["username"]}


def resolve_reports(_, info):
    _ctx(info).require("reports.view")
    return [{"id": to_global_id("Report", r["id"]), "name": r["name"], "description": r["description"],
             "dataset": r["dataset"], "layout": r["layout"]} for r in db.query(REPORT_SQL + " ORDER BY d.id")]


def resolve_report_header(_, info, reportId, period=None, headerTemplate=None):
    ctx = _ctx(info)
    ctx.require("reports.view")
    header = text(headerTemplate, "headerTemplate", HEADER_LIMIT)
    now = datetime.now(timezone.utc)
    period = text(period, "period", 60).strip() or now.strftime("%B %Y")
    report = db.query(REPORT_SQL + " WHERE d.id = %s", (pk_of(reportId, "Report", "report"),), one=True)
    if report is None:
        raise not_found("Unknown report.")
    row_count = db.scalar("SELECT row_count FROM report_runs WHERE report_id = %s AND status = 'completed' "
                          "ORDER BY started_at DESC LIMIT 1", (report["id"],)) or 0
    meta = {"id": str(report["id"]), "name": report["name"], "title": report["name"],
            "description": report["description"], "dataset": report["dataset"], "period": period,
            "row_count": str(row_count), "generated_at": now.strftime("%d %b %Y %H:%M"),
            "owner": report["owner"] or ctx.user["full_name"]}
    source = header if header.strip() else (report["header_template"] or "<h1>{{ report.title }}</h1>")
    res = workers.call("api.gql.layout", {"header": source, "report": meta},
                       inputs={"headerTemplate": header, "period": period}, actor=ctx.actor,
                       request_ref=f"report-{report['id']}")
    result = service_result(res)
    return {"reportId": to_global_id("Report", report["id"]), "title": report["name"],
            "layout": "custom" if header.strip() else report["layout"], "html": result.get("header_html", "")}


def build():
    schema = build_schema(SDL)
    fields = schema.type_map["Query"].fields
    fields["partner"].resolve = resolve_partner
    fields["reports"].resolve = resolve_reports
    fields["reportHeader"].resolve = resolve_report_header
    return schema


SCHEMA = build()
RATE_LIMITED_FIELDS: dict[str, str] = {}
