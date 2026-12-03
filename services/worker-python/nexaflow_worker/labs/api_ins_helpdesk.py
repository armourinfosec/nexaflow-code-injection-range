"""Helpdesk integration for the report builder GraphQL API (api-gql-ins-helpdesk-integration).

* Agent signatures: support agents write their email signature in the signature template language (Django
  templates), for example ``{{ agent.full_name }} · {{ agent.title }} · {{ helpdesk.name }}``; the Agent
  signature page previews a signature before it is saved.
* The Brightdesk helpdesk is connected to NexaFlow with an integration token (scope ``reply_templates``). With
  it, Brightdesk keeps the workspace's reply templates in sync: it checks the token, creates or replaces reply
  templates by key, lists them and previews one for a ticket. Reply templates use the reply template language
  (Jinja2), for example ``Hi {{ ticket.contact_first_name }}, thanks for contacting us about
  {{ ticket.subject }}.``

The integration token is this service's own, issued for the current reset.
"""
from __future__ import annotations

import json
import os
import re
import secrets
from datetime import datetime, timezone

import django
from django.conf import settings

if not settings.configured:
    settings.configure(DEBUG=False, USE_I18N=False, USE_TZ=False, INSTALLED_APPS=[],
                       DEFAULT_CHARSET="utf-8", TEMPLATES=[])
    django.setup()

from django.template import Context, Engine  # noqa: E402
from jinja2 import Environment  # noqa: E402
from jinja2.sandbox import ImmutableSandboxedEnvironment  # noqa: E402

from ..errors import UserError  # noqa: E402
from . import chain  # noqa: E402
from .common import GENERIC_TEMPLATE_ERROR, dict_param, template_error, text_param  # noqa: E402

LAB_ID = "api-gql-ins-helpdesk-integration"
OPERATIONS = {
    "helpdesk.signature_preview": ("vulnerable_signature_preview", "secure_signature_preview", 5),
    "helpdesk.token_check": ("token_check", "token_check", 3),
    "reply_template.upsert": ("upsert_template", "upsert_template", 3),
    "reply_template.list": ("list_templates", "list_templates", 3),
    "reply_template.preview": ("vulnerable_template_preview", "secure_template_preview", 5),
}

SIGNATURE_LIMIT = 4_000
BODY_LIMIT = 20_000
TEMPLATE_KEY = re.compile(r"^[a-z0-9-]{1,60}$")
ORG = {"name": "Kestrel Ridge Distribution", "website": "www.kestrelridge.example"}
HELPDESK = {"name": "Brightdesk", "portal": "https://help.kestrelridge.example", "status": "connected"}
CLIENT_ID = "nexaflow-helpdesk"
SCOPES = ["reply_templates"]
AGENT_FIELDS = ("full_name", "first_name", "title", "email", "team")
TICKET_FIELDS = ("number", "subject", "status", "priority", "customer_name", "contact_first_name")


def integration_token(state_dir: str) -> str:
    return "hdi_" + chain.derive(state_dir, "helpdesk-integration-token", 24)


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class _ReplyTemplates(chain.RecordStore):
    """Reply templates written by the integration, one per key (writing a key again replaces it)."""

    def upsert(self, record: dict) -> dict:
        with self._locked():
            records = self._read()
            existing = next((r for r in records if r.get("key") == record["key"]), None)
            if existing is not None:
                record = {"id": existing["id"], **record}
                records = [record if r.get("key") == record["key"] else r for r in records]
            else:
                record = {"id": f"{self.prefix}{secrets.token_hex(4)}", **record}
                records = (records + [record])[-self.limit:]
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(records), "utf-8")
            os.replace(tmp, self.path)
        return record


def _store(ctx: dict) -> _ReplyTemplates:
    return _ReplyTemplates(ctx["state_dir"], "reply-templates", "rt_")


def _authorised(params: dict, ctx: dict) -> None:
    if not chain.same(params.get("token"), integration_token(ctx["state_dir"])):
        raise UserError("The integration token is not valid.")


# ---------------------------------------------------------------- integration API (both builds)
def token_check(params: dict, ctx: dict) -> dict:
    if not chain.same(params.get("token"), integration_token(ctx["state_dir"])):
        return {"active": False}
    return {"active": True, "client_id": CLIENT_ID, "scopes": list(SCOPES)}


