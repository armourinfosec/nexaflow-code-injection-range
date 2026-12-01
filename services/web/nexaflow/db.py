"""PostgreSQL access: a small connection pool and query helpers (rows are dicts)."""
from __future__ import annotations

import contextlib
import threading

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool

_pool: ConnectionPool | None = None
_lock = threading.Lock()
_dsn: str | None = None


def configure(dsn: str) -> None:
    global _dsn, _pool
    with _lock:
        if _pool is not None and dsn == _dsn:
            return
        if _pool is not None:
            _pool.close()
        _dsn = dsn
        _pool = ConnectionPool(dsn, min_size=1, max_size=12, kwargs={"row_factory": dict_row, "autocommit": False},
                               open=True, timeout=15)


def pool() -> ConnectionPool:
    if _pool is None:
        raise RuntimeError("database not configured")
    return _pool


@contextlib.contextmanager
def transaction():
    """A connection inside one transaction: committed on success, rolled back on error."""
    with pool().connection() as conn:
        with conn.transaction():
            yield conn


def query(sql: str, params=None, *, one: bool = False):
    with pool().connection() as conn:
        rows = conn.execute(sql, params or ()).fetchall()
    if one:
        return rows[0] if rows else None
    return rows


def scalar(sql: str, params=None):
    row = query(sql, params, one=True)
    if row is None:
        return None
    return next(iter(row.values()))


def execute(sql: str, params=None, *, returning: bool = False):
    with pool().connection() as conn:
        cur = conn.execute(sql, params or ())
        if returning:
            return cur.fetchone()
        return cur.rowcount


def setting(key: str, default=None):
    row = query("SELECT value FROM settings WHERE key = %s", (key,), one=True)
    return row["value"] if row else default


def jsonb(value):
    return Jsonb(value)


__all__ = ["configure", "pool", "transaction", "query", "scalar", "execute", "setting", "jsonb", "psycopg"]
