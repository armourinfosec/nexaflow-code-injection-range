"""Invoice preview (render-invoice).

NexaFlow renders the customer-facing invoice from the company layout. Finance staff add a free-text
"Notes to customer" block to each invoice, which is printed under the totals.
"""
from __future__ import annotations

from pathlib import Path

import jinja2
from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

from ..errors import UserError
from .common import GENERIC_TEMPLATE_ERROR, dict_param, money, template_error, text_param

LAB_ID = "ssti-basic-invoice-note"
OPERATIONS = {"invoice.preview": ("vulnerable_preview", "secure_preview", 5)}

TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates"
LAYOUT_FILE = "invoice.html"
NOTE_LIMIT = 4_000

_INVOICE_DEFAULTS = {"number": "", "issue_date": "", "due_date": "", "currency": "EUR", "status": "", "terms": "",
                     "subtotal": 0, "tax_total": 0, "discount_total": 0, "total": 0}
_CUSTOMER_DEFAULTS = {"name": "", "account_number": "", "address_line1": "", "city": "", "postcode": "",
                      "country": "", "billing_email": ""}
_LINE_DEFAULTS = {"description": "", "quantity": 0, "unit_price": 0, "tax_rate": 0, "line_total": 0}
_ORG_DEFAULTS = {"name": "", "legal_name": "", "address": "", "support_email": "", "vat_number": ""}


def _model(params: dict) -> tuple[dict, dict, str]:
    raw = dict_param(params, "invoice")
    invoice = {**_INVOICE_DEFAULTS, **{k: v for k, v in raw.items() if k in _INVOICE_DEFAULTS}}
    invoice["customer"] = {**_CUSTOMER_DEFAULTS, **{k: v for k, v in dict_param(raw, "customer").items()
                                                    if k in _CUSTOMER_DEFAULTS}}
    lines = raw.get("lines") if isinstance(raw.get("lines"), list) else []
    invoice["lines"] = [{**_LINE_DEFAULTS, **{k: v for k, v in line.items() if k in _LINE_DEFAULTS}}
                        for line in lines[:200] if isinstance(line, dict)]
    org = {**_ORG_DEFAULTS, **{k: v for k, v in dict_param(params, "org").items() if k in _ORG_DEFAULTS}}
    note = text_param(params, "customer_note", NOTE_LIMIT, label="note")
    return invoice, org, note


def _layout_source() -> str:
    return (TEMPLATES_DIR / LAYOUT_FILE).read_text("utf-8")


# @region vulnerable
def vulnerable_preview(params: dict, ctx: dict) -> dict:
    invoice, org, note = _model(params)
    env = Environment(autoescape=True)
    env.filters["money"] = money
    # The note is pasted into the layout so finance can use merge fields such as {{ invoice.number }}.
    source = _layout_source().replace("{{ customer_note }}", note)
    try:
        html = env.from_string(source).render(invoice=invoice, org=org, customer_note=note)  # SINK
    except Exception as exc:  # noqa: BLE001 - shown to the template author
        raise UserError(template_error(exc)) from None
    return {"html": html}
# @endregion


# @region secure
_SECURE_ENV = Environment(
    loader=FileSystemLoader(str(TEMPLATES_DIR)),
    autoescape=select_autoescape(["html"]),
    undefined=StrictUndefined,
)
_SECURE_ENV.filters["money"] = money


def secure_preview(params: dict, ctx: dict) -> dict:
    invoice, org, note = _model(params)
    try:
        # Static, version-controlled layout; the note is data, never template source.
        html = _SECURE_ENV.get_template(LAYOUT_FILE).render(invoice=invoice, org=org, customer_note=note)
    except jinja2.TemplateError:
        raise UserError(GENERIC_TEMPLATE_ERROR) from None
    return {"html": html}
# @endregion
