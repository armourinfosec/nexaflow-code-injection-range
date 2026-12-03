"""Test fixtures: a scratch PostgreSQL database built from the real init scripts, and stubbed services.

Needs DATABASE_URL (application role) and DB_ADMIN_URL (superuser, any database), as provided by the
`web-tests` compose service. Each test session creates its own database and drops it afterwards.
"""
from __future__ import annotations

import html
import json
import os
import re
import secrets
import urllib.parse
from pathlib import Path

import psycopg
import pytest

from nexaflow import create_app, db, workers

HERE = Path(__file__).resolve().parent
SQL_DIR = next(p for p in (HERE.parent / "db", HERE.parents[2] / "services" / "db" / "init") if p.is_dir())
PASSWORD = os.environ.get("LAB_ACCOUNT_PASSWORD", "NexaFlow!2026")
TEST_DB = f"nexaflow_test_{secrets.token_hex(4)}"
PARTNER_TOKEN = "nfp_" + "a1" * 16          # the access token the stubbed OAuth service issues and accepts
LEDGER_SESSION = "lss_" + "b2" * 16


def _with_db(url: str, name: str) -> str:
    parts = urllib.parse.urlsplit(url)
    return urllib.parse.urlunsplit(parts._replace(path="/" + name))


@pytest.fixture(scope="session")
def database_url():
    admin_url = os.environ.get("DB_ADMIN_URL")
    app_url = os.environ.get("DATABASE_URL")
    if not admin_url or not app_url:
        pytest.skip("DATABASE_URL and DB_ADMIN_URL are required")
    with psycopg.connect(admin_url, autocommit=True) as conn:
        conn.execute(f'CREATE DATABASE "{TEST_DB}" OWNER nexaflow_app')
    with psycopg.connect(_with_db(admin_url, TEST_DB), autocommit=True) as conn:
        conn.execute("GRANT CONNECT ON DATABASE \"%s\" TO nexaflow_app" % TEST_DB)
        for name in ("01-schema.sql", "02-seed.sql", "03-pristine.sql"):
            conn.execute((SQL_DIR / name).read_text(encoding="utf-8"))
    yield _with_db(app_url, TEST_DB)
    if db._pool is not None:
        db._pool.close()
        db._pool = None
    with psycopg.connect(admin_url, autocommit=True) as conn:
        conn.execute("SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = %s", (TEST_DB,))
        conn.execute(f'DROP DATABASE IF EXISTS "{TEST_DB}"')


