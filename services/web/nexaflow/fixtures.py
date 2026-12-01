"""Restore NexaFlow data sets from the read-only `pristine` snapshot taken when the database was created."""
from __future__ import annotations

from psycopg import sql

# data set -> whole tables to restore, and columns to restore on tables that are otherwise kept
DATASETS: dict[str, dict] = {
    "invoice_notes": {"tables": [], "columns": {"invoices": ["customer_note"]}},
    "email_templates": {"tables": ["email_templates"]},
    "report_layouts": {"tables": ["report_layouts"]},
    "notifications": {"tables": ["notification_templates", "notification_deliveries"]},
    "customer_documents": {"tables": ["customer_documents", "document_exports"]},
    "document_layouts": {"tables": ["document_layouts"]},
    "campaigns": {"tables": ["campaigns"]},
    "support_macros": {"tables": ["support_macros"]},
    "pricing_rules": {"tables": ["pricing_rules"]},
    "intake_forms": {"tables": ["intake_forms", "form_fields"]},
    "report_definitions": {"tables": ["report_definitions", "report_runs"]},
    "approval_rules": {"tables": ["approval_rules"]},
    "automations": {"tables": ["automations", "automation_runs", "payments"],
                    "columns": {"invoices": ["status", "updated_at"]}},
}


class UnknownDataset(ValueError):
    pass


def _columns(conn, table: str) -> list[str]:
    rows = conn.execute("SELECT column_name FROM information_schema.columns WHERE table_schema = 'public' "
                        "AND table_name = %s ORDER BY ordinal_position", (table,)).fetchall()
    return [r["column_name"] for r in rows]


def _all_tables(conn) -> list[str]:
    rows = conn.execute("SELECT table_name FROM information_schema.tables WHERE table_schema = 'public' "
                        "AND table_type = 'BASE TABLE' ORDER BY table_name").fetchall()
    return [r["table_name"] for r in rows]


def _resync(conn, table: str, cols: list[str]) -> None:
    if "id" not in cols:
        return
    conn.execute(sql.SQL("SELECT setval(pg_get_serial_sequence({t}, 'id'), GREATEST(COALESCE(MAX(id), 0), 1)) "
                         "FROM {tbl}").format(t=sql.Literal(f"public.{table}"), tbl=sql.Identifier("public", table)))


def _restore_table(conn, table: str) -> None:
    cols = _columns(conn, table)
    ident = sql.Identifier("public", table)
    pristine = sql.Identifier("pristine", table)
    col_list = sql.SQL(", ").join(sql.Identifier(c) for c in cols)
    if "id" in cols:
        conn.execute(sql.SQL("DELETE FROM {t} WHERE id NOT IN (SELECT id FROM {p})").format(t=ident, p=pristine))
        updates = sql.SQL(", ").join(sql.SQL("{c} = EXCLUDED.{c}").format(c=sql.Identifier(c)) for c in cols if c != "id")
        conn.execute(sql.SQL("INSERT INTO {t} ({cols}) OVERRIDING SYSTEM VALUE SELECT {cols} FROM {p} "
                             "ON CONFLICT (id) DO UPDATE SET {u}").format(t=ident, cols=col_list, p=pristine, u=updates))
        _resync(conn, table, cols)
    else:
        conn.execute(sql.SQL("DELETE FROM {t}").format(t=ident))
        conn.execute(sql.SQL("INSERT INTO {t} ({cols}) SELECT {cols} FROM {p}").format(t=ident, cols=col_list, p=pristine))


def _restore_columns(conn, table: str, columns: list[str]) -> None:
    sets = sql.SQL(", ").join(sql.SQL("{c} = p.{c}").format(c=sql.Identifier(c)) for c in columns)
    conn.execute(sql.SQL("UPDATE {t} AS t SET {s} FROM {p} AS p WHERE p.id = t.id").format(
        t=sql.Identifier("public", table), s=sets, p=sql.Identifier("pristine", table)))


def _clean_orphans(conn, restored: set[str]) -> None:
    """Rows outside the restored set that point at rows which no longer exist."""
    rows = conn.execute(
        "SELECT cl.relname AS child, a.attname AS col, pl.relname AS parent, c.confdeltype AS action "
        "FROM pg_constraint c "
        "JOIN pg_class cl ON cl.oid = c.conrelid JOIN pg_class pl ON pl.oid = c.confrelid "
        "JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = c.conkey[1] "
        "WHERE c.contype = 'f' AND c.connamespace = 'public'::regnamespace").fetchall()
    for r in rows:
        if r["parent"] not in restored or r["child"] in restored:
            continue
        child, col, parent = (sql.Identifier("public", r["child"]), sql.Identifier(r["col"]),
                              sql.Identifier("public", r["parent"]))
        missing = sql.SQL("{c} IS NOT NULL AND NOT EXISTS (SELECT 1 FROM {p} WHERE {p}.id = {t}.{c})").format(
            c=col, p=parent, t=child)
        if r["action"] == "n":
            conn.execute(sql.SQL("UPDATE {t} SET {c} = NULL WHERE ").format(t=child, c=col) + missing)
        else:
            conn.execute(sql.SQL("DELETE FROM {t} WHERE ").format(t=child) + missing)


def restore(conn, datasets) -> list[str]:
    """Restore `datasets` (a list of names, or "all") inside the caller's transaction."""
    conn.execute("SET CONSTRAINTS ALL DEFERRED")
    if datasets == "all":
        tables = _all_tables(conn)
        conn.execute(sql.SQL("TRUNCATE {} RESTART IDENTITY").format(
            sql.SQL(", ").join(sql.Identifier("public", t) for t in tables)))
        for table in tables:
            cols = _columns(conn, table)
            col_list = sql.SQL(", ").join(sql.Identifier(c) for c in cols)
            override = sql.SQL(" OVERRIDING SYSTEM VALUE") if "id" in cols else sql.SQL("")
            conn.execute(sql.SQL("INSERT INTO {t} ({cols}){o} SELECT {cols} FROM {p}").format(
                t=sql.Identifier("public", table), cols=col_list, o=override, p=sql.Identifier("pristine", table)))
            _resync(conn, table, cols)
        return ["all"]
    names = list(datasets)
    unknown = [n for n in names if n not in DATASETS]
    if unknown:
        raise UnknownDataset(", ".join(unknown))
    restored: set[str] = set()
    for name in names:
        spec = DATASETS[name]
        for table in spec.get("tables", []):
            _restore_table(conn, table)
            restored.add(table)
        for table, columns in spec.get("columns", {}).items():
            _restore_columns(conn, table, columns)
    _clean_orphans(conn, restored)
    return names
