"""Every page renders for the roles that use it, is refused for the others, and reads like a real product."""
from __future__ import annotations

import re

import pytest

PAGES = {
    "dana.okafor": ["/dashboard", "/analytics", "/customers", "/customers/1?tab=invoices", "/invoices", "/pricing/rules",
                    "/documents", "/templates", "/templates/campaigns", "/workflows", "/approvals", "/support/tickets",
                    "/reports", "/admin/templates", "/admin/automation", "/admin/users", "/admin/audit",
                    "/admin/settings", "/admin/automation/1/runs/1", "/search?q=Alder", "/account", "/developers"],
    "marcus.lindqvist": ["/dashboard", "/analytics", "/customers", "/customers/1", "/customers/1?tab=contacts",
                         "/customers/1?tab=documents", "/customers/1?tab=tickets", "/invoices", "/invoices?status=overdue",
                         "/invoices/INV-2026-0142", "/invoices/new", "/pricing/rules", "/pricing/rules/1",
                         "/pricing/rules/new", "/documents", "/documents/1", "/documents/exports", "/reports",
                         "/reports/generate", "/reports/generate?report=3", "/approvals", "/approvals?view=decided",
                         "/approvals/1", "/approvals/new", "/workflows", "/workflows/1", "/workflows/rules",
                         "/search?q=INV-2026-01"],
    "tom.becker": ["/templates", "/templates/1", "/templates/campaigns", "/templates/campaigns/1", "/admin/templates",
                   "/admin/templates/1", "/approvals", "/account", "/developers"],
    "leo.martins": ["/reports", "/reports/generate", "/reports/layouts/1", "/reports/runs/1", "/analytics", "/invoices",
                    "/customers"],
    "priya.raman": ["/workflows", "/workflows/1", "/workflows/1/notifications/1", "/workflows/rules",
                    "/workflows/rules?rule=3", "/workflows/forms/1", "/workflows/forms/2?field=12", "/admin/automation",
                    "/admin/automation/1", "/admin/automation/new", "/approvals", "/customers"],
    "aisha.khan": ["/support/tickets", "/support/tickets?status=open", "/support/tickets/1", "/support/macros",
                   "/support/macros/1", "/documents", "/documents/1", "/documents/exports", "/customers/3"],
    "elena.rossi": ["/templates", "/templates/1", "/templates/campaigns", "/templates/campaigns/1", "/customers"],
}
FORBIDDEN = {
    "marcus.lindqvist": ["/admin/automation", "/support/tickets", "/templates", "/admin/templates", "/admin/users"],
    "tom.becker": ["/invoices", "/admin/automation", "/reports", "/workflows"],
    "leo.martins": ["/workflows", "/admin/templates", "/pricing/rules", "/support/macros"],
    "priya.raman": ["/invoices", "/reports", "/templates", "/admin/templates", "/admin/audit"],
    "aisha.khan": ["/pricing/rules", "/invoices/new", "/admin/automation", "/workflows/rules"],
    "elena.rossi": ["/admin/templates", "/invoices", "/support/tickets"],
}
TRAINING_WORDS = re.compile(r"\blabs?\b|training|vulnerab|inject|\bSSTI\b|\bhints?\b|armour|academy|jinja|\btwig\b|"
                            r"freemarker|django|\bspel\b|exploit|sandbox escape|payload|\bctf\b", re.I)


@pytest.mark.parametrize("user", sorted(PAGES))
def test_pages_render(login, user):
    b = login(user)
    for path in PAGES[user]:
        resp = b.get(path)
        assert resp.status_code == 200, (user, path, resp.status_code)
        text = b.text(resp)
        hit = TRAINING_WORDS.search(re.sub(r'<script[^>]*src="[^"]*"></script>', "", text))
        assert hit is None, (path, text[max(hit.start() - 80, 0):hit.end() + 80] if hit else "")


@pytest.mark.parametrize("user", sorted(FORBIDDEN))
def test_pages_forbidden(login, user):
    b = login(user)
    for path in FORBIDDEN[user]:
        assert b.get(path).status_code == 403, (user, path)


def test_login_and_error_pages_are_neutral(app):
    client = app.test_client()
    for path in ("/login", "/register", "/does-not-exist"):
        text = client.get(path).get_data(as_text=True)
        assert TRAINING_WORDS.search(text) is None, path


def test_security_headers(login):
    b = login("marcus.lindqvist")
    resp = b.get("/dashboard")
    assert "script-src 'self'" in resp.headers["Content-Security-Policy"]
    assert resp.headers["X-Content-Type-Options"] == "nosniff"


def test_unknown_records_404(login):
    b = login("dana.okafor")
    for path in ("/invoices/INV-2099-9999", "/customers/9999", "/admin/templates/999", "/support/macros/999"):
        assert b.get(path).status_code == 404, path
