"""Partner pricing service (api-rest-ins-partner-pricing).

Serves the distributor partner portal and the partner API:

* the portal's welcome message, written by marketing in the reporting template language (Django templates)
  with the portal's details (``portal.name``, ``portal.support_email`` ...) and the partner's;
* the OAuth 2.0 client-credentials grant for the portal application (``kr-partner-portal``) and the
  introspection of the access tokens it issues;
* quote simulation for partners: a quote priced from the catalogue, with the partner's discount formula, for
  example ``subtotal * 0.06 if quantity >= 100 else subtotal * 0.04``.

The portal's client secret and the access tokens are issued by this service for the current reset.
"""
from __future__ import annotations

import math
from types import SimpleNamespace

import django
from django.conf import settings

if not settings.configured:
    settings.configure(DEBUG=False, USE_I18N=False, USE_TZ=False, INSTALLED_APPS=[],
                       DEFAULT_CHARSET="utf-8", TEMPLATES=[])
    django.setup()

from django.template import Context, Engine  # noqa: E402

from ..errors import UserError  # noqa: E402
from . import chain  # noqa: E402
from .api_soap_rating import DiscountFormula  # noqa: E402
from .common import EXPRESSION_LIMIT, dict_param, template_error, text_param  # noqa: E402

LAB_ID = "api-rest-ins-partner-pricing"
OPERATIONS = {
    "portal.welcome_preview": ("vulnerable_welcome", "secure_welcome", 5),
    "oauth.client_token": ("client_token", "client_token", 3),
    "oauth.token_check": ("token_check", "token_check", 3),
    "quote.simulate": ("vulnerable_simulate", "secure_simulate", 5),
}

TEMPLATE_LIMIT = 4_000
CLIENT_ID = "kr-partner-portal"
SCOPE = "partner.quotes"
TOKEN_TTL = 3600
PORTAL = {"name": "Kestrel Ridge Partner Portal", "url": "https://partners.kestrelridge.example",
          "support_email": "partners@kestrelridge.example", "client_id": CLIENT_ID}
PARTNER_FIELDS = ("company", "contact_name", "tier")


# ---------------------------------------------------------------- credentials issued by this service
def client_secret(state_dir: str) -> str:
    return chain.derive(state_dir, f"oauth-client-secret:{CLIENT_ID}", 24)


def access_token(state_dir: str) -> str:
    return "nfp_" + chain.derive(state_dir, f"oauth-access-token:{CLIENT_ID}", 32)


def client_token(params: dict, ctx: dict) -> dict:
    """POST /api/v2/oauth/token (client_credentials): the same in both builds."""
    client_id = text_param(params, "client_id", 80)
    secret = text_param(params, "client_secret", 200)
    scope = text_param(params, "scope", 100).strip()
    if client_id != CLIENT_ID or not chain.same(secret, client_secret(ctx["state_dir"])):
        raise UserError("Client authentication failed.")
    if scope and scope != SCOPE:
        raise UserError("The requested scope is not granted to this client.")
    return {"access_token": access_token(ctx["state_dir"]), "token_type": "Bearer", "expires_in": TOKEN_TTL,
            "scope": SCOPE}


def token_check(params: dict, ctx: dict) -> dict:
    token = text_param(params, "token", 200)
    if chain.same(token, access_token(ctx["state_dir"])):
        return {"active": True, "client_id": CLIENT_ID, "scope": SCOPE}
    return {"active": False}


def _require_token(params: dict, ctx: dict) -> None:
    if not token_check(params, ctx)["active"]:
        raise UserError("The access token is not valid or has expired.")


# ---------------------------------------------------------------- welcome message
_ENGINE = Engine(debug=False, autoescape=True)


def _partner(params: dict) -> dict:
    raw = dict_param(params, "partner")
    return {k: str(raw.get(k, "")) for k in PARTNER_FIELDS}


def _render_welcome(template: str, context: dict) -> dict:
    try:
        html = _ENGINE.from_string(template).render(Context(context))
    except Exception as exc:  # noqa: BLE001 - shown to the message's author
        raise UserError(template_error(exc)) from None
    return {"html": html}


