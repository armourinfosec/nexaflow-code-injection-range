"""Discount quotes for RatingService v2 (api-soap-vh-rating-nfkc).

Version 2 of the rating service answers the same quotes as version 1 (customer, subtotal, quantity and the
deal desk's discount formula, for example ``subtotal * 0.05 if customer.segment == 'Gold' else 0``). The XML
gateway in front of version 2 refuses formulas that look like code; the formulas themselves are evaluated as
before.
"""
from __future__ import annotations

from types import SimpleNamespace

from ..errors import UserError
from .api_soap_rating import FORMULA_GLOBALS, DiscountFormula, _inputs as _quote_inputs, _result
from .common import text_param

LAB_ID = "api-soap-vh-rating-nfkc"
OPERATIONS = {"rating.quote_v2": ("vulnerable_quote", "secure_quote", 3)}

FORMULA_LIMIT = 400


def _inputs(params: dict):
    text_param(params, "formula", FORMULA_LIMIT, required=True, label="formula")
    return _quote_inputs(params)


# @region vulnerable
def vulnerable_quote(params: dict, ctx: dict) -> dict:
    formula, data = _inputs(params)
    names = {
        "subtotal": data["subtotal"],
        "quantity": data["quantity"],
        "customer": SimpleNamespace(segment=data["segment"], region=data["region"], years=data["years"]),
    }
    try:
        code = compile(formula, "<formula>", "eval")
        value = eval(code, dict(FORMULA_GLOBALS), names)  # noqa: S307 - SINK (no builtins is not a sandbox)
    except SyntaxError as exc:
        raise UserError(f"Formula error: {exc.msg} (line {exc.lineno})") from None
    except Exception as exc:  # noqa: BLE001 - shown to the integration
        raise UserError(f"Formula error: {exc.__class__.__name__}: {exc}") from None
    return _result(value)
# @endregion


# @region secure
def secure_quote(params: dict, ctx: dict) -> dict:
    formula, data = _inputs(params)
    try:
        value = DiscountFormula(formula).evaluate(data)
    except DiscountFormula.Invalid:
        raise UserError("The formula is not valid: unsupported expression.") from None
    except (ArithmeticError, TypeError, ValueError):
        raise UserError("The formula could not be evaluated for this quote.") from None
    return _result(value)
# @endregion
