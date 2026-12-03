"""Partner rate cards for the RatingService (api-soap-ins-rate-cards).

Distribution partners publish rate cards: tiers of discount formulas by order quantity. Finance imports a
partner's card as CSV (one row per tier); every row carries the partner's key, which proves the card comes
from that partner. Before a card is imported, integrations check its description (shown to the partner's
resellers and written in the price list template syntax, for example ``{{ partner.name }} {{ card.tier }}
prices``). Quotes then use the tier for the order quantity and evaluate its formula.

The partner keys are this service's own, issued for the current reset.
"""
from __future__ import annotations

import csv
import io
from datetime import datetime, timezone
from types import SimpleNamespace

from jinja2.sandbox import ImmutableSandboxedEnvironment, SandboxedEnvironment

from ..errors import UserError
from . import chain
from .api_soap_rating import FORMULA_GLOBALS, DiscountFormula, _inputs as _quote_inputs, _result
from .common import EXPRESSION_LIMIT, dict_param, text_param

LAB_ID = "api-soap-ins-rate-cards"
OPERATIONS = {
    "rate_card.validate": ("vulnerable_validate", "secure_validate", 3),
    "rate_card.import": ("import_card", "import_card", 3),
    "rate_card.list": ("list_cards", "list_cards", 3),
    "rate_card.quote": ("vulnerable_quote", "secure_quote", 3),
}

PARTNERS = [{"code": "KRP-NORD", "name": "Nordvik Distribution"},
            {"code": "KRP-ALBA", "name": "Alba Trade Supplies"},
            {"code": "KRP-HELIO", "name": "Helio Office Partners"}]
DESCRIPTION_LIMIT = 1_000
CSV_LIMIT = 20_000
MAX_ROWS = 20
HEADER = ("partner_code", "partner_key", "tier", "min_quantity", "discount_formula")


def partner_key(state_dir: str, code: str) -> str:
    return chain.derive(state_dir, f"partner-key:{code}", 16)


def _partner(code: str) -> dict | None:
    return next((p for p in PARTNERS if p["code"] == code), None)


def _store(ctx: dict) -> chain.RecordStore:
    return chain.RecordStore(ctx["state_dir"], "rate-cards", "rc_")


def _validate_inputs(params: dict) -> tuple[str, dict, dict]:
    description = text_param(params, "description", DESCRIPTION_LIMIT, required=True, label="description")
    partner = _partner(str(params.get("partner") or "").strip().upper())
    if partner is None:
        raise UserError("Unknown partner.")
    raw = dict_param(params, "card")
    card = {k: str(raw.get(k, "") or "") for k in ("name", "tier", "currency")}
    return description, partner, card


def _valid(env, description: str, context: dict) -> dict:
    try:
        env.from_string(description).render(context)
    except Exception as exc:  # noqa: BLE001 - the check only says whether the description renders
        raise UserError(f"The description is not valid: {type(exc).__name__}") from None
    return {"valid": True}


# ---------------------------------------------------------------- import and list (both builds)
def _rows(text: str) -> list[list[str]]:
    reader = csv.reader(io.StringIO(text.lstrip("﻿")))
    try:
        return [row for row in reader if any(cell.strip() for cell in row)]
    except csv.Error:
        raise UserError("The file is not valid CSV.") from None


def import_card(params: dict, ctx: dict) -> dict:
    """Store a partner's rate card. Every row's partner_key must be that partner's key."""
    name = text_param(params, "name", 120, required=True, label="name").strip()
    rows = _rows(text_param(params, "csv", CSV_LIMIT, required=True, label="CSV file"))
    if not rows or tuple(cell.strip().lower() for cell in rows[0]) != HEADER:
        raise UserError("The first line must be the header " + ",".join(HEADER) + ".")
    data = rows[1:]
    if not data:
        raise UserError("The rate card has no tiers.")
    if len(data) > MAX_ROWS:
        raise UserError(f"A rate card has at most {MAX_ROWS} tiers.")
    partner, tiers = None, []
    for n, row in enumerate(data, start=2):
        if len(row) != len(HEADER):
            raise UserError(f"Row {n}: expected {len(HEADER)} columns.")
        code, key, tier, minimum, formula = (cell.strip() for cell in row)
        found = _partner(code.upper())
        if found is None:
            raise UserError(f"Row {n}: unknown partner {code}.")
        if partner is not None and found is not partner:
            raise UserError(f"Row {n}: a rate card holds the tiers of one partner.")
        partner = found
        if not chain.same(key, partner_key(ctx["state_dir"], found["code"])):
            raise UserError(f"Row {n}: the partner key does not match {found['code']}.")
        if not tier or len(tier) > 40:
            raise UserError(f"Row {n}: the tier needs a name of at most 40 characters.")
        if not (minimum.isascii() and minimum.isdigit()) or len(minimum) > 9:
            raise UserError(f"Row {n}: min_quantity must be a whole number.")
        if not formula or len(formula) > EXPRESSION_LIMIT:
            raise UserError(f"Row {n}: the discount formula must have 1 to {EXPRESSION_LIMIT} characters.")
        tiers.append({"tier": tier, "min_quantity": int(minimum), "formula": formula})
    record = _store(ctx).add({"name": name, "partner_code": partner["code"], "partner_name": partner["name"],
                              "rows": tiers, "imported_by": str(params.get("imported_by") or "")[:120],
                              "imported_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")})
    return {"id": record["id"], "name": name, "partner_code": partner["code"], "tiers": len(tiers)}


