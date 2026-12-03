"""Customer letters for the SOAP DocumentService (api-soap-letter).

Older integrations (the CRM and the debt-collection agency's system) send a letter for a customer account: a
subject, the body text and a closing line. The service prints it on the company letterhead and returns the
letter as HTML. The closing is the sign-off above the sender's name ("Kind regards," or "Yours sincerely,").
"""
from __future__ import annotations

from pathlib import Path

import jinja2
from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

from ..errors import UserError
from .common import GENERIC_TEMPLATE_ERROR, dict_param, template_error, text_param

LAB_ID = "api-soap-letter-closing"
OPERATIONS = {"api.soap.letter": ("vulnerable_render", "secure_render", 5)}

TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates"
LAYOUT_FILE = "letter.html"
CLOSING_SLOT = "{{ closing }}"
DEFAULT_CLOSING = "Kind regards,"
CLOSING_LIMIT = 1_000
BODY_LIMIT = 10_000
SUBJECT_LIMIT = 200

LETTER_FIELDS = ("date", "reference", "subject")
CUSTOMER_FIELDS = ("name", "contact_name", "address_line1", "city", "postcode", "country")
SENDER_FIELDS = ("full_name", "title", "company", "email")
ORG_FIELDS = ("name", "legal_name", "address", "support_email", "vat_number")


def _pick(raw: dict, fields: tuple) -> dict:
    return {k: str(raw.get(k, "") or "") for k in fields}


def _model(params: dict) -> tuple[dict, str]:
    letter = _pick(dict_param(params, "letter"), LETTER_FIELDS)
    if len(letter["subject"]) > SUBJECT_LIMIT:
        raise UserError(f"The subject is longer than {SUBJECT_LIMIT} characters.")
    body = text_param(params, "body", BODY_LIMIT, required=True, label="letter body")
    closing = text_param(params, "closing", CLOSING_LIMIT, label="closing").strip() or DEFAULT_CLOSING
    paragraphs = [p.strip() for p in body.replace("\r\n", "\n").split("\n\n") if p.strip()]
    model = {"letter": letter, "paragraphs": paragraphs,
             "customer": _pick(dict_param(params, "customer"), CUSTOMER_FIELDS),
             "sender": _pick(dict_param(params, "sender"), SENDER_FIELDS),
             "org": _pick(dict_param(params, "org"), ORG_FIELDS)}
    return model, closing


def _layout_source() -> str:
    return (TEMPLATES_DIR / LAYOUT_FILE).read_text("utf-8")


# @region vulnerable
def vulnerable_render(params: dict, ctx: dict) -> dict:
    model, closing = _model(params)
    env = Environment(autoescape=True)
    # The closing is written into the letterhead layout so that it can use merge fields such as
    # {{ sender.full_name }} ("Kind regards, {{ sender.full_name }}").
    source = _layout_source().replace(CLOSING_SLOT, closing)
    try:
        html = env.from_string(source).render(**model)  # SINK
    except Exception as exc:  # noqa: BLE001 - returned to the SOAP client as a fault
        raise UserError(template_error(exc)) from None
    return {"html": html}
# @endregion


# @region secure
_SECURE_ENV = Environment(
    loader=FileSystemLoader(str(TEMPLATES_DIR)),
    autoescape=select_autoescape(["html"]),
    undefined=StrictUndefined,
)


def secure_render(params: dict, ctx: dict) -> dict:
    model, closing = _model(params)
    try:
        # The letterhead is a fixed file; the closing is a value that {{ closing }} prints as escaped text.
        html = _SECURE_ENV.get_template(LAYOUT_FILE).render(**model, closing=closing)
    except jinja2.TemplateError:
        raise UserError(GENERIC_TEMPLATE_ERROR) from None
    return {"html": html}
# @endregion
