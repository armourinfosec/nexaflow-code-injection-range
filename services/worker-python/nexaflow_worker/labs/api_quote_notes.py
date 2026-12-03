"""Quote preview for the partner and mobile API (api-quote-notes).

Partner apps and the sales mobile app send a draft quote with a list of notes. A note addressed to the
customer is printed on the quote, under the totals; internal notes stay with the sales team.
"""
from __future__ import annotations

from pathlib import Path

import jinja2
from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

from ..errors import UserError
from .common import GENERIC_TEMPLATE_ERROR, dict_param, money, template_error

LAB_ID = "api-rest-quote-notes"
OPERATIONS = {"quote.preview": ("vulnerable_preview", "secure_preview", 5)}

TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates"
LAYOUT_FILE = "quote.html"
NOTES_BLOCK = '{% for note in customer_notes %}<p class="nf-quote-note">{{ note }}</p>{% endfor %}'
NOTE_LIMIT = 2_000
MAX_NOTES = 20
AUDIENCES = ("customer", "internal")

_QUOTE_DEFAULTS = {"number": "", "issue_date": "", "valid_until": "", "currency": "GBP", "subtotal": 0,
                   "tax_total": 0, "total": 0}
_CUSTOMER_DEFAULTS = {"name": "", "account_number": "", "address_line1": "", "city": "", "postcode": "",
                      "country": ""}
_LINE_DEFAULTS = {"sku": "", "description": "", "quantity": 0, "unit_price": 0, "line_total": 0}
_ORG_DEFAULTS = {"name": "", "legal_name": "", "address": "", "support_email": "", "vat_number": ""}


def _customer_notes(params: dict) -> list[str]:
    notes = params.get("notes")
    if notes is None:
        return []
    if not isinstance(notes, list) or len(notes) > MAX_NOTES:
        raise UserError("notes must be a list of at most 20 objects.")
    texts = []
    for note in notes:
        if not isinstance(note, dict) or note.get("audience") not in AUDIENCES or not isinstance(note.get("text"), str):
            raise UserError("Each note needs an audience (customer or internal) and a text.")
        if len(note["text"]) > NOTE_LIMIT:
            raise UserError(f"A note is longer than {NOTE_LIMIT:,} characters.")
        if note["audience"] == "customer" and note["text"].strip():
            texts.append(note["text"])
    return texts


def _model(params: dict) -> tuple[dict, dict, list[str]]:
    raw = dict_param(params, "quote")
    quote = {**_QUOTE_DEFAULTS, **{k: v for k, v in raw.items() if k in _QUOTE_DEFAULTS}}
    quote["customer"] = {**_CUSTOMER_DEFAULTS, **{k: v for k, v in dict_param(raw, "customer").items()
                                                  if k in _CUSTOMER_DEFAULTS}}
    lines = raw.get("lines") if isinstance(raw.get("lines"), list) else []
    quote["lines"] = [{**_LINE_DEFAULTS, **{k: v for k, v in line.items() if k in _LINE_DEFAULTS}}
                      for line in lines[:100] if isinstance(line, dict)]
    org = {**_ORG_DEFAULTS, **{k: v for k, v in dict_param(params, "org").items() if k in _ORG_DEFAULTS}}
    return quote, org, _customer_notes(params)


def _layout_source() -> str:
    return (TEMPLATES_DIR / LAYOUT_FILE).read_text("utf-8")


# @region vulnerable
def vulnerable_preview(params: dict, ctx: dict) -> dict:
    quote, org, notes = _model(params)
    env = Environment(autoescape=True)
    env.filters["money"] = money
    # Customer notes are written straight into the layout, one paragraph each, so a note can use merge
    # fields such as {{ quote.number }}.
    paragraphs = "".join(f'<p class="nf-quote-note">{text}</p>' for text in notes)
    source = _layout_source().replace(NOTES_BLOCK, paragraphs)
    try:
        html = env.from_string(source).render(quote=quote, org=org, customer_notes=notes)  # SINK
    except Exception as exc:  # noqa: BLE001 - returned to the API client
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
    quote, org, notes = _model(params)
    try:
        # The layout is a fixed file; the notes are a list of strings the loop prints as escaped text.
        html = _SECURE_ENV.get_template(LAYOUT_FILE).render(quote=quote, org=org, customer_notes=notes)
    except jinja2.TemplateError:
        raise UserError(GENERIC_TEMPLATE_ERROR) from None
    return {"html": html}
# @endregion