class ServiceStub:
    """Answers service calls like the real services do, and records every call and observation."""

    def __init__(self):
        self.calls: list[tuple[str, dict]] = []
        self.observations: list[dict] = []
        self.overrides: dict[str, object] = {}
        self.mode = "vulnerable"

    def default(self, op: str, params: dict) -> dict:
        if op == "invoice.preview":
            return {"html": f"<p>Invoice {params['invoice']['number']}</p><p>{html.escape(params['customer_note'])}</p>"}
        if op in ("email.preview", "campaign.preview"):
            return {"subject": params["subject"], "html": f"<div>{html.escape(params['body'])}</div>"}
        if op == "report_layout.preview":
            return {"header_html": "<h1>Header</h1>", "footer_html": "<p>Footer</p>"}
        if op == "notification.test":
            return {"status": "sent", "recipient_count": len(params["recipients"])}
        if op == "document.export":
            return {"size_bytes": 18432, "page_count": 2}
        if op == "layout.preview":
            return {"html": "<h1>Agreement</h1>"}
        if op == "macro.preview":
            return {"text": "Hi Sam,\n\nThanks for getting in touch."}
        if op == "pricing.test":
            return {"value": 625.0, "numeric": True}
        if op == "validation.test":
            return {"value": True}
        if op == "report.compute":
            return {"values": [["calc"] * len(params["columns"]) for _ in params["rows"]]}
        if op == "routing.test":
            return {"value": True, "matched": True}
        if op == "automation.lint":
            return {"valid": True}
        if op == "automation.run":
            return {"status": "succeeded", "log": ["Payment received"], "actions": [{"type": "tag", "name": "paid-in-full"}]}
        # REST API operations
        if op == "quote.preview":
            notes = "".join(f"<p>{html.escape(n['text'])}</p>" for n in params["notes"] if n["audience"] == "customer")
            return {"html": f"<h1>Quote {params['quote']['number']}</h1>{notes}"}
        if op == "partner_message.preview":
            return {"format": params["format"], "subject": params["subject"], "html": f"<div>{html.escape(params['body'])}</div>"}
        if op == "statement.render":
            return {"html": f"<h1>Statement {params['statement']['customer']['account_number']}</h1>"
                            f"<p>{html.escape(params['footer'])}</p>"}
        if op == "report.render":
            return {"header_html": f"<h1>{html.escape(params['report']['name'])}</h1>"}
        if op == "notification.check":
            return {"deliverable": bool(params["body"].strip())}
        if op == "ledger.compute":
            return {"values": [{name: 1.5 for name in params["columns"]} for _ in params["rows"]]}
        if op == "receipt.render":
            return {"source": "draft" if params["template"] else "published", "html": "<h1>Receipt</h1>"}
        if op == "rule.evaluate":
            return {"value": True, "matched": True}
        if op == "webhook.test":
            return {"request": {"method": "POST", "url": params["webhook"]["url"], "headers": {},
                                "body": {"event": params["event"]}}, "delivered": False}
        # SOAP services
        if op == "api.soap.letter":
            return {"html": f"<p>{html.escape(params['body'])}</p><p>{html.escape(params['closing'])}</p>"}
        if op == "api.soap.email":
            return {"subject": params["subject"], "html": f"<div>{html.escape(params['body'])}</div>"}
        if op == "api.soap.statement":
            return {"html": f"<h1>Statement {params['statement']['customer']['account_number']}</h1>"
                            f"<p>{html.escape(params['remark'])}</p>"}
        if op == "api.soap.validate":
            return {"valid": True}
        if op == "api.soap.report":
            return {"header_html": f"<h1>{html.escape(params['report']['title'])}</h1>"}
        if op == "api.soap.rating":
            return {"value": 625.0, "numeric": True}
        if op == "api.soap.clause":
            return {"clause": params["clause"], "title": "Payment terms",
                    "html": f"<p>Prepared by {html.escape(params['signatory'])}</p>"}
        if op == "api.soap.transform":
            return {"event": params["event"], "record": dict(params["record"]), "steps_applied": len(params["steps"])}
        # GraphQL APIs
        if op == "api.gql.title":
            return {"html": f"<h1>{html.escape(params['title'] or params['report']['name'])}</h1>"}
        if op == "api.gql.snippet":
            return {"subject": params["subject"], "html": f"<div>{html.escape(params['body'])}</div>"}
        if op == "api.gql.deliverable":
            return {"deliverable": bool(params["body"].strip())}
        if op == "api.gql.layout":
            return {"header_html": f"<h1>{html.escape(params['report']['title'])}</h1>"}
        if op == "api.gql.columns":
            return {"values": [[len(c["formula"]) for c in params["columns"]] for _ in params["rows"]]}
        if op == "api.gql.document":
            return {"title": params["document"]["title"],
                    "html": f"<h1>{html.escape(params['document']['title'])}</h1>"}
        if op == "api.gql.routing":
            return {"value": True, "matched": True}
        if op == "api.gql.transform":
            transform = params["transform"]
            return {"transform": transform if isinstance(transform, str) else next(iter(transform)),
                    "body": {"event": params["event"], "data": params["record"]}}
        # Very Hard and Insane REST API labs
        if op == "partner_message.render":
            return {"subject": params["subject"], "html": f"<div>{html.escape(params['body'])}</div>"}
        if op == "notification.dry_run":
            return {"deliverable": bool(params["body"].strip())}
        if op == "routing.rule_test":
            return {"matched": True, "conditions": [{"path": c["path"], "value": True, "met": True}
                                                    for c in params["conditions"]]}
        if op == "automation_bundle.import":
            return {"id": "imp_1f2e3d4c", "name": params["name"], "event": params["event"], "steps": len(params["steps"])}
        if op in ("automation_bundle.dry_run", "signed_automation.dry_run"):
            return {"id": params["id"], "name": "Close paid invoices", "event": params["event"] or "invoice.paid",
                    "dry_run": True, "log": [], "actions": [{"type": "tag", "tag": "paid-in-full"}]}
        if op == "portal.welcome_preview":
            return {"html": f"<h2>{html.escape(params['template'])}</h2>"}
        if op == "oauth.client_token":
            return {"access_token": PARTNER_TOKEN, "token_type": "Bearer", "expires_in": 3600, "scope": "partner.quotes"}
        if op == "oauth.token_check":
            active = params["token"] == PARTNER_TOKEN
            return {"active": True, "client_id": "kr-partner-portal", "scope": "partner.quotes"} if active else {"active": False}
        if op == "quote.simulate":
            return {"value": 102.24, "numeric": True}
        if op == "export.pattern_check":
            return {"valid": True}
        if op == "export.template_list":
            return {"templates": [{"id": "et_0c5a71e2", "name": "Invoice register (standard CSV)", "signed": True,
                                   "uploaded_by": "NexaFlow export service", "uploaded_at": "2026-11-02T08:00:00Z"}]}
        if op == "export.template_upload":
            return {"id": "et_1a2b3c4d", "name": params["name"], "signed": bool(params["signature"])}
        if op == "export.render":
            return {"name": "Invoice register (standard CSV)", "signed": True,
                    "content": "invoice_number\n" + "".join(f"{r['invoice_number']}\n" for r in params["rows"])}
        if op == "dunning.preview":
            return {"html": f"<p>{html.escape(params['template'])}</p>"}
        if op == "ledger.session_open":
            return {"session": LEDGER_SESSION, "account": params["account"], "expires_in": 1800}
        if op == "ledger.column_put":
            return {"name": params["name"], "label": params["label"], "formula": params["formula"], "status": "saved",
                    "view": "/api/v2/ledger/views/custom"}
        if op == "ledger.custom_view":
            return {"columns": [{"name": "interest", "label": "Interest"}], "values": [{"interest": 1.5} for _ in params["rows"]]}
        if op == "form.rule_test":
            return {"valid": True}
        if op == "signed_automation.import":
            return {"id": "sig_1a2b3c4d", "name": params["name"], "event": params["event"], "signed": True}
        if op == "signed_automation.list":
            return {"automations": [{"id": "sig_1a2b3c4d", "name": "Partner paid", "event": "invoice.paid",
                                     "imported_by": "Priya Raman", "imported_at": "2026-12-01T09:00:00Z"}]}
        # Very Hard and Insane SOAP labs
        if op == "cover_note.render":
            return {"html": f"<h1>{html.escape(params['subject'])}</h1><p>{html.escape(params['note'])}</p>"}
        if op == "report_footer.render":
            return {"footer_html": f"<p>{html.escape(params['footer'])}</p>"}
        if op == "digest.queue":
            return {"queued": True}
        if op == "rating.quote_v2":
            return {"value": 625.0, "numeric": True}
        if op == "contract.approval_check":
            return {"approved": True}
        if op == "contract_layout.list":
            return {"layouts": [{"id": "cl_1a2b3c4d", "name": "Standard MSA", "countersigned": True,
                                 "uploaded_by": "Contracts office", "uploaded_at": "2026-11-20T09:00:00Z"}]}
        if op == "contract_layout.upload":
            return {"id": "cl_5e6f7a8b", "name": params["name"], "countersigned": bool(params["countersignature"])}
        if op == "contract.render_countersigned":
            return {"id": params["id"], "name": "Standard MSA", "countersigned": True,
                    "html": f"<h1>Agreement {html.escape(params['contract']['number'])}</h1>"}
        if op == "approval.notice_preview":
            return {"html": f"<p>{html.escape(params['template'])}</p>"}
        if op == "approval.bridge_route":
            if params["account"] != "approvals-bridge" or params["password"] != "c3" * 10:
                return {"authenticated": False}
            return {"authenticated": True, "matched": True, "value": True}
        if op == "rate_card.validate":
            return {"valid": True}
        if op == "rate_card.list":
            return {"cards": [{"id": "rc_1a2b3c4d", "name": "Nordvik list", "partner_code": "KRP-NORD",
                               "partner_name": "Nordvik Distribution", "tiers": 2, "imported_by": "Marcus Lindqvist",
                               "imported_at": "2026-11-20T09:00:00Z"}],
                    "partners": [{"code": "KRP-NORD", "name": "Nordvik Distribution"}]}
        if op == "rate_card.import":
            return {"id": "rc_5e6f7a8b", "name": params["name"], "partner_code": "KRP-NORD", "tiers": 2}
        if op == "rate_card.quote":
            return {"card": params["id"], "tier": "Volume", "value": 500.0, "numeric": True}
        if op == "trigger.describe":
            return {"text": params["description"]}
        if op == "trigger.list":
            return {"triggers": [{"id": "trg_1a2b3c4d", "name": "Brightline paid", "event": "invoice.paid",
                                  "verified": True, "registered_by": "Priya Raman",
                                  "registered_at": "2026-11-20T09:00:00Z"}]}
        if op == "trigger.register":
            return {"id": "trg_5e6f7a8b", "name": params["name"], "event": params["event"],
                    "verified": bool(params["secret"])}
        if op == "trigger.fire":
            return {"id": params["id"], "name": "Brightline paid", "event": "invoice.paid", "verified": True,
                    "log": ["Payment received"], "actions": ["tag erp-paid"], "result": None}
        # GraphQL workspace fields, the notifications API and the dashboard, helpdesk, inbound and delegation services
        if op == "layout_preview.render":
            return {"syntax": params["syntax"],
                    "html": f'<div class="nf-layout-preview">{html.escape(params["body"])}</div>'}
        if op == "deliverability.check":
            return {"deliverable": "{% if false %}" not in params["body"]}
        if op == "email_block.preview":
            return {"html": f'<div class="nf-email-block">{html.escape(params["body"])}</div>'}
        if op == "theme.preview":
            return {"html": f"<main>{len(params['snippets'])} snippets</main>"}
        if op == "template.lint":
            return {"ok": "nosuch" not in params["body"]}
        if op == "dashboard.list":
            return {"dashboards": [{"id": "dsh_0b1d5e7a", "name": "Receivables overview", "signed": True,
                                    "widgets": 5, "imported_by": "NexaFlow reporting",
                                    "imported_at": "2026-11-02T08:00:00Z"}]}
        if op == "dashboard.import":
            return {"id": "dsh_5e6f7a8b", "name": params["name"], "signed": bool(params["signature"]), "widgets": 2}
        if op == "dashboard.view":
            return {"id": params["id"], "name": "Receivables overview", "signed": True,
                    "widgets": [{"title": "Overdue share", "format": "percent", "value": 26.63}]}
        if op == "helpdesk.signature_preview":
            return {"html": f"<p>{html.escape(params['template'])}</p>"}
        if op == "helpdesk.token_check":
            return {"active": params["token"] == "hdi_" + "a" * 24, "client_id": "nexaflow-helpdesk",
                    "scopes": ["reply_templates"]}
        if op == "reply_template.list":
            return {"templates": [{"id": "rt_1a2b3c4d", "key": "welcome", "name": "Welcome", "source": "integration",
                                   "updated_by": "Brightdesk", "updated_at": "2026-11-20T09:00:00Z"}]}
        if op == "reply_template.upsert":
            return {"id": "rt_5e6f7a8b", "key": params["key"], "name": params["name"], "source": "integration",
                    "updated_at": "2026-12-03T09:00:00Z"}
        if op == "reply_template.preview":
            return {"id": params["id"], "key": "welcome", "name": "Welcome",
                    "text": f"Hi {params['ticket']['contact_first_name']}"}
        if op == "automation.guard":
            return {"value": True}
        if op == "inbound_event.receive":
            return {"id": "evt_1a2b3c4d", "event": "invoice.paid", "verified": True, "status": "accepted"}
        if op == "inbound_event.list":
            return {"events": []}
        if op == "inbound_event.replay":
            return {"id": params["id"], "source": "erp-sync", "event": "invoice.paid", "verified": True,
                    "log": ["Payment received"], "actions": [{"type": "tag", "tag": "erp-synced"}], "result": None}
        if op == "document_template.check":
            return {"renders": True}
        if op == "delegation.grant":
            return {"granted": True, "account": params["account"], "scope": "legacy-routing", "expires_in": 28800}
        if op == "delegation.status":
            return {"delegated": False}
        if op == "legacy_route.simulate":
            return {"matched": True, "value": "true"}
        raise AssertionError(f"unexpected operation {op}")

    def __call__(self, url: str, body: dict, headers: dict, timeout: float):
        if url.endswith("/v1/observations"):
            assert headers.get("X-Observer-Token")
            self.observations.append(body)
            return 200, {"accepted": True}
        assert headers.get("X-NexaFlow-Service-Key")
        op = url.rsplit("/", 1)[-1]
        params = body["params"]
        self.calls.append((op, body))
        override = self.overrides.get(op)
        if override is not None:
            result = override(params) if callable(override) else override
            if isinstance(result, Exception):
                raise result
            status, payload = result
            payload = {**payload, "mode": payload.get("mode", self.mode)}
            return status, payload
        return 200, {"ok": True, "mode": self.mode, "result": self.default(op, params), "elapsed_ms": 3}

    def last(self, op: str) -> dict:
        return [b for o, b in self.calls if o == op][-1]

    def observed(self, op: str) -> dict:
        return [o for o in self.observations if o["operation"] == op][-1]


