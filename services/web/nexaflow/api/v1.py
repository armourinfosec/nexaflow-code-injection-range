"""NexaFlow REST API v1 (retired). Still answered for the partners that have not moved to v2 yet."""
from __future__ import annotations

from .core import ApiRequest, bad_request, router
from .v2 import render_statement

SUNSET = "Wed, 31 Mar 2027 00:00:00 GMT"


@router.route("GET", "/v1", public=True, batch=False)
def index(req: ApiRequest):
    req.response_headers.update({"Deprecation": "true", "Sunset": SUNSET})
    return {"name": "NexaFlow API", "version": "1.9", "status": "retired", "documentation": "/api/v1/openapi.json",
            "successor": "/api/v2"}


@router.route("GET", "/v1/customers/{account}/statement", batch=False)
def customer_statement(req: ApiRequest, account: str):
    req.require("invoices.view")
    footer = req.args.get("footer", "")
    if len(footer) > 2000:
        raise bad_request("footer is longer than 2,000 characters.", "footer")
    customer, period, rows, totals, html = render_statement(req, account, footer)
    req.response_headers.update({
        "Deprecation": "true", "Sunset": SUNSET,
        "Link": f'</api/v2/customers/{customer["account_number"]}/statement>; rel="successor-version"'})
    return {"account": customer["account_number"], "customer_name": customer["name"],
            "period_start": period["from"].isoformat(), "period_end": period["to"].isoformat(),
            "invoice_count": len(rows), "balance": f"{totals['balance']:.2f}", "statement_html": html}
