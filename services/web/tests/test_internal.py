"""Internal fixture API: only on port 9000, only with the control token, restores from the snapshot."""
from __future__ import annotations

from nexaflow import db

INTERNAL = "http://localhost:9000"
HEADERS = {"X-Lab-Control-Token": "test-control-token"}


def test_internal_api_only_on_internal_port(app):
    client = app.test_client()
    assert client.post("/internal/fixtures/restore", json={"datasets": ["invoice_notes"]}, headers=HEADERS).status_code == 404
    assert client.get("/login", base_url=INTERNAL).status_code == 404
    assert client.get("/healthz", base_url=INTERNAL).status_code == 200


def test_internal_api_needs_token(app):
    client = app.test_client()
    resp = client.post("/internal/fixtures/restore", json={"datasets": ["invoice_notes"]}, base_url=INTERNAL)
    assert resp.status_code == 401
    resp = client.post("/internal/fixtures/restore", json={"datasets": ["invoice_notes"]}, base_url=INTERNAL,
                       headers={"X-Lab-Control-Token": "wrong"})
    assert resp.status_code == 401


def test_restore_rejects_unknown_datasets(app):
    client = app.test_client()
    assert client.post("/internal/fixtures/restore", json={"datasets": ["nope"]}, base_url=INTERNAL,
                       headers=HEADERS).status_code == 400
    assert client.post("/internal/fixtures/restore", json={"datasets": 5}, base_url=INTERNAL,
                       headers=HEADERS).status_code == 400


def test_restore_invoice_notes(app, login):
    b = login("marcus.lindqvist")
    b.get("/invoices/INV-2026-0142")
    b.post("/invoices/INV-2026-0142/note", {"customer_note": "{{ changed }}"})
    assert db.scalar("SELECT customer_note FROM invoices WHERE invoice_number = 'INV-2026-0142'") == "{{ changed }}"
    resp = app.test_client().post("/internal/fixtures/restore", json={"datasets": ["invoice_notes"]}, base_url=INTERNAL,
                                  headers=HEADERS)
    assert resp.status_code == 200 and resp.get_json() == {"ok": True, "restored": ["invoice_notes"]}
    assert db.scalar("SELECT customer_note FROM invoices WHERE invoice_number = 'INV-2026-0142'").startswith("Thank you")


def test_restore_automations_removes_learner_changes(app, login, stub):
    priya = login("priya.raman")
    priya.get("/admin/automation/new")
    priya.post("/admin/automation", {"name": "Temp", "trigger_event": "invoice.paid", "script": "actions.tag('t');"})
    marcus = login("marcus.lindqvist")
    page = marcus.text(marcus.get("/invoices/INV-2026-0163"))
    import re
    balance = re.search(r'name="amount" value="([0-9.]+)"', page).group(1)
    marcus.post("/invoices/INV-2026-0163/payments", {"amount": balance, "method": "BACS"})
    assert db.scalar("SELECT status FROM invoices WHERE invoice_number = 'INV-2026-0163'") == "paid"
    before = db.scalar("SELECT COUNT(*) FROM pristine.automations")
    resp = app.test_client().post("/internal/fixtures/restore", json={"datasets": ["automations"]}, base_url=INTERNAL,
                                  headers=HEADERS)
    assert resp.status_code == 200
    assert db.scalar("SELECT COUNT(*) FROM automations") == before
    assert db.scalar("SELECT status FROM invoices WHERE invoice_number = 'INV-2026-0163'") == "overdue"
    assert db.scalar("SELECT COUNT(*) FROM payments") == db.scalar("SELECT COUNT(*) FROM pristine.payments")
    new = db.execute("INSERT INTO automations (name, trigger_event, script, status) VALUES ('n', 'invoice.paid', 'x', 'draft') "
                     "RETURNING id", returning=True)
    assert new["id"] == before + 1


def test_restore_every_dataset(app):
    from nexaflow.fixtures import DATASETS
    resp = app.test_client().post("/internal/fixtures/restore", json={"datasets": sorted(DATASETS)}, base_url=INTERNAL,
                                  headers=HEADERS)
    assert resp.status_code == 200, resp.get_json()


def test_restore_all_keeps_accounts_working(app, login):
    db.execute("UPDATE email_templates SET body = 'changed' WHERE id = 1")
    resp = app.test_client().post("/internal/fixtures/restore", json={"datasets": "all"}, base_url=INTERNAL, headers=HEADERS)
    assert resp.status_code == 200
    assert db.scalar("SELECT body FROM email_templates WHERE id = 1") != "changed"
    login("dana.okafor")
