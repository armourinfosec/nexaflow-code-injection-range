"""Client for NexaFlow's rendering and rules services.

Every template, formula, rule and automation script is evaluated by a dedicated service over HTTP. NexaFlow
itself never compiles or evaluates user-supplied templates or code. After each call the outcome is reported
to the platform's observation endpoint (fire-and-forget: it never delays or fails the user's request).
"""
from __future__ import annotations

import json
import logging
import os
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

log = logging.getLogger("nexaflow.services")

# Service per business operation.
SERVICES = {
    "invoice.preview": "render-invoice",
    "email.preview": "render-mail",
    "report_layout.preview": "render-reports",
    "notification.test": "render-notify",
    "document.export": "render-docs",
    "layout.preview": "render-contracts",
    "campaign.preview": "render-campaigns",
    "macro.preview": "render-support",
    "pricing.test": "rules-pricing",
    "validation.test": "rules-forms",
    "report.compute": "calc-reports",
    "routing.test": "rules-approvals",
    "automation.lint": "automation-runner",
    "automation.run": "automation-runner",
    # REST API (/api/v2, /api/v1)
    "quote.preview": "api-quote-notes",
    "partner_message.preview": "api-partner-message",
    "statement.render": "api-legacy-statement",
    "report.render": "api-report-fields",
    "notification.check": "api-batch-notify",
    "ledger.compute": "api-ledger-cursor",
    "receipt.render": "api-receipt-template",
    "rule.evaluate": "api-internal-rules",
    "webhook.test": "api-webhook-transform",
    # SOAP services (/soap)
    "api.soap.letter": "api-soap-letter",
    "api.soap.email": "api-soap-email",
    "api.soap.statement": "api-soap-statement",
    "api.soap.validate": "api-soap-validate",
    "api.soap.report": "api-soap-report",
    "api.soap.rating": "api-soap-rating",
    "api.soap.clause": "api-soap-clause",
    "api.soap.transform": "api-soap-transform",
    # GraphQL APIs (/graphql, /graphql/partner)
    "api.gql.title": "api-gql-title",
    "api.gql.snippet": "api-gql-snippet",
    "api.gql.deliverable": "api-gql-deliverable",
    "api.gql.layout": "api-gql-layout",
    "api.gql.columns": "api-gql-columns",
    "api.gql.document": "api-gql-document",
    "api.gql.routing": "api-gql-routing",
    "api.gql.transform": "api-gql-transform",
    # REST API v3 and the partner, export, ledger and automation services
    "partner_message.render": "api-vh-dialect",
    "notification.dry_run": "api-vh-dry-run",
    "routing.rule_test": "api-vh-routing",
    "automation_bundle.import": "api-vh-automation",
    "automation_bundle.dry_run": "api-vh-automation",
    "portal.welcome_preview": "api-ins-pricing",
    "oauth.client_token": "api-ins-pricing",
    "oauth.token_check": "api-ins-pricing",
    "quote.simulate": "api-ins-pricing",
    "export.pattern_check": "api-ins-exports",
    "export.template_list": "api-ins-exports",
    "export.template_upload": "api-ins-exports",
    "export.render": "api-ins-exports",
    "dunning.preview": "api-ins-ledger",
    "ledger.session_open": "api-ins-ledger",
    "ledger.column_put": "api-ins-ledger",
    "ledger.custom_view": "api-ins-ledger",
    "form.rule_test": "api-ins-automation",
    "signed_automation.import": "api-ins-automation",
    "signed_automation.list": "api-ins-automation",
    "signed_automation.dry_run": "api-ins-automation",
    # SOAP version 2 services and the contract, approval, rate-card and trigger services
    "cover_note.render": "api-vh-cover-note",
    "report_footer.render": "api-vh-footer",
    "digest.queue": "api-vh-digest",
    "rating.quote_v2": "api-vh-rating",
    "contract.approval_check": "api-ins-contracts",
    "contract_layout.upload": "api-ins-contracts",
    "contract_layout.list": "api-ins-contracts",
    "contract.render_countersigned": "api-ins-contracts",
    "approval.notice_preview": "api-ins-bridge",
    "approval.bridge_route": "api-ins-bridge",
    "rate_card.validate": "api-ins-rate-cards",
    "rate_card.import": "api-ins-rate-cards",
    "rate_card.list": "api-ins-rate-cards",
    "rate_card.quote": "api-ins-rate-cards",
    "trigger.describe": "api-ins-triggers",
    "trigger.register": "api-ins-triggers",
    "trigger.list": "api-ins-triggers",
    "trigger.fire": "api-ins-triggers",
    # GraphQL workspace fields, the notifications endpoint and the dashboard, helpdesk, inbound and delegation services
    "layout_preview.render": "api-vh-layout",
    "deliverability.check": "api-vh-deliverability",
    "email_block.preview": "api-vh-email-blocks",
    "theme.preview": "api-vh-themes",
    "template.lint": "api-ins-dashboards",
    "dashboard.import": "api-ins-dashboards",
    "dashboard.list": "api-ins-dashboards",
    "dashboard.view": "api-ins-dashboards",
    "helpdesk.signature_preview": "api-ins-helpdesk",
    "helpdesk.token_check": "api-ins-helpdesk",
    "reply_template.upsert": "api-ins-helpdesk",
    "reply_template.list": "api-ins-helpdesk",
    "reply_template.preview": "api-ins-helpdesk",
    "automation.guard": "api-ins-inbound",
    "inbound_event.receive": "api-ins-inbound",
    "inbound_event.list": "api-ins-inbound",
    "inbound_event.replay": "api-ins-inbound",
    "document_template.check": "api-ins-delegation",
    "delegation.grant": "api-ins-delegation",
    "delegation.status": "api-ins-delegation",
    "legacy_route.simulate": "api-ins-delegation",
}