# @region vulnerable
class OAuthClient:
    def __init__(self, client_id: str, client_secret: str, token_url: str, scope: str):
        self.client_id, self.client_secret, self.token_url, self.scope = client_id, client_secret, token_url, scope

    def __str__(self) -> str:
        return f"OAuth client {self.client_id}"


class PartnerPortal:
    """The partner portal as the portal service configures it, including the application it signs in with."""

    def __init__(self, state_dir: str):
        self.name = PORTAL["name"]
        self.url = PORTAL["url"]
        self.support_email = PORTAL["support_email"]
        self.client_id = CLIENT_ID
        self.oauth = OAuthClient(CLIENT_ID, client_secret(state_dir), "/api/v2/oauth/token", SCOPE)

    def __str__(self) -> str:
        return self.name


def vulnerable_welcome(params: dict, ctx: dict) -> dict:
    template = text_param(params, "template", TEMPLATE_LIMIT, required=True, label="message")
    context = {"portal": PartnerPortal(ctx["state_dir"]), "partner": _partner(params)}
    return _render_welcome(template, context)                         # SINK (step 1: the portal object)


FORMULA_GLOBALS = {"__builtins__": {}, "min": min, "max": max, "round": round, "abs": abs}


def vulnerable_simulate(params: dict, ctx: dict) -> dict:
    _require_token(params, ctx)
    formula, data = _formula_inputs(params)
    names = {"subtotal": data["subtotal"], "quantity": data["quantity"],
             "customer": SimpleNamespace(segment=data["segment"], region=data["region"], years=data["years"])}
    try:
        value = eval(formula, FORMULA_GLOBALS, names)  # noqa: S307 - SINK (no builtins is not a sandbox)
    except SyntaxError as exc:
        raise UserError(f"Formula error: {exc.msg} (line {exc.lineno})") from None
    except Exception as exc:  # noqa: BLE001 - shown to the partner
        raise UserError(f"Formula error: {exc.__class__.__name__}: {exc}") from None
    return _result(value)
# @endregion


# @region secure
def secure_welcome(params: dict, ctx: dict) -> dict:
    template = text_param(params, "template", TEMPLATE_LIMIT, required=True, label="message")
    # Plain values only: the portal's OAuth client and its secret never reach a message template.
    portal = {**PORTAL, "oauth": {"client_id": CLIENT_ID, "token_url": "/api/v2/oauth/token", "scope": SCOPE}}
    context = {"portal": portal, "partner": _partner(params)}
    return _render_welcome(template, context)


def secure_simulate(params: dict, ctx: dict) -> dict:
    _require_token(params, ctx)
    formula, data = _formula_inputs(params)
    try:
        value = DiscountFormula(formula).evaluate(data)              # parsed and interpreted, never executed
    except DiscountFormula.Invalid:
        raise UserError("The formula is not valid: unsupported expression.") from None
    except (ArithmeticError, TypeError, ValueError):
        raise UserError("The formula could not be evaluated for this quote.") from None
    return _result(value)
# @endregion


# ---------------------------------------------------------------- quote simulation helpers
def _number(value, default=0.0) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return default
    return result if math.isfinite(result) else default


def _formula_inputs(params: dict):
    formula = text_param(params, "formula", EXPRESSION_LIMIT, required=True, label="formula")
    quote = dict_param(params, "quote")
    customer = dict_param(quote, "customer")
    return formula, {"subtotal": _number(quote.get("subtotal")), "quantity": int(_number(quote.get("quantity"))),
                     "segment": str(customer.get("segment", "Standard")), "region": str(customer.get("region", "")),
                     "years": int(_number(customer.get("years")))}


def _result(value) -> dict:
    if isinstance(value, bool):
        return {"value": value, "numeric": False}
    if isinstance(value, (int, float)) and math.isfinite(value):
        return {"value": round(value, 2) if isinstance(value, float) else value, "numeric": True}
    return {"value": repr(value)[:4000], "numeric": False}
