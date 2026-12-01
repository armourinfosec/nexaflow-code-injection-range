"""Sign-in, registration, sessions and CSRF."""
from __future__ import annotations

from conftest import PASSWORD, Browser


def test_lab_accounts_sign_in(login):
    for user in ("dana.okafor", "marcus.lindqvist", "tom.becker", "leo.martins", "priya.raman", "aisha.khan", "elena.rossi"):
        b = login(user)
        assert b.text(b.get("/dashboard")).count("Sign out") == 1


def test_wrong_password_is_rejected(app):
    b = Browser(app.test_client())
    b.get("/login")
    resp = b.post("/login", {"username": "marcus.lindqvist", "password": "wrong-password"})
    assert resp.status_code == 401
    assert "incorrect" in b.text(resp)


def test_unpublished_staff_cannot_sign_in(app):
    b = Browser(app.test_client())
    b.get("/login")
    assert b.post("/login", {"username": "helen.carter", "password": PASSWORD}).status_code == 401


def test_session_cookie_flags(app):
    b = Browser(app.test_client())
    b.get("/login")
    resp = b.post("/login", {"username": "marcus.lindqvist", "password": PASSWORD})
    cookie = resp.headers.get("Set-Cookie", "")
    assert "HttpOnly" in cookie and "SameSite=Lax" in cookie


def test_pages_need_login(app):
    resp = app.test_client().get("/invoices")
    assert resp.status_code == 302 and "/login" in resp.headers["Location"]


def test_csrf_is_enforced(login):
    b = login("marcus.lindqvist")
    resp = b.client.post("/invoices/INV-2026-0142/note", data={"customer_note": "changed"})
    assert resp.status_code == 303
    page = b.text(b.get("/invoices/INV-2026-0142"))
    assert "changed" not in page


def test_registration_creates_requester(app, restore_all):
    b = Browser(app.test_client())
    b.get("/register")
    resp = b.post("/register", {"full_name": "Jamie Rowe", "email": "jamie.rowe@kestrelridge.example",
                                "username": "jamie.rowe", "department": "Warehouse", "password": "long-enough-pw"})
    assert resp.status_code == 302
    assert b.get("/approvals/new").status_code == 200
    assert b.get("/invoices").status_code == 403
    again = Browser(app.test_client())
    again.get("/register")
    dup = again.post("/register", {"full_name": "Jamie Rowe", "email": "jamie.rowe@kestrelridge.example",
                                   "username": "jamie.rowe", "department": "Warehouse", "password": "long-enough-pw"})
    assert dup.status_code == 400


def test_registration_password_policy(app):
    b = Browser(app.test_client())
    b.get("/register")
    resp = b.post("/register", {"full_name": "Short Pw", "email": "short@kestrelridge.example", "username": "short.pw",
                                "department": "IT", "password": "short"})
    assert resp.status_code == 400
