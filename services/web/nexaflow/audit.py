"""Audit trail: every create, update, preview, test, export and approval is recorded."""
from __future__ import annotations

from flask import g, has_request_context, request

from . import db


def record(action: str, entity_type: str, entity_id=None, detail: dict | None = None, *, actor: dict | None = None,
           conn=None) -> None:
    user = actor
    if user is None and has_request_context():
        user = g.get("user")
    ip = None
    if has_request_context():
        ip = (request.headers.get("X-Forwarded-For", "").split(",")[0].strip() or request.remote_addr)
    sql = ("INSERT INTO audit_log (actor_id, actor_name, action, entity_type, entity_id, ip, detail) "
           "VALUES (%s, %s, %s, %s, %s, %s, %s)")
    params = (user["id"] if user else None, user["full_name"] if user else "System", action, entity_type,
              None if entity_id is None else str(entity_id), ip, db.jsonb(detail or {}))
    if conn is not None:
        conn.execute(sql, params)
    else:
        db.execute(sql, params)
