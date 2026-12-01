"""Business features that use the rendering and rules services (services stubbed)."""
from __future__ import annotations

import re

from conftest import iframe_html

from nexaflow import db, jobs


def _obs_ok(stub, op, worker, inputs):
    o = stub.observed(op)
    assert o["worker"] == worker and o["operation"] == op
    assert o["worker_mode"] == "vulnerable" and o["worker_status"] == "ok"
    assert o["inputs"] == inputs
    assert isinstance(o["elapsed_ms"], int) and o["actor"]
    return o


# ---------------------------------------------------------------- invoices
def test_invoice_preview(login, stub):
    b = login("marcus.lindqvist")
    b.get("/invoices/INV-2026-0142")
    resp = b.post("/invoices/INV-2026-0142/preview", {"customer_note": "Please pay by Friday."})
    assert resp.status_code == 200
    call = stub.last("invoice.preview")
    assert call["params"]["customer_note"] == "Please pay by Friday."
    assert call["params"]["invoice"]["number"] == "INV-2026-0142"
    assert call["params"]["invoice"]["lines"] and call["params"]["org"]["name"]
    assert call["context"] == {"actor": "marcus.lindqvist", "request_ref": "INV-2026-0142", "trigger": "interactive"}
    assert "Please pay by Friday." in iframe_html(b.text(resp))
    o = _obs_ok(stub, "invoice.preview", "render-invoice", {"customer_note": "Please pay by Friday."})
    assert "Please pay by Friday." in o["output_text"] and o["trigger"] == "interactive"


def test_invoice_preview_errors(login, stub):
    b = login("marcus.lindqvist")
    b.get("/invoices/INV-2026-0142")
    stub.overrides["invoice.preview"] = (422, {"ok": False, "error": "Template error: unexpected '}' (line 1)"})
    page = b.text(b.post("/invoices/INV-2026-0142/preview", {"customer_note": "{{"}))
    assert "Template error: unexpected &#39;}&#39; (line 1)" in page
    assert stub.observed("invoice.preview")["worker_status"] == "error"
    stub.overrides["invoice.preview"] = (504, {"ok": False, "timeout": True, "error": "The request took too long to process."})
    assert "The request took too long to process." in b.text(b.post("/invoices/INV-2026-0142/preview", {"customer_note": "x"}))
    assert stub.observed("invoice.preview")["worker_status"] == "timeout"
    stub.overrides["invoice.preview"] = lambda p: OSError("connection refused")
    assert "temporarily unavailable" in b.text(b.post("/invoices/INV-2026-0142/preview", {"customer_note": "x"}))


def test_invoice_note_saved(login, stub, restore_all):
    b = login("marcus.lindqvist")
    b.get("/invoices/INV-2026-0142")
    b.post("/invoices/INV-2026-0142/note", {"customer_note": "Updated note"})
    assert "Updated note" in b.text(b.get("/invoices/INV-2026-0142"))


# ---------------------------------------------------------------- templates and campaigns
def test_email_template_preview(login, stub):
    b = login("tom.becker")
    b.get("/templates/1")
    resp = b.post("/templates/preview", {"template_id": "1", "subject": "Invoice {invoice.number}",
                                         "body": "Dear {customer.first_name}", "sample_customer": "2"})
    assert resp.status_code == 200
    call = stub.last("email.preview")["params"]
    assert set(call["sample"]) == {"customer", "invoice", "sender"}
    assert call["sample"]["customer"]["company"] == "Brightwater Foods"
    _obs_ok(stub, "email.preview", "render-mail", {"subject": "Invoice {invoice.number}", "body": "Dear {customer.first_name}"})
    assert 'class="preview-subject"' in b.text(resp)


def test_campaign_preview(login, stub):
    b = login("elena.rossi")
    b.get("/templates/campaigns/1")
    resp = b.post("/templates/campaigns/1/preview", {"subject": "Hi {{ contact.first_name }}", "body": "<p>Offer</p>"})
    assert resp.status_code == 200
    sample = stub.last("campaign.preview")["params"]["sample"]
    assert sample["offer"]["code"] == "SPRING15" and sample["contact"]["first_name"]
    _obs_ok(stub, "campaign.preview", "render-campaigns", {"subject": "Hi {{ contact.first_name }}", "body": "<p>Offer</p>"})


