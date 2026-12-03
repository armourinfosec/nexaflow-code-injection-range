"""Discount quotes for the SOAP RatingService (api-soap-rating).

The sales desk's quoting tool and two distributor portals send a quote (customer account, subtotal and
quantity) with the discount formula the deal desk agreed, for example
``subtotal * 0.05 if customer.segment == 'Gold' else 0``, and get the discount back.
"""
from __future__ import annotations

import ast
import math
from types import SimpleNamespace

from ..errors import UserError
from .common import EXPRESSION_LIMIT, dict_param, text_param

LAB_ID = "api-soap-rating-charrefs"
OPERATIONS = {"api.soap.rating": ("vulnerable_quote", "secure_quote", 3)}


def _number(value, default=0.0) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return default
    return result if math.isfinite(result) else default


def _inputs(params: dict):
    formula = text_param(params, "formula", EXPRESSION_LIMIT, required=True, label="formula")
    quote = dict_param(params, "quote")
    customer = dict_param(quote, "customer")
    data = {
        "subtotal": _number(quote.get("subtotal")),
        "quantity": int(_number(quote.get("quantity"))),
        "segment": str(customer.get("segment", "Standard")),
        "region": str(customer.get("region", "")),
        "years": int(_number(customer.get("years"))),
    }
    return formula, data


def _result(value) -> dict:
    if isinstance(value, bool):
        return {"value": value, "numeric": False}
    if isinstance(value, (int, float)) and math.isfinite(value):
        return {"value": round(value, 2) if isinstance(value, float) else value, "numeric": True}
    return {"value": repr(value), "numeric": False}


# @region vulnerable
FORMULA_GLOBALS = {"__builtins__": {}, "min": min, "max": max, "round": round, "abs": abs}


def vulnerable_quote(params: dict, ctx: dict) -> dict:
    formula, data = _inputs(params)
    names = {
        "subtotal": data["subtotal"],
        "quantity": data["quantity"],
        "customer": SimpleNamespace(segment=data["segment"], region=data["region"], years=data["years"]),
    }
    try:
        value = eval(formula, FORMULA_GLOBALS, names)  # noqa: S307 - SINK (no builtins is not a sandbox)
    except SyntaxError as exc:
        raise UserError(f"Formula error: {exc.msg} (line {exc.lineno})") from None
    except Exception as exc:  # noqa: BLE001 - shown to the integration
        raise UserError(f"Formula error: {exc.__class__.__name__}: {exc}") from None
    return _result(value)
# @endregion


# @region secure
class DiscountFormula:
    """Parse a formula with ``ast`` and interpret it. Nothing is ever compiled or executed.

    Allowed: numbers, strings, subtotal, quantity, customer.segment / customer.region / customer.years,
    + - * / %, comparisons (``in`` only with a literal list), and / or / not, ``x if c else y`` and
    min / max / round / abs. Every other node, name or attribute is refused.
    """

    MAX_NODES = 100
    NAMES = ("subtotal", "quantity")
    CUSTOMER_FIELDS = ("segment", "region", "years")
    FUNCTIONS = {"min": min, "max": max, "round": round, "abs": abs}
    BINOPS = {ast.Add: lambda a, b: a + b, ast.Sub: lambda a, b: a - b, ast.Mult: lambda a, b: a * b,
              ast.Div: lambda a, b: a / b, ast.Mod: lambda a, b: a % b}
    COMPARE = {ast.Eq: lambda a, b: a == b, ast.NotEq: lambda a, b: a != b, ast.Lt: lambda a, b: a < b,
               ast.LtE: lambda a, b: a <= b, ast.Gt: lambda a, b: a > b, ast.GtE: lambda a, b: a >= b,
               ast.In: lambda a, b: a in b, ast.NotIn: lambda a, b: a not in b}

    class Invalid(Exception):
        pass

    def __init__(self, source: str):
        try:
            self.tree = ast.parse(source, mode="eval")
        except SyntaxError:
            raise self.Invalid("syntax") from None
        if sum(1 for _ in ast.walk(self.tree)) > self.MAX_NODES:
            raise self.Invalid("too long")

    def evaluate(self, data: dict):
        return self._eval(self.tree.body, data)

    @staticmethod
    def _is_number(value) -> bool:
        return isinstance(value, (int, float)) and not isinstance(value, bool)

    def _eval(self, node, data):
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float, str, bool)):
            return node.value
        if isinstance(node, ast.Name) and node.id in self.NAMES:
            return data[node.id]
        if (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
                and node.value.id == "customer" and node.attr in self.CUSTOMER_FIELDS):
            return data[node.attr]
        if isinstance(node, ast.BinOp) and type(node.op) in self.BINOPS:
            left, right = self._eval(node.left, data), self._eval(node.right, data)
            if not (self._is_number(left) and self._is_number(right)):
                raise self.Invalid("operands")
            return self.BINOPS[type(node.op)](left, right)
        if isinstance(node, ast.UnaryOp):
            operand = self._eval(node.operand, data)
            if isinstance(node.op, ast.Not):
                return not operand
            if isinstance(node.op, (ast.USub, ast.UAdd)) and self._is_number(operand):
                return -operand if isinstance(node.op, ast.USub) else +operand
            raise self.Invalid("unary")
        if isinstance(node, ast.BoolOp):
            values = node.values
            value = self._eval(values[0], data)
            for item in values[1:]:
                if isinstance(node.op, ast.And) and not value:
                    return value
                if isinstance(node.op, ast.Or) and value:
                    return value
                value = self._eval(item, data)
            return value
        if isinstance(node, ast.Compare):
            left = self._eval(node.left, data)
            for op, comparator in zip(node.ops, node.comparators):
                if type(op) not in self.COMPARE:
                    raise self.Invalid("compare")
                if isinstance(op, (ast.In, ast.NotIn)):
                    if not isinstance(comparator, (ast.Tuple, ast.List)):
                        raise self.Invalid("membership")
                    right = tuple(self._eval(item, data) for item in comparator.elts)
                else:
                    right = self._eval(comparator, data)
                if not self.COMPARE[type(op)](left, right):
                    return False
                left = right
            return True
        if isinstance(node, ast.IfExp):
            return self._eval(node.body if self._eval(node.test, data) else node.orelse, data)
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in self.FUNCTIONS
                and not node.keywords and not any(isinstance(a, ast.Starred) for a in node.args)):
            args = [self._eval(arg, data) for arg in node.args]
            if not args or not all(self._is_number(a) for a in args):
                raise self.Invalid("call")
            return self.FUNCTIONS[node.func.id](*args)
        raise self.Invalid(type(node).__name__)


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
