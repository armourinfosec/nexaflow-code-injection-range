"""Cover notes for DocumentService v2 (api-soap-vh-mtom-cover-note).

The mailroom and the CRM send a cover note for a mailing to a customer: a subject and the note itself. The
service prints it on the company letterhead and returns it as HTML. The note's paragraphs are separated by a
blank line; a single line break inside a paragraph is kept.
"""
from __future__ import annotations

import html
import re
from pathlib import Path

import jinja2
from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape
from markupsafe import Markup

from ..errors import UserError
from .common import GENERIC_TEMPLATE_ERROR, dict_param, template_error, text_param

LAB_ID = "api-soap-vh-mtom-cover-note"
OPERATIONS = {"cover_note.render": ("vulnerable_render", "secure_render", 3)}

TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates"
LAYOUT_FILE = "cover_note.html"
NOTE_SLOT = "{{ note }}"
SUBJECT_LIMIT = 200
NOTE_LIMIT = 4_000
PARAGRAPH_BREAK = re.compile(r"\n[ \t]*\n")

LETTER_FIELDS = ("date", "reference")
CUSTOMER_FIELDS = ("name", "contact_name", "address_line1", "city", "postcode", "country")
SENDER_FIELDS = ("full_name", "title", "company", "email")
ORG_FIELDS = ("name", "legal_name", "address", "support_email", "vat_number", "website")


def _pick(raw: dict, fields: tuple) -> dict:
    return {k: str(raw.get(k, "") or "") for k in fields}


def _model(params: dict) -> tuple[dict, str]:
    subject = text_param(params, "subject", SUBJECT_LIMIT, required=True, label="subject")
    note = text_param(params, "note", NOTE_LIMIT, required=True, label="note")
    model = {"subject": subject, "letter": _pick(dict_param(params, "letter"), LETTER_FIELDS),
             "customer": _pick(dict_param(params, "customer"), CUSTOMER_FIELDS),
             "sender": _pick(dict_param(params, "sender"), SENDER_FIELDS),
             "org": _pick(dict_param(params, "org"), ORG_FIELDS)}
    return model, note


def _note_html(note: str) -> str:
    """The note as HTML paragraphs: every line escaped (&, <, >), single line breaks kept as <br>."""
    paragraphs = [p.strip() for p in PARAGRAPH_BREAK.split(note.replace("\r\n", "\n")) if p.strip()]
    lines = ([html.escape(line.strip(), quote=False) for line in p.split("\n")] for p in paragraphs)
    return "".join("<p>" + "<br>".join(escaped) + "</p>" for escaped in lines)


def _layout_source() -> str:
    return (TEMPLATES_DIR / LAYOUT_FILE).read_text("utf-8")


# @region vulnerable
def vulnerable_render(params: dict, ctx: dict) -> dict:
    model, note = _model(params)
    env = Environment(autoescape=True)
    # The note is already escaped HTML, so it goes straight into the layout in place of its slot.
    source = _layout_source().replace(NOTE_SLOT, _note_html(note))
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
    model, note = _model(params)
    try:
        # The layout is a fixed file; the note is data: escaped paragraphs that {{ note }} prints as they are.
        html = _SECURE_ENV.get_template(LAYOUT_FILE).render(**model, note=Markup(_note_html(note)))
    except jinja2.TemplateError:
        raise UserError(GENERIC_TEMPLATE_ERROR) from None
    return {"html": html}
# @endregion
