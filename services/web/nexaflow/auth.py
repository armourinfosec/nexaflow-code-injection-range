"""Sessions, permissions and CSRF protection."""
from __future__ import annotations

import functools
import hmac
import secrets

from flask import abort, flash, g, redirect, request, session, url_for

from . import db


def load_user() -> None:
    g.user = None
    g.perms = frozenset()
    uid = session.get("uid")
    if uid is None:
        return
    row = db.query("SELECT * FROM users WHERE id = %s", (uid,), one=True)
    if row is None or row["status"] != "active":
        session.clear()
        return
    g.user = row
    g.perms = frozenset(r["permission"] for r in db.query(
        "SELECT permission FROM role_permissions WHERE role = %s", (row["role"],)))


def can(permission: str) -> bool:
    return permission in g.get("perms", frozenset())


def login_required(view):
    @functools.wraps(view)
    def wrapped(*args, **kwargs):
        if g.get("user") is None:
            return redirect(url_for("auth.login", next=request.full_path.rstrip("?")))
        return view(*args, **kwargs)

    return wrapped


def permission_required(permission: str):
    def decorator(view):
        @functools.wraps(view)
        def wrapped(*args, **kwargs):
            if g.get("user") is None:
                return redirect(url_for("auth.login", next=request.full_path.rstrip("?")))
            if not can(permission):
                abort(403)
            return view(*args, **kwargs)

        return wrapped

    return decorator


def csrf_token() -> str:
    token = session.get("csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["csrf_token"] = token
    return token


def check_csrf():
    if request.method not in ("POST", "PUT", "PATCH", "DELETE"):
        return None
    sent = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token") or ""
    expected = session.get("csrf_token") or ""
    if not expected or not hmac.compare_digest(sent, expected):
        flash("Your session expired or the form was already submitted. Please try again.", "error")
        target = request.referrer if request.referrer and request.referrer.startswith(request.host_url) else None
        return redirect(target or url_for("main.dashboard")), 303
    return None


def safe_next(target: str | None) -> str:
    if target and target.startswith("/") and not target.startswith("//") and "\\" not in target:
        return target
    return url_for("main.dashboard")


def set_lab_passwords(app) -> None:
    """Give the published accounts the password from LAB_ACCOUNT_PASSWORD (idempotent)."""
    from werkzeug.security import check_password_hash, generate_password_hash

    from .config import LAB_ACCOUNTS

    password = app.config["LAB_ACCOUNT_PASSWORD"]
    rows = db.query("SELECT id, username, password_hash FROM users WHERE username = ANY(%s)", (list(LAB_ACCOUNTS),))
    for row in rows:
        if not check_password_hash(row["password_hash"], password):
            db.execute("UPDATE users SET password_hash = %s WHERE id = %s",
                       (generate_password_hash(password, method="scrypt"), row["id"]))
