"""Workflow notifications (render-notify): e-mails sent to approvers when a request reaches their step.

Workflow designers write the subject and body with Jinja2 merge fields and conditions. "Send test"
renders the message and hands it to the mail relay; the rendered text is never shown in NexaFlow.
"""
from __future__ import annotations

import secrets
import string

from jinja2 import Environment
from jinja2.sandbox import ImmutableSandboxedEnvironment

from ..errors import UserError
from .common import GENERIC_TEMPLATE_ERROR, dict_param, text_param

LAB_ID = "ssti-blind-workflow-notification"
OPERATIONS = {"notification.test": ("vulnerable_test", "secure_test", 5)}

TEMPLATE_LIMIT = 20_000
TENANT = {"name": "Kestrel Ridge Distribution Ltd", "support_email": "support@kestrelridge.example"}
REQUEST_FIELDS = ("number", "amount", "currency", "department", "cost_center", "vendor", "description", "requester")


def default_values() -> dict:
    alphabet = string.ascii_lowercase + string.digits
    return {"relay_password": "".join(secrets.choice(alphabet) for _ in range(8))}


def _inputs(params: dict):
    subject = text_param(params, "subject", 500, label="subject")
    body = text_param(params, "body", TEMPLATE_LIMIT, required=True, label="message body")
    recipients = params.get("recipients") if isinstance(params.get("recipients"), list) else []
    recipients = [str(r) for r in recipients[:50]] or ["approvals@kestrelridge.example"]
    sample = dict_param(params, "sample")
    request = dict_param(sample, "request")
    request = {k: request.get(k, "") for k in REQUEST_FIELDS}
    try:
        request["amount"] = float(request["amount"] or 0)
    except (TypeError, ValueError):
        request["amount"] = 0.0
    approver = {k: str(dict_param(sample, "approver").get(k, "")) for k in ("full_name", "email")}
    workflow = {k: str(dict_param(sample, "workflow").get(k, "")) for k in ("name", "step")}
    return subject, body, recipients, request, approver, workflow


def _deliver(rendered_body: str, recipients: list[str]) -> dict:
    # Empty messages are not sent (a designer can switch a notification off with a condition).
    if not rendered_body.strip():
        return {"status": "skipped", "recipient_count": 0}
    return {"status": "sent", "recipient_count": len(recipients)}


# @region vulnerable
class MailRelay:
    def __init__(self, host: str, port: int, username: str, password: str):
        self.host, self.port, self.username, self.password = host, port, username, password


class TenantSettings:
    """Tenant settings object shared by the notification service (branding and outbound mail)."""

    def __init__(self, relay_password: str):
        self.name = TENANT["name"]
        self.support_email = TENANT["support_email"]
        self.mail_relay = MailRelay("relay.kestrelridge.example", 587, "nexaflow-notify", relay_password)


def vulnerable_test(params: dict, ctx: dict) -> dict:
    subject, body, recipients, request, approver, workflow = _inputs(params)
    env = Environment()
    context = {"request": request, "approver": approver, "workflow": workflow,
               "tenant": TenantSettings(ctx["values"]["relay_password"])}
    try:
        env.from_string(subject).render(context)                     # SINK
        rendered = env.from_string(body).render(context)             # SINK
    except Exception:  # noqa: BLE001
        raise UserError(GENERIC_TEMPLATE_ERROR) from None
    return _deliver(rendered, recipients)
# @endregion


# @region secure
_SECURE_ENV = ImmutableSandboxedEnvironment()


def secure_test(params: dict, ctx: dict) -> dict:
    subject, body, recipients, request, approver, workflow = _inputs(params)
    # Plain data only: the mailer owns the relay credentials, templates never see them.
    context = {"request": request, "approver": approver, "workflow": workflow, "tenant": dict(TENANT)}
    try:
        _SECURE_ENV.from_string(subject).render(context)
        rendered = _SECURE_ENV.from_string(body).render(context)
    except Exception:  # noqa: BLE001
        raise UserError(GENERIC_TEMPLATE_ERROR) from None
    return _deliver(rendered, recipients)
# @endregion
