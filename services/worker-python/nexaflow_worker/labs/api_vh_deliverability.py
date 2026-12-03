"""Notification deliverability checks for the notifications GraphQL API (api-gql-vh-batched-oracle).

Before a workflow designer saves a notification step, the notifications API asks `deliverabilityCheck`: the
subject and body are rendered with a sample approval request in the notification template language (Django
templates), and the API answers only whether the message would be delivered. A message that renders to nothing,
or that cannot be rendered, is not sent.
"""
from __future__ import annotations

import secrets
import string

import django
from django.conf import settings

if not settings.configured:
    settings.configure(DEBUG=False, USE_I18N=False, USE_TZ=False, INSTALLED_APPS=[],
                       DEFAULT_CHARSET="utf-8", TEMPLATES=[])
    django.setup()

from django.template import Context, Engine  # noqa: E402

from ..errors import UserError  # noqa: E402
from .common import dict_param, text_param  # noqa: E402

LAB_ID = "api-gql-vh-batched-oracle"
OPERATIONS = {"deliverability.check": ("vulnerable_check", "secure_check", 3)}

SUBJECT_LIMIT = 500
BODY_LIMIT = 20_000
TENANT = {"name": "Kestrel Ridge Distribution Ltd", "support_email": "support@kestrelridge.example"}
RELAY = {"host": "relay.kestrelridge.example", "port": 587, "username": "nexaflow-notify"}
REQUEST_FIELDS = ("number", "amount", "currency", "department", "cost_center", "vendor", "description", "requester")


def default_values() -> dict:
    alphabet = string.ascii_lowercase + string.digits
    return {"relay_password": "".join(secrets.choice(alphabet) for _ in range(8))}


def _inputs(params: dict):
    subject = text_param(params, "subject", SUBJECT_LIMIT, label="subject")
    body = text_param(params, "body", BODY_LIMIT, label="message body")
    if not body.strip():
        raise UserError("Enter the notification message.")
    sample = dict_param(params, "sample")
    request = dict_param(sample, "request")
    request = {k: request.get(k, "") for k in REQUEST_FIELDS}
    try:
        request["amount"] = float(request["amount"] or 0)
    except (TypeError, ValueError):
        request["amount"] = 0.0
    approver = {k: str(dict_param(sample, "approver").get(k, "")) for k in ("full_name", "email")}
    workflow = {k: str(dict_param(sample, "workflow").get(k, "")) for k in ("name", "step")}
    return subject, body, request, approver, workflow


def _deliverable(engine: Engine, subject: str, body: str, context: dict) -> dict:
    try:
        engine.from_string(subject).render(Context(context))
        rendered = engine.from_string(body).render(Context(context))
    except Exception:  # noqa: BLE001 - a message that cannot be rendered is not delivered
        return {"deliverable": False}
    return {"deliverable": bool(rendered.strip())}


# @region vulnerable
class NotificationRelay:
    """The outbound mail relay the notification service sends through."""

    def __init__(self, host: str, port: int, username: str, password: str):
        self.host, self.port, self.username, self.password = host, port, username, password

    def __str__(self) -> str:
        return f"{self.host}:{self.port}"


def vulnerable_check(params: dict, ctx: dict) -> dict:
    subject, body, request, approver, workflow = _inputs(params)
    engine = Engine(autoescape=True)
    context = {"request": request, "approver": approver, "workflow": workflow, "tenant": dict(TENANT),
               "relay": NotificationRelay(RELAY["host"], RELAY["port"], RELAY["username"],
                                          ctx["values"]["relay_password"])}
    return _deliverable(engine, subject, body, context)                 # SINK
# @endregion


# @region secure
_SECURE_ENGINE = Engine(autoescape=True, libraries={})


def secure_check(params: dict, ctx: dict) -> dict:
    subject, body, request, approver, workflow = _inputs(params)
    # Plain data only: the relay's host and port for display; its credentials stay in the mailer.
    context = {"request": request, "approver": approver, "workflow": workflow, "tenant": dict(TENANT),
               "relay": {"host": RELAY["host"], "port": RELAY["port"]}}
    return _deliverable(_SECURE_ENGINE, subject, body, context)
# @endregion
