"""Report headers for the SOAP ReportService (api-soap-report).

The board-pack generator and other older reporting clients ask the ReportService for the rendered header of a
saved report. By default the header comes from the report's own layout; clients that support the 2019 layout
schema can send their own header, written in the reporting template language (Django templates) with fields
such as {{ report.title }} and {{ org.name }}.
"""
from __future__ import annotations

import secrets

import django
from django.conf import settings

if not settings.configured:
    settings.configure(DEBUG=False, USE_I18N=False, USE_TZ=False, INSTALLED_APPS=[],
                       DEFAULT_CHARSET="utf-8", TEMPLATES=[])
    django.setup()

from django.template import Context, Engine  # noqa: E402

from ..errors import UserError  # noqa: E402
from .common import GENERIC_TEMPLATE_ERROR, dict_param, template_error, text_param  # noqa: E402

LAB_ID = "api-soap-report-namespace"
OPERATIONS = {"api.soap.report": ("vulnerable_render", "secure_render", 5)}

HEADER_LIMIT = 20_000
REPORT_FIELDS = ("id", "name", "title", "description", "dataset", "period", "row_count", "generated_at", "owner")
ORG = {
    "name": "Kestrel Ridge Distribution Ltd",
    "legal_name": "Kestrel Ridge Distribution Limited",
    "website": "www.kestrelridge.example",
}
SETTINGS = {"locale": "en-GB", "timezone": "Europe/London", "currency": "GBP"}


def default_values() -> dict:
    return {"erp_api_key": "erp-" + secrets.token_hex(12)}


def _inputs(params: dict) -> tuple[str, dict]:
    header = text_param(params, "header", HEADER_LIMIT, required=True, label="header")
    raw = dict_param(params, "report")
    report = {field: str(raw.get(field, "")) for field in REPORT_FIELDS}
    return header, report


# @region vulnerable
class Connector:
    """A configured integration of the workspace (ERP, warehouse, CRM)."""

    def __init__(self, system: str, endpoint: str, status: str, credentials: dict):
        self.system = system
        self.endpoint = endpoint
        self.status = status
        self.credentials = credentials

    def __str__(self) -> str:
        return f"{self.system} ({self.status})"

    def __repr__(self) -> str:
        return f"<Connector: {self}>"


class WorkspaceSettings:
    def __init__(self, erp_api_key: str):
        self.locale = SETTINGS["locale"]
        self.timezone = SETTINGS["timezone"]
        self.currency = SETTINGS["currency"]
        self.connectors = {
            "erp": Connector("SAP S/4HANA Cloud", "https://erp.kestrelridge.example/api", "connected",
                             {"client_id": "krd-board-pack", "api_key": erp_api_key}),
            "crm": Connector("HubSpot", "https://api.hubapi.example", "connected", {"client_id": "krd-reporting"}),
        }

    def __str__(self) -> str:
        return f"{self.locale}, {self.timezone}, {self.currency}"

    def __repr__(self) -> str:
        return f"<WorkspaceSettings: {self} ({len(self.connectors)} connectors)>"


class Organisation:
    """The tenant object the reporting service loads for every render."""

    def __init__(self, erp_api_key: str):
        self.name = ORG["name"]
        self.legal_name = ORG["legal_name"]
        self.website = ORG["website"]
        self.settings = WorkspaceSettings(erp_api_key)

    def __str__(self) -> str:
        return self.name


class ReportView:
    def __init__(self, data: dict):
        for field in REPORT_FIELDS:
            setattr(self, field, data[field])

    def __str__(self) -> str:
        return self.title


def vulnerable_render(params: dict, ctx: dict) -> dict:
    header, report = _inputs(params)
    engine = Engine(autoescape=True)
    context = {"report": ReportView(report), "org": Organisation(ctx["values"]["erp_api_key"])}
    try:
        return {"header_html": engine.from_string(header).render(Context(context))}  # SINK
    except Exception as exc:  # noqa: BLE001 - returned to the SOAP client as a fault
        raise UserError(template_error(exc)) from None
# @endregion


# @region secure
_SECURE_ENGINE = Engine(autoescape=True, libraries={})


def secure_render(params: dict, ctx: dict) -> dict:
    header, report = _inputs(params)
    # A view model of display strings: a header can show the report and the organisation's name, and
    # nothing else is reachable.
    context = {"report": report, "org": {**ORG, "settings": dict(SETTINGS)}}
    try:
        return {"header_html": _SECURE_ENGINE.from_string(header).render(Context(context))}
    except Exception:  # noqa: BLE001
        raise UserError(GENERIC_TEMPLATE_ERROR) from None
# @endregion
