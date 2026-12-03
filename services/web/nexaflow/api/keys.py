"""API keys: one per account, derived from the account name with the application's secret key.

A key is `nfk_` followed by the first 32 hex characters of HMAC-SHA256(secret key, username). Nothing is
stored: the key is recomputed when the account page shows it and when a request presents it.
"""
from __future__ import annotations

import hashlib
import hmac

from flask import current_app

from .. import db

PREFIX = "nfk_"


def api_key(username: str, secret: str | None = None) -> str:
    secret = secret if secret is not None else current_app.config["SECRET_KEY"]
    digest = hmac.new(str(secret).encode(), username.encode(), hashlib.sha256).hexdigest()
    return PREFIX + digest[:32]


def user_for_key(key: str) -> dict | None:
    """The active account whose key this is, with its permissions, or None."""
    if not key or not key.startswith(PREFIX) or len(key) != len(PREFIX) + 32:
        return None
    secret = current_app.config["SECRET_KEY"]
    match = None
    for row in db.query("SELECT id, username FROM users WHERE status = 'active'"):
        if hmac.compare_digest(api_key(row["username"], secret), key):
            match = row
    if match is None:
        return None
    user = db.query("SELECT * FROM users WHERE id = %s", (match["id"],), one=True)
    if user is None:
        return None
    perms = frozenset(r["permission"] for r in db.query(
        "SELECT permission FROM role_permissions WHERE role = %s", (user["role"],)))
    return {**user, "perms": perms}