def upsert_template(params: dict, ctx: dict) -> dict:
    _authorised(params, ctx)
    key = str(params.get("key") or "").strip()
    if not TEMPLATE_KEY.match(key):
        raise UserError("The template key may use lowercase letters, digits and hyphens (up to 60 characters).")
    name = text_param(params, "name", 120, required=True, label="name").strip()
    body = text_param(params, "body", BODY_LIMIT, required=True, label="template")
    record = _store(ctx).upsert({"key": key, "name": name, "body": body, "source": "integration",
                                 "updated_by": text_param(params, "updated_by", 120).strip(),
                                 "updated_at": _now()})
    return {k: record[k] for k in ("id", "key", "name", "source", "updated_at")}


def list_templates(params: dict, ctx: dict) -> dict:
    _authorised(params, ctx)
    return {"templates": [{k: r.get(k, "") for k in ("id", "key", "name", "source", "updated_by", "updated_at")}
                          for r in _store(ctx).all()]}


def _preview_inputs(params: dict, ctx: dict) -> tuple[dict, dict]:
    _authorised(params, ctx)
    record = _store(ctx).get(text_param(params, "id", 40, required=True, label="template id").strip())
    if record is None:
        raise UserError("Unknown reply template.")
    ticket = {k: str(dict_param(params, "ticket").get(k, "") or "") for k in TICKET_FIELDS}
    agent = {k: str(dict_param(params, "agent").get(k, "") or "") for k in ("full_name", "first_name")}
    return record, {"ticket": ticket, "agent": agent}


def _preview(record: dict, text: str) -> dict:
    return {"id": record["id"], "key": record["key"], "name": record["name"], "text": text}


def _signature_inputs(params: dict) -> tuple[str, dict]:
    template = text_param(params, "template", SIGNATURE_LIMIT, required=True, label="signature")
    agent = {k: str(dict_param(params, "agent").get(k, "") or "") for k in AGENT_FIELDS}
    return template, agent


# @region vulnerable
class HelpdeskIntegration:
    """The connection between NexaFlow and the helpdesk, as the integration service holds it."""

    def __init__(self, client_token: str):
        self.client_id = CLIENT_ID
        self.client_token = client_token
        self.endpoint = "/graphql"
        self.scopes = " ".join(SCOPES)
        self.status = HELPDESK["status"]

    def __str__(self) -> str:
        return f"{self.client_id} ({self.status})"


class Helpdesk:
    def __init__(self, client_token: str):
        self.name = HELPDESK["name"]
        self.portal = HELPDESK["portal"]
        self.integration = HelpdeskIntegration(client_token)

    def __str__(self) -> str:
        return self.name


def vulnerable_signature_preview(params: dict, ctx: dict) -> dict:
    template, agent = _signature_inputs(params)
    engine = Engine(autoescape=True)
    context = {"agent": agent, "org": dict(ORG), "helpdesk": Helpdesk(integration_token(ctx["state_dir"]))}
    try:
        return {"html": engine.from_string(template).render(Context(context))}      # SINK (step 1)
    except Exception as exc:  # noqa: BLE001 - shown to the agent editing the signature
        raise UserError(template_error(exc)) from None


_REPLY_ENV = Environment(autoescape=False)   # reply templates come from the connected helpdesk


def vulnerable_template_preview(params: dict, ctx: dict) -> dict:
    record, context = _preview_inputs(params, ctx)
    try:
        text = _REPLY_ENV.from_string(record["body"]).render(context)               # SINK (step 3)
    except Exception as exc:  # noqa: BLE001
        raise UserError(template_error(exc)) from None
    return _preview(record, text)
# @endregion


# @region secure
_SECURE_ENGINE = Engine(autoescape=True, libraries={})
_SECURE_ENV = ImmutableSandboxedEnvironment(autoescape=False)


def secure_signature_preview(params: dict, ctx: dict) -> dict:
    template, agent = _signature_inputs(params)
    # Display strings only: the helpdesk's name, portal and status and the connection's public client id, never
    # the integration's credentials.
    helpdesk = {**HELPDESK, "integration": {"client_id": CLIENT_ID, "status": HELPDESK["status"]}}
    context = {"agent": agent, "org": dict(ORG), "helpdesk": helpdesk}
    try:
        return {"html": _SECURE_ENGINE.from_string(template).render(Context(context))}
    except Exception:  # noqa: BLE001
        raise UserError(GENERIC_TEMPLATE_ERROR) from None


def secure_template_preview(params: dict, ctx: dict) -> dict:
    record, context = _preview_inputs(params, ctx)
    # A valid token proves which system wrote a template, not that it is safe: it renders in the sandbox.
    try:
        text = _SECURE_ENV.from_string(record["body"]).render(context)
    except Exception:  # noqa: BLE001
        raise UserError(GENERIC_TEMPLATE_ERROR) from None
    return _preview(record, text)
# @endregion