# Client-side timeout per operation: the service's own budget plus headroom.
TIMEOUTS = {"document.export": 18.0, "pricing.test": 8.0, "validation.test": 8.0, "routing.test": 8.0,
            "report.compute": 12.0, "automation.run": 10.0, "automation.lint": 8.0, "ledger.compute": 8.0,
            "rule.evaluate": 8.0, "webhook.test": 8.0, "api.soap.rating": 8.0, "api.soap.transform": 8.0,
            "api.gql.columns": 8.0, "api.gql.routing": 8.0, "api.gql.transform": 8.0,
            "routing.rule_test": 8.0, "automation_bundle.dry_run": 8.0, "quote.simulate": 8.0,
            "ledger.custom_view": 8.0, "form.rule_test": 8.0, "signed_automation.dry_run": 8.0,
            "digest.queue": 12.0, "rating.quote_v2": 8.0, "contract.approval_check": 8.0,
            "approval.bridge_route": 8.0, "rate_card.quote": 8.0, "trigger.describe": 8.0, "trigger.fire": 8.0,
            "layout_preview.render": 8.0, "email_block.preview": 8.0, "theme.preview": 8.0, "dashboard.view": 8.0,
            "reply_template.preview": 8.0, "inbound_event.replay": 8.0, "document_template.check": 8.0,
            "legacy_route.simulate": 8.0}
DEFAULT_TIMEOUT = 10.0
OUTPUT_CAP = 64 * 1024

UNAVAILABLE = "This service is temporarily unavailable. Please try again in a few minutes."
TOO_LONG = "The request took too long to process."


@dataclass
class ServiceResult:
    status: str                     # ok | error | timeout | unavailable
    mode: str | None = None
    result: dict = field(default_factory=dict)
    error: str | None = None
    elapsed_ms: int = 0
    http_status: int | None = None

    @property
    def ok(self) -> bool:
        return self.status == "ok"

    @property
    def message(self) -> str:
        if self.status == "timeout":
            return TOO_LONG
        if self.status == "unavailable":
            return UNAVAILABLE
        return self.error or ""


_executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="observe")


