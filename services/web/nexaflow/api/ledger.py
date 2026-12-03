"""Ledger service account sessions and shared ledger columns.

The finance ledger service keeps the computed columns the finance team shares: a column saved once shows in
every user's custom ledger view. Columns are managed through the v1 API by the ledger service account
(svc-ledger), which opens a short session with its password first. The custom view itself is part of v2 and
uses each user's API key. The ledger service checks the account and sessions and computes the columns; these
handlers only read the invoices and call it.
"""
from __future__ import annotations

import re

from flask import request

from .. import db, workers
from .core import ApiError, ApiRequest, bad_request, int_arg, router, service_failure, text_field
from .v2 import _jsonable

V1_SUNSET = "Wed, 31 Mar 2027 00:00:00 GMT"
COLUMN_NAME = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
SESSION_REALM = 'Session realm="NexaFlow ledger service"'


def _v1_headers(req: ApiRequest) -> None:
    req.response_headers.update({"Deprecation": "true", "Sunset": V1_SUNSET})


@router.route("POST", "/v1/service-sessions", public=True, batch=False)
def service_session(req: ApiRequest):
    _v1_headers(req)
    body = req.json_object()
    account = text_field(body, "account", 64, required=True)
    password = text_field(body, "password", 200, required=True)
    res = workers.call("ledger.session_open", {"account": account, "password": password},
                       inputs={"account": account}, actor=account, request_ref="service-session")
    if res.status == "error":
        raise ApiError(401, "invalid_credentials", "The service account name or password is not correct.")
    if not res.ok:
        raise service_failure(res)
    return 201, res.result


def _session() -> str:
    token = (request.headers.get("X-Service-Session") or "").strip()
    if not token:
        raise ApiError(401, "unauthorized", "Ledger columns are managed by the ledger service account: open a "
                       "session with POST /api/v1/service-sessions and send it in X-Service-Session.",
                       headers={"WWW-Authenticate": SESSION_REALM})
    if len(token) > 100:
        raise ApiError(401, "invalid_session", "The service session is not valid.",
                       headers={"WWW-Authenticate": SESSION_REALM})
    return token


@router.route("PUT", "/v1/ledger/columns", public=True, batch=False)
def ledger_column_put(req: ApiRequest):
    _v1_headers(req)
    session = _session()
    body = req.json_object()
    name = text_field(body, "name", 32, required=True)
    if not COLUMN_NAME.match(name):
        raise bad_request("name must start with a letter and use a-z, 0-9 and _ (up to 32 characters).", "name")
    formula = text_field(body, "formula", 500, required=True)
    label = text_field(body, "label", 80) or name.replace("_", " ").capitalize()
    res = workers.call("ledger.column_put", {"session": session, "name": name, "label": label, "formula": formula},
                       inputs={"name": name, "formula": formula}, actor="svc-ledger", request_ref=f"column-{name}")
    if res.status == "error" and "session" in res.message.lower():
        raise ApiError(401, "invalid_session", res.message, headers={"WWW-Authenticate": SESSION_REALM})
    if not res.ok:
        raise service_failure(res, "invalid_column")
    return res.result


@router.route("GET", "/v2/ledger/views/custom", batch=False)
def ledger_custom_view(req: ApiRequest):
    req.require("invoices.view")
    limit = int_arg(req.args, "limit", 20, 1, 50)
    rows = db.query("SELECT b.invoice_number, c.name AS customer, b.issue_date, b.due_date, b.status, b.currency, "
                    "b.total AS amount, b.paid, b.balance, b.days_overdue FROM v_invoice_balances b JOIN customers c "
                    "ON c.id = b.customer_id WHERE b.status <> 'draft' ORDER BY b.issue_date, b.invoice_number "
                    "LIMIT %s", (limit,))
    rows = [_jsonable(r) for r in rows]
    res = workers.call("ledger.custom_view", {"rows": rows}, inputs={"limit": str(limit)}, actor=req.actor,
                       request_ref="ledger-custom")
    if not res.ok:
        raise service_failure(res, "invalid_column")
    columns = res.result.get("columns") or []
    for row, values in zip(rows, res.result.get("values") or []):
        if isinstance(values, dict):
            row.update({k: v for k, v in values.items() if k not in row})
    return {"view": "custom", "columns": columns, "rows": rows, "limit": limit}