class _Sync:
    def submit(self, fn, *args, **kwargs):
        fn(*args, **kwargs)


@pytest.fixture(scope="session")
def app(database_url):
    application = create_app({"DATABASE_URL": database_url, "TESTING": True, "LAB_ACCOUNT_PASSWORD": PASSWORD,
                              "LAB_CONTROL_TOKEN": "test-control-token"})
    return application


@pytest.fixture()
def stub(monkeypatch):
    s = ServiceStub()
    monkeypatch.setattr(workers, "_post_json", s)
    monkeypatch.setattr(workers, "_executor", _Sync())
    return s


@pytest.fixture()
def restore_all(app):
    from nexaflow import fixtures
    yield
    with app.app_context():
        with db.transaction() as conn:
            fixtures.restore(conn, "all")
        from nexaflow import auth
        auth.set_lab_passwords(app)


CSRF_RE = re.compile(r'name="csrf_token" value="([^"]+)"')


class Browser:
    def __init__(self, client):
        self.client = client
        self.token = None

    def get(self, path, **kw):
        resp = self.client.get(path, **kw)
        m = CSRF_RE.search(resp.get_data(as_text=True))
        if m:
            self.token = m.group(1)
        return resp

    def post(self, path, data=None, **kw):
        if self.token is None:
            self.get("/login")
        data = dict(data or {})
        data.setdefault("csrf_token", self.token)
        resp = self.client.post(path, data=data, **kw)
        m = CSRF_RE.search(resp.get_data(as_text=True))
        if m:
            self.token = m.group(1)
        return resp

    def text(self, resp) -> str:
        return resp.get_data(as_text=True)


@pytest.fixture()
def login(app):
    def _login(username: str, password: str = PASSWORD) -> Browser:
        b = Browser(app.test_client())
        b.get("/login")
        resp = b.post("/login", {"username": username, "password": password})
        assert resp.status_code == 302, b.text(resp)[:500]
        b.get("/dashboard")
        return b
    return _login


def iframe_html(page: str) -> str:
    m = re.search(r'<iframe class="doc-frame[^"]*" title="[^"]*" sandbox srcdoc="([^"]*)"', page)
    return html.unescape(m.group(1)) if m else ""


def json_dumps(value) -> str:
    return json.dumps(value)
