"""Jinja filters and helpers for NexaFlow's own (static, packaged) page templates."""
from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal

from markupsafe import Markup, escape

STATUS_STYLE = {
    "paid": "ok", "delivered": "ok", "active": "ok", "approved": "ok", "sent": "info", "succeeded": "ok",
    "resolved": "ok", "completed": "ok", "published": "ok", "ready": "info", "scheduled": "info", "open": "info",
    "overdue": "bad", "failed": "bad", "rejected": "bad", "void": "muted", "closed": "muted", "draft": "muted",
    "retired": "muted", "paused": "warn", "pending": "warn", "pending_approval": "warn", "queued": "warn",
    "rendering": "warn", "running": "warn", "on_hold": "warn", "skipped": "warn", "suspended": "bad",
    "invited": "warn", "high": "bad", "urgent": "bad", "normal": "info", "low": "muted",
}
STATUS_LABEL = {"pending_approval": "Pending approval", "on_hold": "On hold"}
CURRENCY = {"GBP": "£", "EUR": "€", "USD": "$"}


def money(value, currency: str = "GBP") -> str:
    if value is None or value == "":
        return "–"
    try:
        amount = Decimal(str(value))
    except Exception:
        return str(value)
    sign = "-" if amount < 0 else ""
    return f"{sign}{CURRENCY.get(currency, currency + ' ')}{abs(amount):,.2f}"


def number(value, places: int = 0) -> str:
    if value is None:
        return "–"
    return f"{Decimal(str(value)):,.{places}f}"


def fmt_date(value) -> str:
    if value is None:
        return "–"
    if isinstance(value, datetime):
        value = value.date()
    if isinstance(value, date):
        return value.strftime("%d %b %Y")
    return str(value)


def fmt_datetime(value, seconds: bool = False) -> str:
    if value is None:
        return "–"
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc).strftime("%d %b %Y, %H:%M:%S" if seconds else "%d %b %Y, %H:%M")
    return str(value)


def ago(value) -> str:
    if value is None:
        return "never"
    if isinstance(value, date) and not isinstance(value, datetime):
        value = datetime(value.year, value.month, value.day, tzinfo=timezone.utc)
    delta = datetime.now(timezone.utc) - value
    secs = int(delta.total_seconds())
    if secs < 0:
        secs = -secs
        prefix, suffix = "in ", ""
    else:
        prefix, suffix = "", " ago"
    for unit, size in (("day", 86400), ("hour", 3600), ("minute", 60)):
        if secs >= size:
            n = secs // size
            return f"{prefix}{n} {unit}{'s' if n != 1 else ''}{suffix}"
    return "just now"


def status_pill(value) -> Markup:
    key = str(value or "").lower()
    style = STATUS_STYLE.get(key, "muted")
    label = STATUS_LABEL.get(key, str(value or "").replace("_", " ").capitalize())
    return Markup(f'<span class="pill pill-{style}">{escape(label)}</span>')


def initials(name: str) -> str:
    parts = [p for p in str(name or "").split() if p]
    return "".join(p[0] for p in parts[:2]).upper() or "?"


def filesize(n) -> str:
    if n is None:
        return "–"
    n = int(n)
    if n < 1024:
        return f"{n} B"
    if n < 1024 * 1024:
        return f"{n / 1024:.1f} KB"
    return f"{n / 1048576:.1f} MB"


def register(app) -> None:
    app.jinja_env.filters.update(money=money, number=number, date=fmt_date, datetime=fmt_datetime, ago=ago,
                                 status=status_pill, initials=initials, filesize=filesize)
