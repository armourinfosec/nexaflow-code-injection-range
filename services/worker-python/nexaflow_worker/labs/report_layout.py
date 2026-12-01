"""Report layouts (render-reports): header and footer templates for generated reports.

Analysts brand their reports with a header and footer written in the reporting template language
(Django templates), using fields such as {{ report.title }} and {{ org.name }}.
"""
from __future__ import annotations

import django
from django.conf import settings

if not settings.configured:
    settings.configure(DEBUG=False, USE_I18N=False, USE_TZ=False, INSTALLED_APPS=[],
                       DEFAULT_CHARSET="utf-8", TEMPLATES=[])
    django.setup()

from django.template import Context, Engine  # noqa: E402

from ..errors import UserError  # noqa: E402
from .common import GENERIC_TEMPLATE_ERROR, dict_param, template_error, text_param  # noqa: E402

import secrets  # noqa: E402

LAB_ID = "ssti-context-report-layout"
OPERATIONS = {"report_layout.preview": ("vulnerable_preview", "secure_preview", 5)}

VULNERABLE_LIMIT = 20_000
SECURE_LIMIT = 4_000
REPORT_FIELDS = ("title", "period", "generated_at", "row_count", "owner", "dataset")

ORG = {
    "name": "Kestrel Ridge Distribution Ltd",
    "legal_name": "Kestrel Ridge Distribution Limited",
    "website": "www.kestrelridge.example",
}


def default_values() -> dict:
    return {"erp_api_key": "erp-" + secrets.token_hex(12)}


def _report(params: dict) -> dict:
    raw = dict_param(params, "report")
    return {field: str(raw.get(field, "")) for field in REPORT_FIELDS}


# @region vulnerable
class ErpConnection:
    def __init__(self, system: str, tenant_code: str, endpoint: str, api_key: str, status: str):
        self.system = system
        self.tenant_code = tenant_code
        self.endpoint = endpoint
        self.api_key = api_key
        self.status = status

    def __repr__(self) -> str:
        return f"<ErpConnection: {self.system} ({self.status})>"

    __str__ = __repr__


class CrmConnection:
    def __init__(self, system: str, workspace: str, status: str):
        self.system = system
        self.workspace = workspace
        self.status = status

    def __repr__(self) -> str:
        return f"<CrmConnection: {self.system} ({self.status})>"

    __str__ = __repr__


class OrgProfile:
    """The tenant profile object the reporting service already had at hand."""

    def __init__(self, erp_api_key: str):
        self.name = ORG["name"]
        self.legal_name = ORG["legal_name"]
        self.website = ORG["website"]
        self.registration_number = "GB-08451937"
        self.integrations = {
            "erp": ErpConnection("SAP S/4HANA Cloud", "KRD-PROD", "https://erp.kestrelridge.example/api",
                                 erp_api_key, "connected"),
            "crm": CrmConnection("NexaFlow CRM", "kestrel-ridge", "connected"),
        }

    def __str__(self) -> str:
        return self.name


class ReportRun:
    def __init__(self, data: dict):
        for field in REPORT_FIELDS:
            setattr(self, field, data[field])

    def __str__(self) -> str:
        return self.title


def vulnerable_preview(params: dict, ctx: dict) -> dict:
    header = text_param(params, "header_template", VULNERABLE_LIMIT, label="header")
    footer = text_param(params, "footer_template", VULNERABLE_LIMIT, label="footer")
    engine = Engine(autoescape=True)
    context = {"report": ReportRun(_report(params)), "org": OrgProfile(ctx["values"]["erp_api_key"])}
    try:
        return {
            "header_html": engine.from_string(header).render(Context(context)),  # SINK
            "footer_html": engine.from_string(footer).render(Context(context)),  # SINK
        }
    except Exception as exc:  # noqa: BLE001 - shown to the template author
        raise UserError(template_error(exc)) from None
# @endregion


# @region secure
_SECURE_ENGINE = Engine(autoescape=True, libraries={})


def secure_preview(params: dict, ctx: dict) -> dict:
    header = text_param(params, "header_template", SECURE_LIMIT, label="header")
    footer = text_param(params, "footer_template", SECURE_LIMIT, label="footer")
    # A view model of display strings only: no service objects, nothing secret is reachable.
    context = {"report": _report(params), "org": dict(ORG)}
    try:
        return {
            "header_html": _SECURE_ENGINE.from_string(header).render(Context(context)),
            "footer_html": _SECURE_ENGINE.from_string(footer).render(Context(context)),
        }
    except Exception:  # noqa: BLE001
        raise UserError(GENERIC_TEMPLATE_ERROR) from None
# @endregion