def test_document_layout_preview(login, stub):
    b = login("tom.becker")
    b.get("/admin/templates/1")
    resp = b.post("/admin/templates/1/preview", {"source": "<h1>${customer.name}</h1>", "sample_customer": "5"})
    assert resp.status_code == 200
    sample = stub.last("layout.preview")["params"]["sample"]
    assert sample["customer"]["name"] == "Eastgate Retail Group" and sample["contract"]["term_months"] == 24
    _obs_ok(stub, "layout.preview", "render-contracts", {"source": "<h1>${customer.name}</h1>"})
    assert "Agreement" in iframe_html(b.text(resp))


# ---------------------------------------------------------------- reports
def test_report_layout_preview(login, stub):
    b = login("leo.martins")
    b.get("/reports/layouts/1")
    resp = b.post("/reports/layouts/1/preview", {"header_template": "<h1>{{ report.title }}</h1>", "footer_template": "x"})
    assert resp.status_code == 200
    assert stub.last("report_layout.preview")["params"]["report"]["dataset"] == "invoices"
    _obs_ok(stub, "report_layout.preview", "render-reports", {"header_template": "<h1>{{ report.title }}</h1>",
                                                              "footer_template": "x"})


def test_report_generate_with_formulas(login, stub):
    b = login("leo.martins")
    b.get("/reports/generate?report=2")
    resp = b.post("/reports/generate", {"report": "2", "layout_id": "1", "status": "open",
                                        "columns[0][label]": "Gross", "columns[0][formula]": "{amount} * 1.18",
                                        "columns[1][label]": "", "columns[1][formula]": ""})
    assert resp.status_code == 200
    params = stub.last("report.compute")["params"]
    assert params["columns"] == [{"label": "Gross", "formula": "{amount} * 1.18"}]
    assert params["rows"] and set(params["rows"][0]) >= {"invoice_number", "amount", "paid", "balance", "days_overdue"}
    _obs_ok(stub, "report.compute", "calc-reports", {"columns[0][label]": "Gross", "columns[0][formula]": "{amount} * 1.18"})
    text = b.text(resp)
    assert text.count('<td class="calc">calc</td>') == len(params["rows"])
    stub.overrides["report.compute"] = (422, {"ok": False, "error": "Column 'Gross': syntax error, unexpected end of file"})
    resp = b.post("/reports/generate", {"report": "2", "layout_id": "1", "status": "open", "columns[0][label]": "Gross",
                                        "columns[0][formula]": "{amount} *"})
    assert resp.status_code == 422 and "syntax error" in b.text(resp)


# ---------------------------------------------------------------- workflows
def test_notification_test_outcomes(login, stub, restore_all):
    b = login("priya.raman")
    b.get("/workflows/1/notifications/1")
    data = {"subject": "Approval needed", "body": "Hello {{ approver.full_name }}", "recipients": "a@kestrelridge.example\nb@kestrelridge.example",
            "sample_request": "3"}
    text = b.text(b.post("/workflows/1/notifications/1/test", data))
    assert "Test notification sent to 2 recipients." in text
    params = stub.last("notification.test")["params"]
    assert params["recipients"] == ["a@kestrelridge.example", "b@kestrelridge.example"]
    assert set(params["sample"]) == {"request", "approver", "workflow"} and "tenant" not in params["sample"]
    o = _obs_ok(stub, "notification.test", "render-notify", {"subject": "Approval needed", "body": "Hello {{ approver.full_name }}"})
    assert "Hello" not in o["output_text"]
    stub.overrides["notification.test"] = (200, {"ok": True, "result": {"status": "skipped", "recipient_count": 0}})
    assert "Skipped: the rendered message is empty" in b.text(b.post("/workflows/1/notifications/1/test", data))
    stub.overrides["notification.test"] = (422, {"ok": False, "error": "Template error: 'secret' is undefined"})
    text = b.text(b.post("/workflows/1/notifications/1/test", data))
    assert "The template could not be rendered." in text and "undefined" not in text
    rows = db.query("SELECT status FROM notification_deliveries WHERE kind = 'test' AND triggered_by IS NOT NULL "
                    "ORDER BY id DESC LIMIT 3")
    assert [r["status"] for r in rows] == ["failed", "skipped", "sent"]


