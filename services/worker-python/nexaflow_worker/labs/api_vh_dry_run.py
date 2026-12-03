"""Notification dry runs for the v3 API (api-rest-vh-status-oracle).

Workflow tools patch a saved notification (subject and body) with a JSON merge patch and ask the notification
service whether the patched message would be delivered for a sample purchase request. The service renders
the message and answers with a status only: deliverable (the body renders to text) or not (an empty body, or
any rendering problem).
"""
from __future__ import annotations

import secrets
import string

from jinja2 import Environment
from jinja2.sandbox import ImmutableSandboxedEnvironment

from ..errors import UserError
from .common import GENERIC_TEMPLATE_ERROR, dict_param, text_param

LAB_ID = "api-rest-vh-status-oracle"
OPERATIONS = {"notification.dry_run": ("vulnerable_dry_run", "secure_dry_run", 5)}

SUBJECT_LIMIT = 2_000
BODY_LIMIT = 20_000
TENANT = {"name": "Kestrel Ridge Distribution Ltd", "support_email": "support@kestrelridge.example"}
REQUEST_FIELDS = ("number", "amount", "currency", "department", "cost_center", "vendor", "description", "requester")


def default_values() -> dict:
    alphabet = string.ascii_lowercase + string.digits
    return {"relay_password": "".join(secrets.choice(alphabet) for _ in range(8))}


def _inputs(params: dict):
    subject = text_param(params, "subject", SUBJECT_LIMIT, label="subject")
    body = text_param(params, "body", BODY_LIMIT, label="message body")
    sample = dict_param(params, "sample")
    raw = dict_param(sample, "request")
    request = {k: str(raw.get(k, "")) for k in REQUEST_FIELDS}
    request["amount"] = _amount(raw.get("amount"))         # saved notifications compare it with numbers
    approver = {k: str(dict_param(sample, "approver").get(k, "")) for k in ("full_name", "email")}
    workflow = {k: str(dict_param(sample, "workflow").get(k, "")) for k in ("name", "step")}
    return subject, body, {"request": request, "approver": approver, "workflow": workflow}


def _amount(value) -> float:
    """A purchase request amount as a number: 18400, 18400.0 or the display form "18,400.00"."""
    try:
        return float(str(value if value is not None else 0).replace(",", "").strip() or 0)
    except ValueError:
        return 0.0


def _verdict(rendered_body: str) -> dict:
    return {"deliverable": bool(rendered_body.strip())}


# @region vulnerable
class MailRelay:
    def __init__(self, host: str, port: int, username: str, password: str):
        self.host, self.port, self.username, self.password = host, port, username, password


class Tenant:
    """The tenant the notification is sent for: branding and its outbound mail relay."""

    def __init__(self, relay_password: str):
        self.name = TENANT["name"]
        self.support_email = TENANT["support_email"]
        self.mail_relay = MailRelay("relay.kestrelridge.example", 587, "nexaflow-notify", relay_password)


def vulnerable_dry_run(params: dict, ctx: dict) -> dict:
    subject, body, sample = _inputs(params)
    env = Environment()
    context = {**sample, "tenant": Tenant(ctx["values"]["relay_password"])}
    try:
        env.from_string(subject).render(context)                     # SINK
        rendered = env.from_string(body).render(context)             # SINK
    except Exception:  # noqa: BLE001 - a dry run only says whether the message would go out
        raise UserError(GENERIC_TEMPLATE_ERROR) from None
    return _verdict(rendered)
# @endregion


# @region secure
_SECURE_ENV = ImmutableSandboxedEnvironment()


def secure_dry_run(params: dict, ctx: dict) -> dict:
    subject, body, sample = _inputs(params)
    # Plain data only, rendered in the sandbox: the mailer owns the relay credentials, templates never see them.
    context = {**sample, "tenant": dict(TENANT)}
    try:
        _SECURE_ENV.from_string(subject).render(context)
        rendered = _SECURE_ENV.from_string(body).render(context)
    except Exception:  # noqa: BLE001
        raise UserError(GENERIC_TEMPLATE_ERROR) from None
    return _verdict(rendered)
# @endregion