def _settings():
    try:
        from flask import current_app, has_app_context
        if has_app_context():
            cfg = current_app.config
            return cfg["WORKER_URL_TEMPLATE"], cfg["SERVICE_KEY"], cfg["VALIDATOR_URL"], cfg["OBSERVER_TOKEN"]
    except ImportError:  # pragma: no cover
        pass
    return (os.environ.get("WORKER_URL_TEMPLATE", "http://{name}:8700"),
            os.environ.get("SERVICE_KEY", "nexaflow-local-service-key"),
            os.environ.get("VALIDATOR_URL", "http://validator:7100"),
            os.environ.get("OBSERVER_TOKEN", "nexaflow-local-observer-token"))


def _post_json(url: str, body: dict, headers: dict, timeout: float) -> tuple[int, dict]:
    data = json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, method="POST",
                                 headers={"Content-Type": "application/json", **headers})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as exc:
        try:
            payload = json.loads(exc.read().decode("utf-8") or "{}")
        except ValueError:
            payload = {}
        return exc.code, payload


def output_text(res: ServiceResult) -> str:
    if res.status == "ok":
        text = json.dumps(res.result, ensure_ascii=False)
    else:
        text = res.message
    return text[:OUTPUT_CAP]


def _send_observation(url: str, token: str, payload: dict) -> None:
    try:
        _post_json(url.rstrip("/") + "/v1/observations", payload, {"X-Observer-Token": token}, 2.0)
    except Exception:  # never let reporting affect the business flow
        log.debug("observation not delivered", exc_info=True)


def call(operation: str, params: dict, *, inputs: dict, actor: str | None, request_ref: str | None = None,
         trigger: str = "interactive", timeout: float | None = None) -> ServiceResult:
    """Run one operation on its service and report what NexaFlow received."""
    worker = SERVICES[operation]
    url_template, service_key, validator_url, observer_token = _settings()
    url = url_template.format(name=worker).rstrip("/") + f"/v1/ops/{operation}"
    body = {"params": params, "context": {"actor": actor or "system", "request_ref": request_ref or "",
                                          "trigger": trigger}}
    started = time.monotonic()
    try:
        status, payload = _post_json(url, body, {"X-NexaFlow-Service-Key": service_key},
                                     timeout or TIMEOUTS.get(operation, DEFAULT_TIMEOUT))
    except (urllib.error.URLError, OSError, ValueError) as exc:
        elapsed = int((time.monotonic() - started) * 1000)
        timed_out = "timed out" in str(exc).lower()
        log.warning("%s on %s failed: %s", operation, worker, exc)
        return ServiceResult(status="timeout" if timed_out else "unavailable", elapsed_ms=elapsed)
    elapsed = int((time.monotonic() - started) * 1000)
    mode = payload.get("mode") if isinstance(payload, dict) else None
    if status == 200 and payload.get("ok"):
        res = ServiceResult("ok", mode, payload.get("result") or {}, None, elapsed, status)
    elif status == 504 or payload.get("timeout"):
        res = ServiceResult("timeout", mode, {}, payload.get("error") or TOO_LONG, elapsed, status)
    elif status == 422:
        res = ServiceResult("error", mode, {}, payload.get("error") or "The request could not be processed.", elapsed, status)
    elif status in (401, 404) or mode is None:
        log.error("%s on %s answered %s", operation, worker, status)
        return ServiceResult("unavailable", mode, {}, None, elapsed, status)
    else:
        res = ServiceResult("error", mode, {}, payload.get("error") or "The service could not complete the request.",
                            elapsed, status)
    observation = {
        "worker": worker, "operation": operation, "trigger": trigger, "actor": actor or "system",
        "request_ref": request_ref or "", "worker_mode": mode, "worker_status": res.status, "elapsed_ms": elapsed,
        "inputs": {k: ("" if v is None else str(v)) for k, v in inputs.items()}, "output_text": output_text(res),
    }
    _executor.submit(_send_observation, validator_url, observer_token, observation)
    return res
