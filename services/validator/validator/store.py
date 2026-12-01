"""Validator state (SQLite): per-lab challenge, mode, completion and the observation log."""
from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS lab_state (
    lab_id          TEXT PRIMARY KEY,
    worker          TEXT NOT NULL,
    mode            TEXT NOT NULL DEFAULT 'vulnerable',
    challenge       TEXT NOT NULL,
    generation      INTEGER NOT NULL DEFAULT 1,
    needs_seed      INTEGER NOT NULL DEFAULT 1,
    last_reset_at   TEXT,
    seeded_at       TEXT,
    solved          INTEGER NOT NULL DEFAULT 0,
    solved_at       TEXT,
    evidence        TEXT NOT NULL DEFAULT '[]',
    designated_ok   INTEGER NOT NULL DEFAULT 0,
    engine_ok       INTEGER NOT NULL DEFAULT 0,
    attempts        INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS observations (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    lab_id       TEXT NOT NULL,
    generation   INTEGER NOT NULL,
    at           TEXT NOT NULL,
    operation    TEXT NOT NULL,
    trigger      TEXT NOT NULL,
    actor        TEXT NOT NULL DEFAULT '',
    request_ref  TEXT NOT NULL DEFAULT '',
    worker_mode  TEXT NOT NULL,
    status       TEXT NOT NULL,
    elapsed_ms   INTEGER NOT NULL DEFAULT 0,
    outcome      TEXT NOT NULL,
    summary      TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_obs_lab ON observations (lab_id, id DESC);
"""


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


class Store:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        with self._connect() as db:
            db.executescript(SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=15)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA journal_mode=WAL")
        return db

    # ----------------------------------------------------------------- lab state
    def get(self, lab_id: str) -> dict | None:
        with self._connect() as db:
            row = db.execute("SELECT * FROM lab_state WHERE lab_id = ?", (lab_id,)).fetchone()
        return self._decode(row) if row else None

    def all(self) -> dict[str, dict]:
        with self._connect() as db:
            rows = db.execute("SELECT * FROM lab_state").fetchall()
        return {row["lab_id"]: self._decode(row) for row in rows}

    @staticmethod
    def _decode(row) -> dict:
        data = dict(row)
        data["challenge"] = json.loads(data["challenge"])
        data["evidence"] = json.loads(data["evidence"] or "[]")
        for key in ("needs_seed", "solved", "designated_ok", "engine_ok"):
            data[key] = bool(data[key])
        return data

    def create(self, lab_id: str, worker: str, challenge: dict) -> None:
        with self.lock, self._connect() as db:
            db.execute("INSERT OR IGNORE INTO lab_state (lab_id, worker, challenge, last_reset_at) "
                       "VALUES (?, ?, ?, ?)", (lab_id, worker, json.dumps(challenge), now_iso()))

    def rotate(self, lab_id: str, challenge: dict) -> None:
        """A reset: new values, completion cleared, observations of the old generation removed."""
        with self.lock, self._connect() as db:
            db.execute(
                "UPDATE lab_state SET challenge = ?, generation = generation + 1, needs_seed = 1, "
                "last_reset_at = ?, solved = 0, solved_at = NULL, evidence = '[]', designated_ok = 0, "
                "engine_ok = 0, attempts = 0 WHERE lab_id = ?",
                (json.dumps(challenge), now_iso(), lab_id))
            db.execute("DELETE FROM observations WHERE lab_id = ?", (lab_id,))

    def update(self, lab_id: str, **fields) -> None:
        if not fields:
            return
        encoded = {}
        for key, value in fields.items():
            if key in ("challenge", "evidence"):
                value = json.dumps(value)
            elif isinstance(value, bool):
                value = int(value)
            encoded[key] = value
        columns = ", ".join(f"{key} = ?" for key in encoded)
        with self.lock, self._connect() as db:
            db.execute(f"UPDATE lab_state SET {columns} WHERE lab_id = ?", (*encoded.values(), lab_id))

    def mark_solved(self, lab_id: str, summary: str) -> bool:
        with self.lock:
            state = self.get(lab_id)
            if state is None or state["solved"]:
                return False
            evidence = state["evidence"] + [{"at": now_iso(), "summary": summary}]
            self.update(lab_id, solved=True, solved_at=now_iso(), evidence=evidence[-10:])
            return True

    def add_evidence(self, lab_id: str, summary: str) -> None:
        with self.lock:
            state = self.get(lab_id)
            if state is None:
                return
            evidence = state["evidence"] + [{"at": now_iso(), "summary": summary}]
            self.update(lab_id, evidence=evidence[-10:])

    # ----------------------------------------------------------------- observations
    def record(self, lab_id: str, generation: int, obs, outcome: str, summary: str) -> None:
        with self.lock, self._connect() as db:
            db.execute(
                "INSERT INTO observations (lab_id, generation, at, operation, trigger, actor, request_ref, "
                "worker_mode, status, elapsed_ms, outcome, summary) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (lab_id, generation, now_iso(), obs.operation, obs.trigger, obs.actor, obs.request_ref,
                 obs.worker_mode, obs.worker_status, obs.elapsed_ms, outcome, summary[:500]))
            db.execute("DELETE FROM observations WHERE lab_id = ? AND id NOT IN "
                       "(SELECT id FROM observations WHERE lab_id = ? ORDER BY id DESC LIMIT 500)",
                       (lab_id, lab_id))

    def activity(self, lab_id: str, limit: int = 20) -> list[dict]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT at, operation, trigger, worker_mode AS mode, status, elapsed_ms, outcome, summary "
                "FROM observations WHERE lab_id = ? ORDER BY id DESC LIMIT ?", (lab_id, limit)).fetchall()
        return [dict(row) for row in rows]

    def count_vulnerable(self, lab_id: str, operation: str, generation: int) -> int:
        with self._connect() as db:
            row = db.execute(
                "SELECT COUNT(*) FROM observations WHERE lab_id = ? AND operation = ? AND generation = ? "
                "AND worker_mode = 'vulnerable' AND outcome != 'blocked'",
                (lab_id, operation, generation)).fetchone()
        return int(row[0])

    def count(self, lab_id: str) -> int:
        with self._connect() as db:
            return int(db.execute("SELECT COUNT(*) FROM observations WHERE lab_id = ?", (lab_id,)).fetchone()[0])
