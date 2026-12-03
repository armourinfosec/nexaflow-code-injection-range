"""Partner API (/api/v2/partner) and its OAuth 2.0 token endpoint.

Partner applications (the distributor portal and resellers' quoting tools) do not use personal API keys: they
get an access token with the OAuth 2.0 client credentials grant (RFC 6749, section 4.4) at /api/v2/oauth/token.
The partner OAuth service issues and introspects the tokens and prices partner quote simulations; these
handlers only check the request, load catalogue and customer records and call it.
"""
from __future__ import annotations

import base64
import binascii
from datetime import date
from decimal import Decimal
from urllib.parse import unquote

from flask import request

from .. import db, workers
from .core import ApiError, ApiRequest, not_found, router, service_failure, text_field
from .openapi import ERROR_SCHEMA, _errors, _json_body, _ok
from .v2 import _quote_lines

PARTNER_REALM = 'Bearer realm="NexaFlow partners"'


# ---------------------------------------------------------------------------- token endpoint
def _oauth_error(status: int, code: str, description: str, req: ApiRequest):
    if status == 401:
        req.response_headers["WWW-Authenticate"] = 'Basic realm="NexaFlow partners"'
    req.response_headers["Cache-Control"] = "no-store"
    return status, {"error": code, "error_description": description}


def _client_credentials(req: ApiRequest) -> tuple[str, str]:
    auth = request.headers.get("Authorization") or ""
    if auth[:6].lower() == "basic ":
        try:
            raw = base64.b64decode(auth[6:].strip(), validate=True).decode("utf-8")
        except (binascii.Error, UnicodeDecodeError):
            return "", ""
        client_id, _, secret = raw.partition(":")
        return unquote(client_id), unquote(secret)
    body = req.body if isinstance(req.body, dict) else {}
    return str(body.get("client_id") or ""), str(body.get("client_secret") or "")


@router.route("POST", "/v2/oauth/token", public=True, batch=False, formats=("form", "json"))
def oauth_token(req: ApiRequest):
    body = req.body if isinstance(req.body, dict) else {}
    if body.get("grant_type") != "client_credentials":
        return _oauth_error(400, "unsupported_grant_type", "Partner applications use the client_credentials grant.",
                            req)
    client_id, secret = _client_credentials(req)
    if not client_id or not secret or len(client_id) > 80 or len(secret) > 200:
        return _oauth_error(401, "invalid_client", "Client authentication failed.", req)
    res = workers.call("oauth.client_token", {"client_id": client_id, "client_secret": secret,
                                              "scope": str(body.get("scope") or "")[:100]},
                       inputs={"client_id": client_id}, actor=client_id, request_ref="oauth-token")
    if res.status == "error":
        return _oauth_error(401, "invalid_client", "Client authentication failed.", req)
    if not res.ok:
        raise service_failure(res)
    req.response_headers["Cache-Control"] = "no-store"
    return res.result


# ---------------------------------------------------------------------------- partner authentication
def partner_client(req: ApiRequest) -> dict:
    """The partner application behind the request's access token (introspected by the OAuth service)."""
    auth = request.headers.get("Authorization") or ""
    token = auth[7:].strip() if auth[:7].lower() == "bearer " else ""
    if not token:
        if request.headers.get("X-API-Key"):
            raise ApiError(403, "partner_token_required", "Partner endpoints accept a partner access token "
                           "(OAuth 2.0 client credentials, POST /api/v2/oauth/token), not an API key.")
        raise ApiError(401, "unauthorized", "Send a partner access token as Authorization: Bearer <token>.",
                       headers={"WWW-Authenticate": PARTNER_REALM})
    if token.startswith("nfk_"):
        raise ApiError(403, "partner_token_required", "Partner endpoints accept a partner access token "
                       "(OAuth 2.0 client credentials, POST /api/v2/oauth/token), not an API key.")
    if len(token) > 200:
        raise ApiError(401, "invalid_token", "The access token is not valid.",
                       headers={"WWW-Authenticate": PARTNER_REALM + ', error="invalid_token"'})
    res = workers.call("oauth.token_check", {"token": token}, inputs={}, actor="partner", request_ref="introspect")
    if res.ok and res.result.get("active"):
        return {"client_id": res.result.get("client_id", ""), "scope": res.result.get("scope", ""), "token": token}
    if res.ok or res.status == "error":
        raise ApiError(401, "invalid_token", "The access token is not valid or has expired.",
                       headers={"WWW-Authenticate": PARTNER_REALM + ', error="invalid_token"'})
    raise service_failure(res)


@router.route("GET", "/v2/partner", public=True, batch=False)
def partner_index(req: ApiRequest):
    return {"name": "NexaFlow partner API", "version": "2.6",
            "authentication": "OAuth 2.0 client credentials: POST /api/v2/oauth/token, then "
                              "Authorization: Bearer <access_token>",
            "documentation": "/api/v2/partner/openapi.json (partner access token required)"}


