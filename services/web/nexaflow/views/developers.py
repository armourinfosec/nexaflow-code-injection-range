"""Developers: the REST API, its documents, the JavaScript client, the SOAP services and the signed-in user's
API key."""
from __future__ import annotations

from flask import Blueprint, g, render_template, request

from ..api.keys import api_key
from ..auth import login_required

bp = Blueprint("developers", __name__)

# The SOAP services and the operations documented for integrators (each WSDL describes its service in full).
# Version 2 services live under /soap/v2/<Service> (`path`).
SOAP_SERVICES = [
    {"name": "DocumentService", "protocols": "SOAP 1.1, SOAP 1.2", "purpose": "Customer documents",
     "operations": ["ListDocuments", "GetDocument"]},
    {"name": "TemplateService", "protocols": "SOAP 1.1", "purpose": "Customer e-mail and workflow notification templates",
     "operations": ["ListTemplates", "PreviewTemplate", "ValidateTemplate"]},
    {"name": "ReportService", "protocols": "SOAP 1.1", "purpose": "Saved reports and their headers",
     "operations": ["ListReports", "RenderHeader"]},
    {"name": "RatingService", "protocols": "SOAP 1.1", "purpose": "Customer ratings and discount formulas",
     "operations": ["GetCustomerRating", "QuoteDiscount", "QuoteWithRateCard"]},
    {"name": "ContractService", "protocols": "SOAP 1.1, WS-Security UsernameToken",
     "purpose": "Contract clause library and the contracts office",
     "operations": ["ListClauses", "RenderClause", "GetContractsOffice"]},
    {"name": "AutomationService", "protocols": "SOAP 1.1", "purpose": "Event records and transform pipelines",
     "operations": ["ListEvents", "RunTransforms", "FireTrigger"]},
    {"name": "ApprovalService", "protocols": "SOAP 1.1", "purpose": "Purchase approvals for ERP and procurement",
     "operations": ["ListApprovals"]},
    {"name": "DocumentService", "path": "v2/DocumentService", "version": "4.0", "protocols": "SOAP 1.1",
     "purpose": "Customer documents and cover notes", "operations": ["ListDocuments", "RenderCoverNote"]},
    {"name": "TemplateService", "path": "v2/TemplateService", "version": "3.0", "protocols": "SOAP 1.1",
     "purpose": "The approvals digest", "operations": ["GetDigestSchedule", "QueueDigest"]},
    {"name": "ReportService", "path": "v2/ReportService", "version": "3.0", "protocols": "SOAP 1.1",
     "purpose": "Saved reports and their page footers", "operations": ["ListReports", "RenderFooter"]},
    {"name": "RatingService", "path": "v2/RatingService", "version": "2.0", "protocols": "SOAP 1.1",
     "purpose": "Customer ratings and discount formulas", "operations": ["GetCustomerRating", "QuoteDiscountV2"]},
]


@bp.get("/developers")
@login_required
def index():
    base = request.host_url.rstrip("/")
    return render_template("developers.html", api_key=api_key(g.user["username"]), base_url=base,
                           soap_services=SOAP_SERVICES)
