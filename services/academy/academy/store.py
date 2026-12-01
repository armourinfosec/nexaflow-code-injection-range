"""Progress tracking (SQLite): lab status, revealed hints and an activity log."""
from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS lab_progress (
    lab_id          TEXT PRIMARY KEY,
    status          TEXT NOT NULL DEFAULT 'not_started',   -- not_started | in_progress | solved
    started_at      TEXT,
    solved_at       TEXT,
    last_reset_at   TEXT,
    resets          INTEGER NOT NULL DEFAULT 0,
    hints_revealed  INTEGER NOT NULL DEFAULT 0,
    solved_evidence TEXT
);
CREATE TABLE IF NOT EXISTS hint_reveals (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    lab_id      TEXT NOT NULL,
    hint_index  INTEGER NOT NULL,
    revealed_at TEXT NOT NULL,
    UNIQUE (lab_id, hint_index)
);
CREATE TABLE IF NOT EXISTS activity (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    ts      TEXT NOT NULL,
    lab_id  TEXT,
    kind    TEXT NOT NULL,
    detail  TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_activity_ts ON activity (ts DESC);
"""


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class ProgressStore:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        with self._connect() as db:
            db.executescript(SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA foreign_keys=ON")
        return db

    # -- reads ---------------------------------------------------------------
    def progress(self, lab_id: str) -> dict:
        with self._connect() as db:
            row = db.execute("SELECT * FROM lab_progress WHERE lab_id = ?", (lab_id,)).fetchone()
        if row is None:
            return {"lab_id": lab_id, "status": "not_started", "started_at": None, "solved_at": None,
                    "last_reset_at": None, "resets": 0, "hints_revealed": 0, "solved_evidence": None}
        data = dict(row)
        if data.get("solved_evidence"):
            try:
                data["solved_evidence"] = json.loads(data["solved_evidence"])
            except ValueError:
                pass
        return data

    def all_progress(self) -> dict[str, dict]:
        with self._connect() as db:
            rows = db.execute("SELECT * FROM lab_progress").fetchall()
        result = {}
        for row in rows:
            data = dict(row)
            if data.get("solved_evidence"):
                try:
                    data["solved_evidence"] = json.loads(data["solved_evidence"])
                except ValueError:
                    pass
            result[data["lab_id"]] = data
        return result

    def activity(self, limit: int = 50, lab_id: str | None = None) -> list[dict]:
        with self._connect() as db:
            if lab_id:
                rows = db.execute("SELECT * FROM activity WHERE lab_id = ? ORDER BY id DESC LIMIT ?",
                                  (lab_id, limit)).fetchall()
            else:
                rows = db.execute("SELECT * FROM activity ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [dict(row) for row in rows]

    # -- writes --------------------------------------------------------------
    def _ensure(self, db: sqlite3.Connection, lab_id: str) -> None:
        db.execute("INSERT OR IGNORE INTO lab_progress (lab_id) VALUES (?)", (lab_id,))

    def log(self, lab_id: str | None, kind: str, detail: str = "") -> None:
        with self._lock, self._connect() as db:
            db.execute("INSERT INTO activity (ts, lab_id, kind, detail) VALUES (?, ?, ?, ?)",
                       (now_iso(), lab_id, kind, detail[:500]))

    def mark_started(self, lab_id: str) -> None:
        with self._lock, self._connect() as db:
            self._ensure(db, lab_id)
            db.execute(
                "UPDATE lab_progress SET status = 'in_progress', started_at = COALESCE(started_at, ?) "
                "WHERE lab_id = ? AND status = 'not_started'", (now_iso(), lab_id))

    def mark_reset(self, lab_id: str) -> None:
        with self._lock, self._connect() as db:
            self._ensure(db, lab_id)
            db.execute(
                "UPDATE lab_progress SET last_reset_at = ?, resets = resets + 1, "
                "started_at = COALESCE(started_at, ?), "
                "status = CASE WHEN status = 'not_started' THEN 'in_progress' ELSE status END "
                "WHERE lab_id = ?", (now_iso(), now_iso(), lab_id))

    def mark_solved(self, lab_id: str, evidence) -> bool:
        """Record completion. Returns True if this call changed the status to solved."""
        with self._lock, self._connect() as db:
            self._ensure(db, lab_id)
            row = db.execute("SELECT status FROM lab_progress WHERE lab_id = ?", (lab_id,)).fetchone()
            if row["status"] == "solved":
                return False
            ts = now_iso()
            db.execute(
                "UPDATE lab_progress SET status = 'solved', solved_at = ?, started_at = COALESCE(started_at, ?), "
                "solved_evidence = ? WHERE lab_id = ?",
                (ts, ts, json.dumps(evidence)[:4000], lab_id))
            db.execute("INSERT INTO activity (ts, lab_id, kind, detail) VALUES (?, ?, 'solved', ?)",
                       (ts, lab_id, "Completion condition met"))
            return True

    def reveal_hint(self, lab_id: str, total_hints: int) -> int:
        """Reveal the next hint; returns how many hints are now revealed."""
        with self._lock, self._connect() as db:
            self._ensure(db, lab_id)
            row = db.execute("SELECT hints_revealed, status FROM lab_progress WHERE lab_id = ?",
                             (lab_id,)).fetchone()
            revealed = row["hints_revealed"]
            if revealed < total_hints:
                ts = now_iso()
                db.execute("INSERT OR IGNORE INTO hint_reveals (lab_id, hint_index, revealed_at) VALUES (?, ?, ?)",
                           (lab_id, revealed, ts))
                revealed += 1
                db.execute(
                    "UPDATE lab_progress SET hints_revealed = ?, started_at = COALESCE(started_at, ?), "
                    "status = CASE WHEN status = 'not_started' THEN 'in_progress' ELSE status END "
                    "WHERE lab_id = ?", (revealed, ts, lab_id))
                db.execute("INSERT INTO activity (ts, lab_id, kind, detail) VALUES (?, ?, 'hint', ?)",
                           (ts, lab_id, f"Revealed hint {revealed}"))
            return revealed

    def reset_progress(self, lab_id: str | None = None) -> None:
        with self._lock, self._connect() as db:
            if lab_id:
                db.execute("DELETE FROM lab_progress WHERE lab_id = ?", (lab_id,))
                db.execute("DELETE FROM hint_reveals WHERE lab_id = ?", (lab_id,))
            else:
                db.execute("DELETE FROM lab_progress")
                db.execute("DELETE FROM hint_reveals")
            db.execute("INSERT INTO activity (ts, lab_id, kind, detail) VALUES (?, ?, 'progress-reset', ?)",
                       (now_iso(), lab_id, "Progress cleared"))
