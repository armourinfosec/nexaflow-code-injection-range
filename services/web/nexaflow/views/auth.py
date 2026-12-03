"""Sign-in, sign-out, self-registration and the account page."""
from __future__ import annotations

import re
from datetime import datetime, timezone

from flask import Blueprint, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from .. import audit, db
from ..api.keys import api_key
from ..auth import login_required, safe_next

bp = Blueprint("auth", __name__)

DEPARTMENTS = ["Operations", "Warehouse", "Fleet", "Facilities", "Finance", "Marketing", "IT", "Customer Success"]
USERNAME_RE = re.compile(r"^[a-z][a-z0-9._-]{2,31}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")


@bp.route("/login", methods=["GET", "POST"])
def login():
    if g.get("user"):
        return redirect(url_for("main.dashboard"))
    nxt = request.args.get("next")
    if request.method == "POST":
        ident = (request.form.get("username") or "").strip().lower()
        password = request.form.get("password") or ""
        user = db.query("SELECT * FROM users WHERE lower(username) = %s OR lower(email) = %s", (ident, ident), one=True)
        if user and user["status"] == "active" and check_password_hash(user["password_hash"], password):
            session.clear()
            session.permanent = True
            session["uid"] = user["id"]
            db.execute("UPDATE users SET last_login_at = now() WHERE id = %s", (user["id"],))
            audit.record("user.login", "user", user["id"], actor=user)
            return redirect(safe_next(nxt))
        return render_template("auth/login.html", error="The username or password is incorrect.", username=ident,
                               next=nxt), 401
    return render_template("auth/login.html", next=nxt)


@bp.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("auth.login"))


@bp.route("/register", methods=["GET", "POST"])
def register():
    form, errors = {}, {}
    if request.method == "POST":
        form = {k: (request.form.get(k) or "").strip() for k in ("full_name", "email", "username", "department")}
        password = request.form.get("password") or ""
        form["username"] = form["username"].lower()
        if len(form["full_name"]) < 3:
            errors["full_name"] = "Enter your full name."
        if not EMAIL_RE.match(form["email"]):
            errors["email"] = "Enter a valid work e-mail address."
        if not USERNAME_RE.match(form["username"]):
            errors["username"] = "Use 3–32 lowercase letters, digits, dots or dashes."
        if len(password) < 10:
            errors["password"] = "Use at least 10 characters."
        if form["department"] not in DEPARTMENTS:
            form["department"] = "Operations"
        if not errors and db.query("SELECT 1 FROM users WHERE lower(username) = %s OR lower(email) = %s",
                                   (form["username"], form["email"].lower()), one=True):
            errors["username"] = "That username or e-mail address is already registered."
        if not errors:
            user = db.execute(
                "INSERT INTO users (org_id, username, email, full_name, title, department, role, password_hash) "
                "VALUES (1, %s, %s, %s, %s, %s, 'requester', %s) RETURNING *",
                (form["username"], form["email"].lower(), form["full_name"], "Team member", form["department"],
                 generate_password_hash(password, method="scrypt")), returning=True)
            audit.record("user.registered", "user", user["id"], actor=user)
            session.clear()
            session.permanent = True
            session["uid"] = user["id"]
            flash("Welcome to NexaFlow. Your account is ready.", "success")
            return redirect(url_for("main.dashboard"))
    return render_template("auth/register.html", form=form, errors=errors, departments=DEPARTMENTS), \
        (400 if errors else 200)


@bp.route("/account", methods=["GET", "POST"])
@login_required
def account():
    if request.method == "POST":
        current = request.form.get("current_password") or ""
        new = request.form.get("new_password") or ""
        if not check_password_hash(g.user["password_hash"], current):
            flash("Your current password is incorrect.", "error")
        elif len(new) < 10:
            flash("Use at least 10 characters for the new password.", "error")
        else:
            db.execute("UPDATE users SET password_hash = %s WHERE id = %s",
                       (generate_password_hash(new, method="scrypt"), g.user["id"]))
            audit.record("user.password_changed", "user", g.user["id"])
            flash("Your password has been changed.", "success")
        return redirect(url_for("auth.account"))
    recent = db.query("SELECT occurred_at, action, entity_type, entity_id FROM audit_log WHERE actor_id = %s "
                      "ORDER BY occurred_at DESC LIMIT 10", (g.user["id"],))
    return render_template("account.html", recent=recent, now=datetime.now(timezone.utc),
                           api_key=api_key(g.user["username"]))
