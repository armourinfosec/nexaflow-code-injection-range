"""Template validation for the SOAP TemplateService (api-soap-validate).

Integrations that keep their own copies of NexaFlow's workflow notifications validate a subject and body
before they upload them: the service renders both with a sample approval request and answers only whether
the template is valid. A template that cannot be rendered is reported as a SOAP fault; the rendered text is
never returned.
"""
from __future__ import annotations

import secrets
import string

from jinja2 import Environment
from jinja2.sandbox import ImmutableSandboxedEnvironment

from ..errors import UserError
from .common import TEMPLATE_LIMIT, dict_param, text_param

LAB_ID = "api-soap-template-faults"
OPERATIONS = {"api.soap.validate": ("vulnerable_validate", "secure_validate", 5)}

INVALID = "The template is not valid."
TENANT = {"name": "Kestrel Ridge Distribution Ltd", "support_email": "support@kestrelridge.example"}
REQUEST_FIELDS = ("number", "amount", "currency", "department", "cost_center", "vendor", "description", "requester")


def default_values() -> dict:
    alphabet = string.ascii_lowercase + string.digits
    return {"relay_password": "".join(secrets.choice(alphabet) for _ in range(8))}


def _inputs(params: dict):
    subject = text_param(params, "subject", 500, label="subject")
    body = text_param(params, "body", TEMPLATE_LIMIT, required=True, label="template body")
    sample = dict_param(params, "sample")
    request = dict_param(sample, "request")
    request = {k: request.get(k, "") for k in REQUEST_FIELDS}
    try:
        request["amount"] = float(str(request["amount"] or 0).replace(",", ""))
    except (TypeError, ValueError):
        request["amount"] = 0.0
    approver = {k: str(dict_param(sample, "approver").get(k, "")) for k in ("full_name", "email")}
    workflow = {k: str(dict_param(sample, "workflow").get(k, "")) for k in ("name", "step")}
    return subject, body, request, approver, workflow


# @region vulnerable
class MailRelay:
    def __init__(self, host: str, port: int, username: str, password: str):
        self.host, self.port, self.username, self.password = host, port, username, password


class TenantSettings:
    """The tenant object the notification service renders with (branding and outbound mail)."""

    def __init__(self, relay_password: str):
        self.name = TENANT["name"]
        self.support_email = TENANT["support_email"]
        self.mail_relay = MailRelay("relay.kestrelridge.example", 587, "nexaflow-notify", relay_password)


def vulnerable_validate(params: dict, ctx: dict) -> dict:
    subject, body, request, approver, workflow = _inputs(params)
    env = Environment()
    context = {"request": request, "approver": approver, "workflow": workflow,
               "tenant": TenantSettings(ctx["values"]["relay_password"])}
    try:
        env.from_string(subject).render(context)                     # SINK
        env.from_string(body).render(context)                        # SINK
    except Exception:  # noqa: BLE001 - any rendering problem makes the template invalid
        raise UserError(INVALID) from None
    return {"valid": True}
# @endregion


# @region secure
_SECURE_ENV = ImmutableSandboxedEnvironment()


def secure_validate(params: dict, ctx: dict) -> dict:
    subject, body, request, approver, workflow = _inputs(params)
    # Plain data only: the mailer owns the relay credentials, and templates are rendered in the sandbox.
    context = {"request": request, "approver": approver, "workflow": workflow, "tenant": dict(TENANT)}
    try:
        _SECURE_ENV.from_string(subject).render(context)
        _SECURE_ENV.from_string(body).render(context)
    except Exception:  # noqa: BLE001
        raise UserError(INVALID) from None
    return {"valid": True}
# @endregion
