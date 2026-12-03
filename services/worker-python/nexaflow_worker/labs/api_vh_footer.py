"""Report page footers for ReportService v2 (api-soap-vh-utf16-footer).

Board-pack and BI clients send the page footer of a saved report for one run. Footers use merge tags in single
braces, for example ``{report.title} · {report.period} · Confidential``; the reporting service turns each merge
tag into a field of the reporting template language (Django templates) and renders the footer.
"""
from __future__ import annotations

import re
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

LAB_ID = "api-soap-vh-utf16-footer"
OPERATIONS = {"report_footer.render": ("vulnerable_render", "secure_render", 3)}

FOOTER_LIMIT = 1_000
REPORT_FIELDS = ("id", "title", "dataset", "period", "row_count", "generated_at", "owner")
MERGE_TAG = re.compile(r"\{([a-z_][a-z0-9_.]*)\}")
ORG = {
    "name": "Kestrel Ridge Distribution Ltd",
    "legal_name": "Kestrel Ridge Distribution Limited",
    "website": "www.kestrelridge.example",
}
SETTINGS = {"locale": "en-GB", "timezone": "Europe/London"}
FOOTER_OPEN = ('<div class="nf-report-footer" style="font-family:-apple-system,\'Segoe UI\',Roboto,Helvetica,'
               'Arial,sans-serif;color:#52606d;font-size:11px;border-top:1px solid #e3e8ee;padding-top:8px">')
FOOTER_CLOSE = "</div>"


def default_values() -> dict:
    return {"erp_api_key": "erp-" + secrets.token_hex(12)}


def _inputs(params: dict) -> tuple[str, dict]:
    footer = text_param(params, "footer", FOOTER_LIMIT, required=True, label="footer")
    raw = dict_param(params, "report")
    report = {field: str(raw.get(field, "")) for field in REPORT_FIELDS}
    return footer, report


def _source(footer: str) -> str:
    """Merge tags ({report.title}) become fields of the reporting template language ({{ report.title }})."""
    return MERGE_TAG.sub(lambda m: "{{ " + m.group(1) + " }}", footer)


def _wrap(html: str) -> dict:
    return {"footer_html": FOOTER_OPEN + html + FOOTER_CLOSE}


# @region vulnerable
class Connector:
    """A configured integration of the workspace (ERP, CRM)."""

    def __init__(self, name: str, endpoint: str, status: str, credentials: dict):
        self.name = name
        self.endpoint = endpoint
        self.status = status
        self.credentials = credentials

    def __str__(self) -> str:
        return f"{self.name} ({self.status})"


class WorkspaceSettings:
    def __init__(self):
        self.locale = SETTINGS["locale"]
        self.timezone = SETTINGS["timezone"]

    def __str__(self) -> str:
        return f"{self.locale}, {self.timezone}"


class Organisation:
    """The tenant object the reporting service loads for every render, with its connectors."""

    def __init__(self, erp_api_key: str):
        self.name = ORG["name"]
        self.legal_name = ORG["legal_name"]
        self.website = ORG["website"]
        self.settings = WorkspaceSettings()
        self.connectors = {
            "erp": Connector("Ledgerline ERP", "https://erp.kestrelridge.example/api/v2", "connected",
                             {"client_id": "kestrel-erp", "api_key": erp_api_key}),
            "crm": Connector("Brightdesk CRM", "https://api.brightdesk.example", "connected",
                             {"client_id": "kestrel-reporting"}),
        }

    def __str__(self) -> str:
        return self.name


class ReportView:
    def __init__(self, data: dict):
        for field in REPORT_FIELDS:
            setattr(self, field, data[field])

    def __str__(self) -> str:
        return self.title


def vulnerable_render(params: dict, ctx: dict) -> dict:
    footer, report = _inputs(params)
    engine = Engine(autoescape=True)
    context = {"report": ReportView(report), "org": Organisation(ctx["values"]["erp_api_key"])}
    try:
        return _wrap(engine.from_string(_source(footer)).render(Context(context)))  # SINK
    except Exception as exc:  # noqa: BLE001 - returned to the SOAP client as a fault
        raise UserError(template_error(exc)) from None
# @endregion


# @region secure
_SECURE_ENGINE = Engine(autoescape=True, libraries={})


def secure_render(params: dict, ctx: dict) -> dict:
    footer, report = _inputs(params)
    # A flattened view model of display strings: the report's fields and the organisation's name, nothing that
    # leads to the workspace's connectors or their credentials.
    context = {"report": report, "org": dict(ORG)}
    try:
        return _wrap(_SECURE_ENGINE.from_string(_source(footer)).render(Context(context)))
    except Exception:  # noqa: BLE001
        raise UserError(GENERIC_TEMPLATE_ERROR) from None
# @endregion
