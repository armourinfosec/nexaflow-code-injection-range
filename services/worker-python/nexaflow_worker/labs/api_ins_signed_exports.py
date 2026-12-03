"""Report export service (api-rest-ins-signed-exports).

* File name patterns: an export's file name is written as a pattern, for example
  ``{{ report.slug }}-{{ period }}.{{ exports.format }}``; the API checks a pattern before it is saved and
  answers only whether it produces a valid file name.
* Export templates: layouts for exported reports. Templates the export service publishes are signed with the
  workspace's export signing key (HMAC-SHA256 of the body, hex); signed templates are trusted with the whole
  template language, unsigned ones render in restricted mode.
* Rendering: a report's rows rendered with a stored template.

The export signing key is this service's own, issued for the current reset.
"""
from __future__ import annotations

import re
from datetime import datetime, timezone

from jinja2 import Environment
from jinja2.sandbox import ImmutableSandboxedEnvironment, SandboxedEnvironment

from ..errors import UserError
from . import chain
from .common import dict_param, text_param

LAB_ID = "api-rest-ins-signed-exports"
OPERATIONS = {
    "export.pattern_check": ("vulnerable_pattern_check", "secure_pattern_check", 3),
    "export.template_list": ("template_list", "template_list", 3),
    "export.template_upload": ("template_upload", "template_upload", 3),
    "export.render": ("vulnerable_render", "secure_render", 5),
}

PATTERN_LIMIT = 1_000
TEMPLATE_LIMIT = 20_000
FILE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,120}$")
SIGNATURE = re.compile(r"^[0-9a-f]{64}$")
EXPORT_SETTINGS = {"format": "csv", "delimiter": ",", "timezone": "Europe/London"}
ROW_FIELDS = ("invoice_number", "customer", "issue_date", "due_date", "status", "total")
STANDARD_BODY = ("invoice_number,customer,issue_date,due_date,status,total\n"
                 "{% for row in rows %}{{ row.invoice_number }},\"{{ row.customer }}\",{{ row.issue_date }},"
                 "{{ row.due_date }},{{ row.status }},{{ '%.2f'|format(row.total) }}\n{% endfor %}")
# Published with the service; its signature is checked like any other.
PUBLISHED = {"id": "et_0c5a71e2", "name": "Invoice register (standard CSV)", "body": STANDARD_BODY,
             "uploaded_by": "NexaFlow export service", "uploaded_at": "2026-11-02T08:00:00Z"}


def signing_key(state_dir: str) -> str:
    return chain.derive(state_dir, "export-signing-key", 20)


def _store(ctx: dict) -> chain.RecordStore:
    return chain.RecordStore(ctx["state_dir"], "export-templates", "et_")


def _summary(record: dict, key: str) -> dict:
    return {"id": record["id"], "name": record["name"], "signed": _signed(record, key),
            "uploaded_by": record.get("uploaded_by", ""), "uploaded_at": record.get("uploaded_at", "")}


def _signed(record: dict, key: str) -> bool:
    return chain.same(record.get("signature") or "", chain.sign(key, record["body"]))


def _records(ctx: dict, key: str) -> list[dict]:
    return [{**PUBLISHED, "signature": chain.sign(key, PUBLISHED["body"])}] + _store(ctx).all()


def template_list(params: dict, ctx: dict) -> dict:
    key = signing_key(ctx["state_dir"])
    return {"templates": [_summary(r, key) for r in _records(ctx, key)]}


def template_upload(params: dict, ctx: dict) -> dict:
    """Store a template. A signature, when given, must be the template's HMAC-SHA256 with the signing key."""
    name = text_param(params, "name", 120, required=True, label="name").strip()
    body = text_param(params, "body", TEMPLATE_LIMIT, required=True, label="template")
    signature = text_param(params, "signature", 64).strip().lower()
    if signature and (not SIGNATURE.match(signature)
                      or not chain.same(signature, chain.sign(signing_key(ctx["state_dir"]), body))):
        raise UserError("The signature does not match this template. Upload it unsigned, or with the signature "
                        "published with it.")
    record = _store(ctx).add({"name": name, "body": body, "signature": signature,
                              "uploaded_by": str(params.get("uploaded_by") or "")[:120],
                              "uploaded_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")})
    return {"id": record["id"], "name": name, "signed": bool(signature)}