def test_routing_rule_test(login, stub):
    b = login("priya.raman")
    b.get("/workflows/rules?rule=1")
    resp = b.post("/workflows/rules/test", {"rule_id": "1", "condition": "amount > 25000 and department == 'Finance'",
                                            "amount": "27500", "department": "Finance", "cost_center": "FIN-100",
                                            "vendor": "Greyfriars Software", "category": "Software"})
    text = b.text(resp)
    assert "Condition returned: true" in text and "route to CFO" in text
    req = stub.last("routing.test")["params"]["request"]
    assert req["costCenter"] == "FIN-100" and req["amount"] == 27500.0
    _obs_ok(stub, "routing.test", "rules-approvals", {"condition": "amount > 25000 and department == 'Finance'"})


def test_validation_rule_test(login, stub):
    b = login("priya.raman")
    b.get("/workflows/forms/2?field=12")
    stub.overrides["validation.test"] = (200, {"ok": True, "result": {"value": "GB-check"}})
    resp = b.post("/workflows/forms/2/fields/12/test", {"validation_rule": "value.length === 22", "value": "GB29NWBK60161331926819",
                                                        "country": "GB"})
    assert 'Rule returned: &#34;GB-check&#34;' in b.text(resp) or "Rule returned: &quot;GB-check&quot;" in b.text(resp)
    params = stub.last("validation.test")["params"]
    assert params["record"]["country"] == "GB" and params["value"] == "GB29NWBK60161331926819"
    _obs_ok(stub, "validation.test", "rules-forms", {"validation_rule": "value.length === 22", "value": "GB29NWBK60161331926819"})


def test_pricing_rule_test(login, stub):
    b = login("marcus.lindqvist")
    b.get("/pricing/rules/1")
    text = b.text(b.post("/pricing/rules/1/test", {"formula": "subtotal * 0.05", "subtotal": "12500", "quantity": "60",
                                                   "segment": "Gold", "region": "North", "years": "4"}))
    assert "Discount: £625.00" in text
    quote = stub.last("pricing.test")["params"]["quote"]
    assert quote == {"subtotal": 12500.0, "quantity": 60, "customer": {"segment": "Gold", "region": "North", "years": 4}}
    stub.overrides["pricing.test"] = (200, {"ok": True, "result": {"value": "'abc'", "numeric": False}})
    assert "Rule returned a non-numeric value: &#39;abc&#39;" in b.text(b.post("/pricing/rules/1/test", {"formula": "x"}))
    _obs_ok(stub, "pricing.test", "rules-pricing", {"formula": "x"})


def test_support_macro_preview_and_insert(login, stub):
    b = login("aisha.khan")
    b.get("/support/macros/1")
    resp = b.post("/support/macros/1/preview", {"body": "Hi {{ ticket.contact_first_name }}"})
    assert 'id="macro-output"' in b.text(resp)
    sample = stub.last("macro.preview")["params"]["sample"]
    assert set(sample["ticket"]) == {"number", "subject", "status", "priority", "customer_name", "contact_first_name"}
    _obs_ok(stub, "macro.preview", "render-support", {"body": "Hi {{ ticket.contact_first_name }}"})
    b.get("/support/tickets/1")
    text = b.text(b.post("/support/tickets/1/macro", {"macro_id": "1", "reply": ""}))
    assert "Thanks for getting in touch." in text


# ---------------------------------------------------------------- documents (asynchronous export)
def test_document_export_queue(app, login, stub, restore_all):
    b = login("aisha.khan")
    b.get("/documents/1")
    resp = b.post("/documents/1/export", {"title": "Cover letter", "body": "Dear ${customer.contact_name}", "layout_id": "4"})
    assert resp.status_code == 302
    with app.app_context():
        assert jobs.process_export() is True
        assert jobs.process_export() is False
    params = stub.last("document.export")
    assert params["context"]["trigger"] == "queue" and params["params"]["body"] == "Dear ${customer.contact_name}"
    o = _obs_ok(stub, "document.export", "render-docs", {"title": "Cover letter", "body": "Dear ${customer.contact_name}"})
    assert o["trigger"] == "queue"
    row = db.query("SELECT * FROM document_exports ORDER BY id DESC LIMIT 1", one=True)
    assert row["status"] == "delivered" and row["size_bytes"] == 18432 and row["started_at"] and row["completed_at"]
    page = b.text(b.get("/documents/exports"))
    assert f'data-export-id="{row["id"]}"' in page and "18.0 KB" in page
    assert "Dear" not in re.sub(r"<textarea.*?</textarea>", "", page, flags=re.S)