def _summary(record: dict) -> dict:
    return {"id": record["id"], "name": record["name"], "partner_code": record["partner_code"],
            "partner_name": record.get("partner_name", ""), "tiers": len(record.get("rows") or []),
            "imported_by": record.get("imported_by", ""), "imported_at": record.get("imported_at", "")}


def list_cards(params: dict, ctx: dict) -> dict:
    return {"cards": [_summary(r) for r in _store(ctx).all()], "partners": [dict(p) for p in PARTNERS]}


def _tier(params: dict, ctx: dict) -> tuple[dict, dict, str, dict]:
    """The card, the tier for the quote's quantity, and the quote data the formula sees."""
    card_id = text_param(params, "id", 40, required=True, label="rate card id").strip()
    record = _store(ctx).get(card_id)
    if record is None or not record.get("rows"):
        raise UserError("Unknown rate card.")
    rows = sorted(record["rows"], key=lambda r: r["min_quantity"])
    formula, data = _quote_inputs({"formula": rows[0]["formula"], "quote": dict_param(params, "quote")})
    eligible = [r for r in rows if r["min_quantity"] <= data["quantity"]]
    tier = max(eligible, key=lambda r: r["min_quantity"]) if eligible else rows[0]
    return record, tier, tier["formula"], data


def _quoted(record: dict, tier: dict, value) -> dict:
    return {"card": record["id"], "tier": tier["tier"], **_result(value)}


# @region vulnerable
_DESCRIPTION_ENV = SandboxedEnvironment()


def vulnerable_validate(params: dict, ctx: dict) -> dict:
    description, partner, card = _validate_inputs(params)
    context = {"partner": {**partner, "key": partner_key(ctx["state_dir"], partner["code"])}, "card": card}
    return _valid(_DESCRIPTION_ENV, description, context)   # SINK (step 1: sandboxed, but the key is here)


def vulnerable_quote(params: dict, ctx: dict) -> dict:
    record, tier, formula, data = _tier(params, ctx)
    names = {
        "subtotal": data["subtotal"],
        "quantity": data["quantity"],
        "customer": SimpleNamespace(segment=data["segment"], region=data["region"], years=data["years"]),
    }
    try:
        value = eval(formula, dict(FORMULA_GLOBALS), names)  # noqa: S307 - SINK (step 3: stored formula)
    except SyntaxError as exc:
        raise UserError(f"Formula error: {exc.msg} (line {exc.lineno})") from None
    except Exception as exc:  # noqa: BLE001 - shown to the integration
        raise UserError(f"Formula error: {exc.__class__.__name__}: {exc}") from None
    return _quoted(record, tier, value)
# @endregion


# @region secure
_SECURE_ENV = ImmutableSandboxedEnvironment()


def secure_validate(params: dict, ctx: dict) -> dict:
    description, partner, card = _validate_inputs(params)
    # Descriptions show who the partner is; the partner's key stays in the rating service.
    context = {"partner": {"code": partner["code"], "name": partner["name"]}, "card": card}
    return _valid(_SECURE_ENV, description, context)


def secure_quote(params: dict, ctx: dict) -> dict:
    record, tier, formula, data = _tier(params, ctx)
    # A partner's key proves where a card comes from, not that its formulas are safe: they are interpreted.
    try:
        value = DiscountFormula(formula).evaluate(data)
    except DiscountFormula.Invalid:
        raise UserError("The formula is not valid: unsupported expression.") from None
    except (ArithmeticError, TypeError, ValueError):
        raise UserError("The formula could not be evaluated for this quote.") from None
    return _quoted(record, tier, value)
# @endregion