def partner_document() -> dict:
    simulate = {"type": "object", "required": ["customer", "lines"], "properties": {
        "customer": {"type": "string", "description": "Account number of the end customer.", "example": "KRD-10053"},
        "lines": {"type": "array", "minItems": 1, "maxItems": 50, "items": {
            "type": "object", "required": ["sku", "quantity"], "properties": {
                "sku": {"type": "string", "example": "KR-1001"}, "quantity": {"type": "number", "example": 120}}}},
        "discount_formula": {"type": "string", "maxLength": 500, "description": (
            "The partner's discount agreement as a pricing formula. Names: subtotal, quantity, customer.segment, "
            "customer.region, customer.years; functions min, max, round, abs; x if condition else y. Without a "
            "formula the partner's standard 4 % applies."),
            "example": "subtotal * 0.06 if quantity >= 100 else subtotal * 0.04"}}}
    return {
        "openapi": "3.0.3",
        "info": {"title": "NexaFlow partner API", "version": "2.6.0",
                 "description": "For partner applications registered on the Kestrel Ridge partner portal. "
                                "Authenticate with an access token from the OAuth 2.0 client credentials grant "
                                "(POST /api/v2/oauth/token)."},
        "servers": [{"url": "/api/v2/partner"}],
        "security": [{"PartnerToken": []}],
        "paths": {
            "/products": {"get": {"summary": "Partner price list", "operationId": "partnerProducts",
                                  "responses": {"200": _ok("Products and list prices."), **_errors(401, 403)}}},
            "/quotes:simulate": {"post": {
                "summary": "Simulate a partner quote", "operationId": "simulatePartnerQuote",
                "description": "Prices the lines from the catalogue and applies the partner's discount formula, "
                               "exactly as the quote would be priced. Nothing is saved.",
                "requestBody": _json_body(simulate, {"customer": "KRD-10053",
                                                     "lines": [{"sku": "KR-1001", "quantity": 120}],
                                                     "discount_formula": "subtotal * 0.06 if quantity >= 100 "
                                                                         "else subtotal * 0.04"}),
                "responses": {"200": _ok("Subtotal, discount and total."), **_errors(400, 401, 403, 404, 422)}}},
        },
        "components": {"securitySchemes": {"PartnerToken": {
            "type": "oauth2", "flows": {"clientCredentials": {"tokenUrl": "/api/v2/oauth/token", "scopes": {
                "partner.quotes": "Simulate quotes and read the partner price list"}}}}},
            "schemas": {"Error": ERROR_SCHEMA}},
    }


@router.route("GET", "/v2/partner/openapi.json", public=True, batch=False)
def partner_openapi(req: ApiRequest):
    partner_client(req)
    return partner_document()


@router.route("GET", "/v2/partner/products", public=True, batch=False)
def partner_products(req: ApiRequest):
    partner_client(req)
    rows = db.query("SELECT sku, name, unit, unit_price FROM products WHERE active ORDER BY sku")
    return {"products": [{**r, "unit_price": float(r["unit_price"])} for r in rows]}


@router.route("POST", "/v2/partner/quotes:simulate", public=True, batch=False)
def partner_quote_simulate(req: ApiRequest):
    client = partner_client(req)
    body = req.json_object()
    account = text_field(body, "customer", 40, required=True)
    customer = db.query("SELECT * FROM customers WHERE account_number = %s", (account,), one=True)
    if customer is None:
        raise not_found("Unknown customer account.")
    lines = _quote_lines(body.get("lines"))
    formula = text_field(body, "discount_formula", 500) or "subtotal * 0.04"
    subtotal = sum(((p["unit_price"] * q).quantize(Decimal("0.01")) for p, q in lines), Decimal(0))
    quantity = int(sum(q for _, q in lines))
    since = customer.get("customer_since")
    years = max(0, date.today().year - since.year) if isinstance(since, date) else 0
    quote = {"subtotal": float(subtotal), "quantity": quantity,
             "customer": {"segment": customer.get("segment") or "Standard", "region": customer.get("region") or "",
                          "years": years}}
    res = workers.call("quote.simulate", {"token": client["token"], "formula": formula, "quote": quote},
                       inputs={"discount_formula": formula, "customer": account}, actor=client["client_id"],
                       request_ref=account)
    if not res.ok:
        if res.status == "error" and "access token" in res.message:
            raise ApiError(401, "invalid_token", res.message,
                           headers={"WWW-Authenticate": PARTNER_REALM + ', error="invalid_token"'})
        raise service_failure(res, "invalid_formula")
    discount = res.result.get("value")
    out = {"customer": account, "currency": "GBP", "subtotal": float(subtotal), "quantity": quantity,
           "discount": discount}
    if res.result.get("numeric"):
        out["total"] = round(float(subtotal) - float(discount), 2)
    else:
        out["warnings"] = ["The discount formula did not return an amount."]
    return out