def test_document_export_failure_is_generic(app, login, stub, restore_all):
    b = login("aisha.khan")
    b.get("/documents/2")
    b.post("/documents/2/export", {"title": "Doc", "body": "${broken", "layout_id": "4"})
    stub.overrides["document.export"] = (422, {"ok": False, "error": "Template error: Syntax error in template at line 1"})
    with app.app_context():
        jobs.process_export()
    row = db.query("SELECT * FROM document_exports ORDER BY id DESC LIMIT 1", one=True)
    assert row["status"] == "failed" and row["error"] == "The document could not be produced."


# ---------------------------------------------------------------- automation (multi-stage)
def test_automation_lifecycle_and_triggered_run(app, login, stub, restore_all):
    script = "log(`Paid ${record.invoice_number}`);\nactions.tag('paid-in-full');"
    priya = login("priya.raman")
    priya.get("/admin/automation/new")
    resp = priya.post("/admin/automation", {"name": "Record receipts", "trigger_event": "invoice.paid", "script": script})
    assert resp.status_code == 302
    auto_id = int(resp.headers["Location"].rstrip("/").rsplit("/", 1)[-1])
    priya.get(f"/admin/automation/{auto_id}")
    assert "Script is valid." in priya.text(priya.post(f"/admin/automation/{auto_id}/validate", {"script": script}))
    _obs_ok(stub, "automation.lint", "automation-runner", {"script": script})
    priya.post(f"/admin/automation/{auto_id}/request-activation")
    assert db.scalar("SELECT status FROM automations WHERE id = %s", (auto_id,)) == "pending_approval"
    assert priya.client.post(f"/admin/automation/{auto_id}/approve", data={"csrf_token": priya.token}).status_code == 403
    dana = login("dana.okafor")
    dana.get(f"/admin/automation/{auto_id}")
    dana.post(f"/admin/automation/{auto_id}/approve")
    assert db.scalar("SELECT status FROM automations WHERE id = %s", (auto_id,)) == "active"
    marcus = login("marcus.lindqvist")
    page = marcus.text(marcus.get("/invoices/INV-2026-0157"))
    balance = re.search(r'name="amount" value="([0-9.]+)"', page).group(1)
    resp = marcus.post("/invoices/INV-2026-0157/payments", {"amount": balance, "method": "BACS", "reference": "REM-1"})
    assert resp.status_code == 302
    assert db.scalar("SELECT status FROM invoices WHERE invoice_number = 'INV-2026-0157'") == "paid"
    queued = db.query("SELECT * FROM automation_runs WHERE status = 'queued' ORDER BY id")
    assert auto_id in [r["automation_id"] for r in queued]
    with app.app_context():
        while jobs.process_automation_run():
            pass
    run = db.query("SELECT * FROM automation_runs WHERE automation_id = %s", (auto_id,), one=True)
    assert run["status"] == "succeeded" and "Payment received" in run["log"] and "action: tag paid-in-full" in run["log"]
    call = [b for o, b in stub.calls if o == "automation.run" and b["params"]["script"] == script][-1]
    assert call["context"]["trigger"] == "event" and call["params"]["record"]["invoice_number"] == "INV-2026-0157"
    assert call["context"]["actor"] == "priya.raman"
    o = [x for x in stub.observations if x["operation"] == "automation.run" and x["inputs"]["script"] == script][-1]
    assert o["trigger"] == "event" and "Payment received" in o["output_text"]
    log_page = priya.text(priya.get(f"/admin/automation/{auto_id}/runs/{run['id']}"))
    assert 'id="run-log"' in log_page and "Payment received" in log_page


def test_editing_active_automation_needs_reapproval(login, stub, restore_all):
    priya = login("priya.raman")
    priya.get("/admin/automation/1")
    priya.post("/admin/automation/1", {"script": "actions.tag('x');"})
    assert db.scalar("SELECT status FROM automations WHERE id = 1") == "draft"


def test_purchase_request_validates_and_routes(login, stub, restore_all):
    b = login("marcus.lindqvist")
    b.get("/approvals/new")
    resp = b.post("/approvals/new", {"description": "Laptops for new starters", "amount": "4200", "department": "IT",
                                     "cost_center": "IT-710", "category": "IT Hardware", "vendor": "Northpoint IT Services",
                                     "needed_by": "", "requester_email": "marcus.lindqvist@kestrelridge.example"})
    assert resp.status_code == 302
    req = db.query("SELECT * FROM purchase_requests ORDER BY id DESC LIMIT 1", one=True)
    assert req["routed_to"] == "CFO" and req["status"] == "pending"
    assert any(o == "validation.test" for o, _ in stub.calls) and any(o == "routing.test" for o, _ in stub.calls)
