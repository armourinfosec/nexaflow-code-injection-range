"""NexaFlow behaves like a normal product: sign-in, registration, roles, CSRF, and the internal API is hidden."""
from __future__ import annotations

import secrets

import pytest
import requests

from conftest import ACCOUNTS, APP, TIMEOUT, App, csrf


@pytest.mark.parametrize("user", ACCOUNTS)
def test_published_accounts_sign_in(user):
    app = App(user)
    page = app.get("/dashboard")
    assert page.status_code == 200 and "Sign out" in page.text


def test_wrong_password_is_refused():
    s = requests.Session()
    page = s.get(f"{APP}/login", timeout=TIMEOUT).text
    r = s.post(f"{APP}/login", data={"username": "marcus.lindqvist", "password": "not-the-password",
                                     "csrf_token": csrf(page)}, timeout=TIMEOUT, allow_redirects=False)
    assert r.status_code not in (302, 303)
    assert s.get(f"{APP}/dashboard", timeout=TIMEOUT, allow_redirects=False).status_code in (302, 303)


def test_registration_creates_a_requester_without_admin_access():
    s = requests.Session()
    page = s.get(f"{APP}/register", timeout=TIMEOUT).text
    name = "qa." + secrets.token_hex(3)
    r = s.post(f"{APP}/register", data={"full_name": "Quinn Archer", "email": f"{name}@kestrelridge.example",
                                        "username": name, "password": "Winter-Pallets-2026", "department": "Finance",
                                        "csrf_token": csrf(page)}, timeout=TIMEOUT, allow_redirects=False)
    assert r.status_code in (302, 303)
    assert s.get(f"{APP}/dashboard", timeout=TIMEOUT).status_code == 200
    assert s.get(f"{APP}/admin/automation", timeout=TIMEOUT).status_code == 403
    assert s.get(f"{APP}/admin/users", timeout=TIMEOUT).status_code == 403


def test_forms_require_csrf():
    app = App("marcus.lindqvist")
    r = app.s.post(f"{APP}/invoices/INV-2026-0142/preview", data={"customer_note": "{{7*7}}"}, timeout=TIMEOUT,
                   allow_redirects=False)
    assert r.status_code == 303, r.status_code          # rejected and sent back, nothing rendered
    assert "doc-frame" not in r.text


def test_internal_api_is_not_reachable_through_the_gateway():
    for path in ("/internal/fixtures/restore", "/internal/"):
        assert requests.post(f"{APP}{path}", json={"datasets": "all"}, timeout=TIMEOUT).status_code == 404
    # the validator and the workers are not proxied either
    assert requests.get(f"{APP}/v1/labs", timeout=TIMEOUT).status_code in (302, 404)
