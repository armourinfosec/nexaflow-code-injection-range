"""Small helpers shared by the lab modules (formatting, input limits, error text)."""
from __future__ import annotations

from decimal import Decimal, InvalidOperation

from ..errors import UserError

TEMPLATE_LIMIT = 20_000
EXPRESSION_LIMIT = 500


def text_param(params: dict, key: str, limit: int, required: bool = False, label: str = "value") -> str:
    value = params.get(key, "")
    if value is None:
        value = ""
    if not isinstance(value, (str, int, float)):
        raise UserError("The request contains an invalid value.")
    value = str(value)
    if required and not value.strip():
        raise UserError(f"Enter a {label}.")
    if len(value) > limit:
        raise UserError(f"The {label} is longer than {limit:,} characters.")
    return value


def dict_param(params: dict, key: str) -> dict:
    value = params.get(key) or {}
    return value if isinstance(value, dict) else {}


def money(value, currency: str = "") -> str:
    try:
        amount = Decimal(str(value if value not in (None, "") else 0))
    except (InvalidOperation, ValueError):
        return str(value)
    text = f"{amount:,.2f}"
    return f"{currency} {text}".strip() if currency else text


def template_error(exc: Exception) -> str:
    """The engine's own message, the way a product surfaces it to template authors."""
    message = getattr(exc, "message", None) or str(exc) or exc.__class__.__name__
    lineno = getattr(exc, "lineno", None)
    where = f" (line {lineno})" if lineno else ""
    if exc.__class__.__module__.startswith(("jinja2", "django")):
        return f"Template error: {message}{where}"
    return f"Template error: {exc.__class__.__name__}: {message}{where}"


GENERIC_TEMPLATE_ERROR = "The template could not be rendered."
