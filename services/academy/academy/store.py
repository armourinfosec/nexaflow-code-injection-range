"""Progress tracking (SQLite): lab status, revealed hints and an activity log.

Clearing progress (one lab, or every lab) resets no lab, so the validator keeps reporting a cleared lab as solved
until the lab is reset. `cleared_solves` remembers what each clear forgot, by what identifies a solve at the
validator: the lab's generation (every reset starts the next one) and the time of its solve. Such a solve is never
recorded, replayed or announced again, by a page load and its sync, an answer submission or the solve feed; a new
solve after the clear counts as usual. A clear's record is written once and never changed by a later read.

The academy runs two gunicorn processes and `self._lock` covers one of them, so every check of those records runs in
the same BEGIN IMMEDIATE transaction as the write it decides: a clear made by the other process comes wholly before
the check or wholly after the write, never in between.
"""
from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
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
# Also created by the solve feed (the same database file), which leaves cleared solves out of what it announces.
CLEARED_SCHEMA = """
-- One row per lab a clear forgot. generation and solved_at are what the validator reported for the lab at the clear:
-- its generation, and the time of its solve if it was solved (NULL if not). When the validator could not be asked,
-- generation is NULL and lab_id is the cleared lab or '*' (every lab): then the time of the clear decides.
CREATE TABLE IF NOT EXISTS cleared_solves (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    lab_id      TEXT NOT NULL,
    generation  INTEGER,
    solved_at   TEXT,
    cleared_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_cleared_solves_lab ON cleared_solves (lab_id);
"""


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def epoch(value) -> int | None:
    """An ISO-8601 time (the validator's `...Z`, this store's `+00:00`) in whole seconds; None if unreadable."""
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return int((parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)).timestamp())


def generation_of(value) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def solve_cleared(db: sqlite3.Connection, lab_id: str, generation, solved_at) -> bool:
    """Whether the validator's solve of `lab_id` (in `generation`, recorded at `solved_at`) is one a clear forgot.

    Run it in the transaction of the write (or the read) it decides. Against each clear of the lab:
    - the same generation: the cleared solve itself if the lab was solved then (a generation is solved once), and a
      new solve if it was not;
    - an older generation (a read made before a reset, answered late or cached): solved before the clear, so cleared,
      unless solved after it (the validator numbered its generations again since);
    - a newer generation: a new solve;
    - no generation known on either side (the validator was not asked at the clear): the times decide.
    """
    gen, solved = generation_of(generation), epoch(solved_at)
    for row in db.execute("SELECT generation, solved_at, cleared_at FROM cleared_solves WHERE lab_id IN (?, '*')",
                          (lab_id,)):
        cleared = epoch(row["cleared_at"])
        before_clear = solved is None or cleared is None or solved <= cleared
        if row["generation"] is None or gen is None or gen < row["generation"]:
            if before_clear:
                return True
        elif gen == row["generation"] and row["solved_at"] is not None:
            if solved == epoch(row["solved_at"]) or before_clear:
                return True
    return False


class ProgressStore:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        with self._connect() as db:
            db.executescript(SCHEMA + CLEARED_SCHEMA)   # an existing database gains the new table, its rows unchanged

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA foreign_keys=ON")
        return db

    @contextmanager
    def _write(self):
        """One write transaction. BEGIN IMMEDIATE takes the database's write lock before anything is read, so a check
        and the write it decides are one step for both gunicorn processes (self._lock covers only this one)."""
        db = self._connect()
        try:
            db.execute("BEGIN IMMEDIATE")
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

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

    def is_cleared(self, lab_id: str, generation, solved_at) -> bool:
        """The validator's solve of this lab (generation, time) is one the learner cleared from their progress."""
        with self._connect() as db:
            return solve_cleared(db, lab_id, generation, solved_at)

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

    def mark_solved(self, lab_id: str, evidence, generation=None, solved_at=None) -> bool:
        """Record completion: the validator's solve of the lab in `generation`, recorded at `solved_at`. Returns True
        if this call changed the status to solved. A solve the learner cleared is never recorded again."""
        with self._lock, self._write() as db:
            if solve_cleared(db, lab_id, generation, solved_at):
                return False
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

    def reset_progress(self, lab_id: str | None = None, states: list[dict] | None = None) -> None:
        """Clear the progress of one lab (or of every lab) and remember the solves it forgets. `states` are the
        validator's lab states read for this clear (None when it could not be asked: then every solve made up to now
        stays forgotten). Nothing here resets a lab."""
        ts = now_iso()
        records: list[tuple] = []
        if states is None:
            records.append((lab_id or "*", None, None))
        else:
            for state in states:
                lab, generation = state.get("lab_id"), generation_of(state.get("generation"))
                if not lab or (lab_id and lab != lab_id):
                    continue
                solved_at = state.get("solved_at") if state.get("solved") else None
                if generation is None or (state.get("solved") and epoch(solved_at) is None):
                    generation, solved_at = None, None     # nothing identifies this lab's solve: the time decides
                records.append((lab, generation, solved_at))
        if not records:                                    # the validator listed no lab here: the time decides
            records.append((lab_id or "*", None, None))
        with self._lock, self._write() as db:
            db.executemany("INSERT INTO cleared_solves (lab_id, generation, solved_at, cleared_at) VALUES (?, ?, ?, ?)",
                           [(lab, generation, solved_at, ts) for lab, generation, solved_at in records])
            if lab_id:
                db.execute("DELETE FROM lab_progress WHERE lab_id = ?", (lab_id,))
                db.execute("DELETE FROM hint_reveals WHERE lab_id = ?", (lab_id,))
            else:
                db.execute("DELETE FROM lab_progress")
                db.execute("DELETE FROM hint_reveals")
            db.execute("INSERT INTO activity (ts, lab_id, kind, detail) VALUES (?, ?, 'progress-reset', ?)",
                       (ts, lab_id, "Progress cleared"))
