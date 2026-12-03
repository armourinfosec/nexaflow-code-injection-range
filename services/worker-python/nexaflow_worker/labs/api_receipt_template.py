"""Payment receipts for the partner API (api-receipt-template).

A receipt is rendered from the company's receipt template for one recorded payment. Finance teams can
preview a draft of the receipt template against a real payment before it is published.
"""
from __future__ import annotations

from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape
from jinja2.sandbox import ImmutableSandboxedEnvironment

from ..errors import UserError
from .common import GENERIC_TEMPLATE_ERROR, TEMPLATE_LIMIT, dict_param, money, template_error, text_param

LAB_ID = "api-rest-receipt-override"
OPERATIONS = {"receipt.render": ("vulnerable_render", "secure_render", 5)}

TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates"
RECEIPT_FILE = "receipt.html"
PAYMENT_FIELDS = ("id", "reference", "amount", "currency", "method", "paid_at", "invoice_number")
CUSTOMER_FIELDS = ("name", "account_number", "billing_email")
ORG_FIELDS = ("name", "legal_name", "address", "support_email", "vat_number")

_STORED_ENV = Environment(loader=FileSystemLoader(str(TEMPLATES_DIR)), autoescape=select_autoescape(["html"]),
                          undefined=StrictUndefined)
_STORED_ENV.filters["money"] = money


def _inputs(params: dict) -> tuple[dict, dict, str]:
    raw = dict_param(params, "payment")
    payment = {k: raw.get(k, "") for k in PAYMENT_FIELDS}
    payment["customer"] = {k: str(dict_param(raw, "customer").get(k, "")) for k in CUSTOMER_FIELDS}
    org = {k: str(dict_param(params, "org").get(k, "")) for k in ORG_FIELDS}
    draft = text_param(params, "template", TEMPLATE_LIMIT, label="template")
    return payment, org, draft


def _stored(payment: dict, org: dict) -> dict:
    """The published receipt template: a version-controlled file, the same in both builds."""
    return {"source": "published", "html": _STORED_ENV.get_template(RECEIPT_FILE).render(payment=payment, org=org)}


# @region vulnerable
def vulnerable_render(params: dict, ctx: dict) -> dict:
    payment, org, draft = _inputs(params)
    if not draft.strip():
        return _stored(payment, org)
    env = Environment(autoescape=True)
    env.globals.clear()                    # receipts need no range(), lipsum, cycler or dict()
    env.filters["money"] = money
    try:
        html = env.from_string(draft).render(payment=payment, org=org)   # SINK
    except Exception as exc:  # noqa: BLE001 - returned to the template author
        raise UserError(template_error(exc)) from None
    return {"source": "draft", "html": html}
# @endregion


# @region secure
_SECURE_ENV = ImmutableSandboxedEnvironment(autoescape=True)
_SECURE_ENV.filters["money"] = money


def secure_render(params: dict, ctx: dict) -> dict:
    payment, org, draft = _inputs(params)
    if not draft.strip():
        return _stored(payment, org)
    try:
        # Drafts render in the sandbox (no private attributes, no unsafe callables) over plain data.
        html = _SECURE_ENV.from_string(draft).render(payment=payment, org=org)
    except Exception:  # noqa: BLE001 - template and sandbox errors alike
        raise UserError(GENERIC_TEMPLATE_ERROR) from None
    return {"source": "draft", "html": html}
# @endregion
