"""Small helpers shared by the page views."""
from __future__ import annotations

import math

from flask import abort, current_app, request

from .. import db


def page_arg() -> int:
    try:
        return max(int(request.args.get("page", 1)), 1)
    except ValueError:
        return 1


def paginate(count_sql: str, rows_sql: str, params: tuple | list = ()) -> tuple[list, int, int, int]:
    size = current_app.config["PAGE_SIZE"]
    total = db.scalar(count_sql, params) or 0
    pages = max(math.ceil(total / size), 1)
    page = min(page_arg(), pages)
    rows = db.query(rows_sql + " LIMIT %s OFFSET %s", (*params, size, (page - 1) * size))
    return rows, page, pages, total


def get_or_404(sql: str, params) -> dict:
    row = db.query(sql, params, one=True)
    if row is None:
        abort(404)
    return row


def form_text(name: str, limit: int = 20000) -> str:
    value = request.form.get(name, "")
    return value.replace("\r\n", "\n")[:limit]
