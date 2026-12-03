"""Inbound events from connected systems (REST API v2).

A connected system (the ERP sync) posts its events to /api/v2/webhooks/inbound/{source}. The request carries no
API key: it is signed instead, with an HMAC-SHA256 of the raw body under the source's signing secret, sent as
X-NexaFlow-Signature: sha256=<hex>. The inbound event service checks the signature and keeps the event; a
verified event's transform shapes it before NexaFlow's automations see it, and an event can be replayed from the
GraphQL API (replayInboundEvent).
"""
from __future__ import annotations

from flask import request

from .. import workers
from .core import ApiError, ApiRequest, not_found, router, service_failure

SOURCES = ("erp-sync",)
SIGNATURE_HEADER = "X-NexaFlow-Signature"
MAX_BODY = 16_384


@router.route("POST", "/v2/webhooks/inbound/{source}", public=True, batch=False)
def inbound_event(req: ApiRequest, source: str):
    if source not in SOURCES:
        raise not_found("Unknown inbound source.")
    signature = (request.headers.get(SIGNATURE_HEADER) or "").strip()
    if not signature:
        raise ApiError(401, "signature_required", f"Sign the request body with the source's signing secret and send "
                                                  f"it in the {SIGNATURE_HEADER} header: sha256=<hex>.")
    raw = request.get_data(cache=True)
    if len(raw) > MAX_BODY:
        raise ApiError(413, "body_too_large", f"An inbound event is at most {MAX_BODY:,} bytes.")
    try:
        body = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise ApiError(400, "invalid_body", "Send the event as UTF-8 JSON.") from None
    res = workers.call("inbound_event.receive", {"source": source, "body": body, "signature": signature[:200]},
                       inputs={"source": source, "body": body}, actor=f"inbound:{source}", request_ref=source)
    if not res.ok:
        if res.status == "error" and "signature" in res.message:
            raise ApiError(401, "invalid_signature", res.message)
        raise service_failure(res, "invalid_event")
    return 202, {"id": res.result.get("id"), "event": res.result.get("event"), "status": "accepted"}