def _pattern_inputs(params: dict):
    pattern = text_param(params, "pattern", PATTERN_LIMIT, required=True, label="pattern")
    period = text_param(params, "period", 20)
    report = {k: str(dict_param(params, "report").get(k, "")) for k in ("id", "name", "slug", "dataset")}
    return pattern, period, report


def _file_name_verdict(name: str) -> dict:
    if not FILE_NAME.match(name):
        raise UserError("The pattern does not produce a valid file name.")
    return {"valid": True}


def _template(ctx: dict, template_id: str) -> tuple[dict, str]:
    key = signing_key(ctx["state_dir"])
    record = next((r for r in _records(ctx, key) if r["id"] == template_id), None)
    if record is None:
        raise UserError("Unknown export template.")
    return record, key


def _rows(params: dict) -> list[dict]:
    rows = params.get("rows") if isinstance(params.get("rows"), list) else []
    return [{k: (row.get(k) if isinstance(row, dict) else "") for k in ROW_FIELDS} for row in rows[:200]]


def _rendered(record: dict, signed: bool, content: str) -> dict:
    return {"name": record["name"], "signed": signed, "content": content}


# @region vulnerable
class ExportSettings:
    """The workspace's export settings, as the export service holds them."""

    def __init__(self, key: str):
        self.format = EXPORT_SETTINGS["format"]
        self.delimiter = EXPORT_SETTINGS["delimiter"]
        self.timezone = EXPORT_SETTINGS["timezone"]
        self.signing_key = key

    def __str__(self) -> str:
        return f"{self.format} export settings"


_PATTERN_ENV = SandboxedEnvironment()


def vulnerable_pattern_check(params: dict, ctx: dict) -> dict:
    pattern, period, report = _pattern_inputs(params)
    context = {"report": report, "period": period, "exports": ExportSettings(signing_key(ctx["state_dir"]))}
    try:
        name = _PATTERN_ENV.from_string(pattern).render(context)    # SINK (step 1: sandboxed, but the key is here)
    except Exception:  # noqa: BLE001
        raise UserError("The pattern could not be rendered.") from None
    return _file_name_verdict(name)


def vulnerable_render(params: dict, ctx: dict) -> dict:
    record, key = _template(ctx, text_param(params, "id", 40, required=True, label="template id"))
    signed = _signed(record, key)
    # Signed templates come from the export service: trusted with the whole language.
    env = Environment(autoescape=False) if signed else SandboxedEnvironment(autoescape=False)
    context = {"report": dict_param(params, "report"), "rows": _rows(params)}
    try:
        content = env.from_string(record["body"]).render(context)  # SINK (step 3: a plain Environment)
    except Exception as exc:  # noqa: BLE001
        raise UserError(f"The export template could not be rendered: {exc.__class__.__name__}.") from None
    return _rendered(record, signed, content)
# @endregion


# @region secure
_SECURE_ENV = ImmutableSandboxedEnvironment(autoescape=False)


def secure_pattern_check(params: dict, ctx: dict) -> dict:
    pattern, period, report = _pattern_inputs(params)
    # File names need the export format, nothing else: the signing key stays in the export service.
    context = {"report": report, "period": period, "exports": {"format": EXPORT_SETTINGS["format"]}}
    try:
        name = _SECURE_ENV.from_string(pattern).render(context)
    except Exception:  # noqa: BLE001
        raise UserError("The pattern could not be rendered.") from None
    return _file_name_verdict(name)


def secure_render(params: dict, ctx: dict) -> dict:
    record, key = _template(ctx, text_param(params, "id", 40, required=True, label="template id"))
    signed = _signed(record, key)
    # A signature proves who published a template, not that it is safe: every template is sandboxed data.
    context = {"report": dict_param(params, "report"), "rows": _rows(params)}
    try:
        content = _SECURE_ENV.from_string(record["body"]).render(context)
    except Exception as exc:  # noqa: BLE001
        raise UserError(f"The export template could not be rendered: {exc.__class__.__name__}.") from None
    return _rendered(record, signed, content)
# @endregion
