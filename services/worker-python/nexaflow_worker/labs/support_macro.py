"""Support macros (render-support): canned replies with merge fields, previewed before use.

Support agents write macros with fields such as {{ ticket.customer_name }} and simple conditions.
"""
from __future__ import annotations

import re

from jinja2 import Environment
from jinja2.sandbox import ImmutableSandboxedEnvironment

from ..errors import UserError
from .common import GENERIC_TEMPLATE_ERROR, TEMPLATE_LIMIT, dict_param, template_error, text_param

LAB_ID = "ssti-adv-support-macros"
OPERATIONS = {"macro.preview": ("vulnerable_preview", "secure_preview", 5)}

TICKET_FIELDS = ("number", "subject", "status", "priority", "customer_name", "contact_first_name")
AGENT_FIELDS = ("full_name", "first_name", "signature")


def _inputs(params: dict):
    body = text_param(params, "body", TEMPLATE_LIMIT, required=True, label="macro")
    sample = dict_param(params, "sample")
    ticket = {k: str(dict_param(sample, "ticket").get(k, "")) for k in TICKET_FIELDS}
    agent = {k: str(dict_param(sample, "agent").get(k, "")) for k in AGENT_FIELDS}
    return body, ticket, agent


# @region vulnerable
BLOCKED = re.compile(r"__|import|\bos\b|popen|subprocess|eval|exec|config|self|request", re.IGNORECASE)


def vulnerable_preview(params: dict, ctx: dict) -> dict:
    body, ticket, agent = _inputs(params)
    if BLOCKED.search(body):
        raise UserError("This macro contains content that is not allowed.")
    env = Environment(autoescape=False)
    env.globals.clear()          # no range, lipsum, cycler, joiner, namespace or dict
    try:
        text = env.from_string(body).render(ticket=ticket, agent=agent)   # SINK
    except Exception as exc:  # noqa: BLE001 - shown to the macro author
        raise UserError(template_error(exc)) from None
    return {"text": text}
# @endregion


# @region secure
_SECURE_ENV = ImmutableSandboxedEnvironment(autoescape=False)


def secure_preview(params: dict, ctx: dict) -> dict:
    body, ticket, agent = _inputs(params)
    try:
        # The sandbox refuses private attributes and unsafe callables; the data is plain strings.
        text = _SECURE_ENV.from_string(body).render(ticket=ticket, agent=agent)
    except Exception:  # noqa: BLE001
        raise UserError(GENERIC_TEMPLATE_ERROR) from None
    return {"text": text}
# @endregion
