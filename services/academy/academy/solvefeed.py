"""Solve notification (templates/solve-notification.md): the `/__solve/` contract, served by the academy.

The academy serves these routes itself; the gateway proxies NexaFlow's origin `/__solve/` to the same place, so
the shared `notify.js` behaves the same on both. State lives in the academy's own store (the SQLite file on the
`academy-data` volume): the range-wide `in_app` switch (starts On, survives `stop`, `up` and resets; `down`
removes the volume and with it the setting) and the solves announced so far.

Solves are decided by the validator, never here. A server-side poller reads the validator's lab states every
3 seconds, so a solve reaches the stream whether or not an academy page is open, including the two labs whose
completion is an answer submitted to the validator (SSTI-02, SSTI-04).

Server side (as the spec requires): one source of truth, the SQLite store shared by every gunicorn worker, which
each open stream reads twice a second (a solve recorded by one process reaches streams held by another); one
timer, held by whichever worker owns a file lock; capacity, threaded workers (2 x 32 threads) so 16 and more
streams leave the academy's pages served; and /__solve/ stays outside the academy's CSRF and session handling:
no token, no cookie, no CORS headers. A replay carries each lab's latest solve of the last 10 minutes, only while
it is still that lab's current generation, with the solved_at recorded once.

A solve the learner cleared from their progress (store.py: clearing progress resets no lab) is never stored, replayed
or sent again. The check for it and the store or read it decides are one BEGIN IMMEDIATE transaction, so a clear made
by the other gunicorn process cannot land in between.
"""
from __future__ import annotations

import fcntl
import json
import logging
import sqlite3
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from flask import Blueprint, Response, current_app, request

from . import store as progress_store

log = logging.getLogger("academy.solvefeed")

REPLAY_SECONDS = 600       # a page opened up to 10 minutes after a solve still hears about it
KEEPALIVE_SECONDS = 15     # a comment line this often keeps proxies from closing the stream
POLL_SECONDS = 3           # how often the validator is asked for solves
STREAM_TICK_SECONDS = 0.5  # how often an open stream looks for new solves and setting changes
SHARED = Path(__file__).resolve().parent / "solve"
STATIC_CACHE = "max-age=3600"   # one fetch an hour, not a revalidation per page load in the learner's proxy
STATIC = {"notify.js": "text/javascript; charset=utf-8", "notify.css": "text/css; charset=utf-8",
          "notify-worker.js": "text/javascript; charset=utf-8"}

_SCHEMA = """
CREATE TABLE IF NOT EXISTS solve_settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS solve_events (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    lab_id     TEXT NOT NULL,
    title      TEXT NOT NULL,
    generation INTEGER NOT NULL,
    solved_at  TEXT NOT NULL,
    UNIQUE (lab_id, generation)
);
CREATE TABLE IF NOT EXISTS solve_generations (
    lab_id     TEXT PRIMARY KEY,
    generation INTEGER NOT NULL
);
"""


def _epoch(iso: str) -> float:
    try:
        return datetime.strptime(iso, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()
    except (TypeError, ValueError):
        try:
            return datetime.fromisoformat(str(iso).replace("Z", "+00:00")).timestamp()
        except ValueError:
            return 0.0


def _iso_z(value: str | None) -> str:
    """The validator's solved_at as ISO-8601 UTC with a Z (now, when it gave none)."""
    if value:
        ts = _epoch(value)
        if ts:
            return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class SolveFeed:
    def __init__(self, db_path: Path, catalog, validator, academy_port: int):
        self.path = Path(db_path)
        self.catalog = catalog
        self.validator = validator
        self.academy_port = int(academy_port)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as db:
            db.executescript(_SCHEMA + progress_store.CLEARED_SCHEMA)   # the progress store's clears (same file)

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA journal_mode=WAL")
        return db

    @contextmanager
    def _transaction(self):
        """BEGIN IMMEDIATE: the check for a cleared solve and what it decides see the clears as one step."""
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

    @staticmethod
    def _cleared(db: sqlite3.Connection, lab_id: str, generation, solved_at) -> bool:
        return progress_store.solve_cleared(db, lab_id, generation, solved_at)

    # ------------------------------------------------------------------ the switch
    def in_app(self) -> bool:
        with self._connect() as db:
            row = db.execute("SELECT value FROM solve_settings WHERE key = 'in_app'").fetchone()
        return True if row is None else row["value"] == "true"

    def set_in_app(self, value: bool) -> None:
        with self._connect() as db:
            db.execute("INSERT INTO solve_settings (key, value) VALUES ('in_app', ?) "
                       "ON CONFLICT(key) DO UPDATE SET value = excluded.value", ("true" if value else "false",))

    # ------------------------------------------------------------------ solves
    def poll_once(self) -> list[dict]:
        """Record every solve the validator reports that is not announced yet; returns the new ones."""
        new = []
        for state in self.validator.labs():
            lab = self.catalog.get(state.get("lab_id", ""))
            if lab is None:
                continue
            generation = int(state.get("generation") or 1)
            with self._transaction() as db:
                # each lab's current generation: only its solve is ever replayed or announced
                db.execute("INSERT INTO solve_generations (lab_id, generation) VALUES (?, ?) "
                           "ON CONFLICT(lab_id) DO UPDATE SET generation = excluded.generation", (lab.id, generation))
                if not state.get("solved") or self._cleared(db, lab.id, generation, state.get("solved_at")):
                    continue
                cur = db.execute("INSERT OR IGNORE INTO solve_events (lab_id, title, generation, solved_at) "
                                 "VALUES (?, ?, ?, ?)",
                                 (lab.id, lab.title, generation, _iso_z(state.get("solved_at"))))
                if cur.rowcount:
                    new.append({"lab": lab.id, "title": lab.title, "generation": generation})
        return new

    def max_id(self) -> int:
        with self._connect() as db:
            return int(db.execute("SELECT COALESCE(MAX(id), 0) FROM solve_events").fetchone()[0])

    # A solve counts only while it belongs to its lab's current generation (a reset since makes it history).
    _CURRENT = ("SELECT e.*, (g.generation IS NULL OR g.generation = e.generation) AS current FROM solve_events e "
                "LEFT JOIN solve_generations g ON g.lab_id = e.lab_id")

    def _events(self, where: str, params: tuple) -> list[dict]:
        """Solve events with a `current` flag: still their lab's current generation, and not cleared from progress
        since they were stored (the events and the clears are read in one transaction)."""
        with self._transaction() as db:
            rows = db.execute(self._CURRENT + where, params).fetchall()
            return [{**dict(r), "current": bool(r["current"])
                     and not self._cleared(db, r["lab_id"], r["generation"], r["solved_at"])} for r in rows]

    def events_after(self, last_id: int) -> list[dict]:
        """Every solve recorded after `last_id` (with a `current` flag), in order."""
        return self._events(" WHERE e.id > ? ORDER BY e.id", (last_id,))

    def recent(self, up_to_id: int, now: float | None = None) -> list[dict]:
        """Solves of the last 10 minutes (by when the validator recorded them) that are still their lab's current
        generation and not cleared, oldest first."""
        now = time.time() if now is None else now
        rows = [r for r in self._events(" WHERE e.id <= ?", (up_to_id,))
                if r["current"] and now - _epoch(r["solved_at"]) <= REPLAY_SECONDS]
        return sorted(rows, key=lambda r: (_epoch(r["solved_at"]), r["id"]))

    @staticmethod
    def is_recent(row, now: float | None = None) -> bool:
        return (time.time() if now is None else now) - _epoch(row["solved_at"]) <= REPLAY_SECONDS

    def public(self, row, academy_base: str) -> dict:
        return {"lab": row["lab_id"], "title": row["title"], "generation": row["generation"],
                "solved_at": row["solved_at"], "academy_url": f"{academy_base}/labs/{row['lab_id']}"}


# ---------------------------------------------------------------------- the server-side poller
def start_poller(app, interval: float = POLL_SECONDS) -> threading.Thread:
    """Poll the validator every `interval` seconds in exactly one gunicorn worker (file lock on the store)."""
    feed: SolveFeed = app.extensions["solvefeed"]
    lock_path = feed.path.with_name(feed.path.name + ".solvefeed.lock")

    def run():
        handle = open(lock_path, "a+")
        while True:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                time.sleep(interval)
        while True:
            try:
                for solve in feed.poll_once():
                    log.info("solve announced: %s (generation %s)", solve["lab"], solve["generation"])
            except Exception as exc:  # the validator may be restarting; try again next tick
                log.debug("solve poll failed: %s", exc)
            time.sleep(interval)

    thread = threading.Thread(target=run, name="solve-poller", daemon=True)
    thread.start()
    return thread


# ---------------------------------------------------------------------- the /__solve/ routes
bp = Blueprint("solve", __name__)


def _feed() -> SolveFeed:
    return current_app.extensions["solvefeed"]


def _academy_base() -> str:
    """The academy on the address the learner used: the academy's own Host on its origin; on NexaFlow's origin
    (the gateway marks it) the same host with the academy's published port."""
    host = (request.headers.get("Host") or f"127.0.0.1:{_feed().academy_port}").strip()
    if request.headers.get("X-Solve-Origin") == "app":
        name = host[: host.index("]") + 1] if host.startswith("[") else host.rsplit(":", 1)[0]
        return f"http://{name}:{_feed().academy_port}"
    return f"http://{host}"


def _plain(status: int, text: str) -> Response:
    return Response(text, status=status, mimetype="text/plain")


@bp.get("/__solve/notify.js")
@bp.get("/__solve/notify.css")
@bp.get("/__solve/notify-worker.js")
def solve_static():
    name = request.path.rsplit("/", 1)[1]
    if not (SHARED / name).is_file():
        return _plain(404, "not found\n")
    resp = Response((SHARED / name).read_bytes(), mimetype=STATIC[name].split(";")[0])
    resp.headers["Content-Type"] = STATIC[name]
    resp.headers["Cache-Control"] = STATIC_CACHE
    return resp


@bp.route("/__solve/settings", methods=["GET", "POST"])
def solve_settings():
    feed = _feed()
    if request.method == "GET":
        return Response(json.dumps({"in_app": feed.in_app()}), mimetype="application/json",
                        headers={"Cache-Control": "no-cache"})
    if (request.content_type or "").split(";")[0].strip().lower() != "application/json":
        return _plain(415, "send application/json\n")
    body = request.get_json(silent=True)
    if not isinstance(body, dict) or not isinstance(body.get("in_app"), bool):
        return _plain(400, '{"in_app": true|false}\n')
    feed.set_in_app(body["in_app"])
    return Response(status=204)


@bp.get("/__solve/events")
def solve_events():
    feed = _feed()
    base = _academy_base()
    max_seconds = current_app.config.get("SOLVE_STREAM_MAX_SECONDS")   # tests only; browsers keep it open
    tick = current_app.config.get("SOLVE_STREAM_TICK", STREAM_TICK_SECONDS)
    keepalive = current_app.config.get("SOLVE_KEEPALIVE_SECONDS", KEEPALIVE_SECONDS)

    def event(name: str, data: dict) -> str:
        return f"event: {name}\ndata: {json.dumps(data)}\n\n"

    def stream():
        started = last_sent = time.time()
        in_app = feed.in_app()
        last_id = feed.max_id()
        yield event("settings", {"in_app": in_app})
        for row in feed.recent(last_id):
            yield event("solved", feed.public(row, base))
        while max_seconds is None or time.time() - started < max_seconds:
            time.sleep(tick)
            sent = False
            current = feed.in_app()
            if current != in_app:
                in_app = current
                yield event("settings", {"in_app": in_app})
                sent = True
            for row in feed.events_after(last_id):
                last_id = row["id"]
                if row["current"] and feed.is_recent(row):
                    yield event("solved", feed.public(row, base))
                    sent = True
            if sent:
                last_sent = time.time()
            elif time.time() - last_sent >= keepalive:
                yield ": keepalive\n\n"
                last_sent = time.time()

    return Response(stream(), mimetype="text/event-stream",
                    headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no",
                             "Content-Type": "text/event-stream; charset=utf-8"})


@bp.route("/__solve/", defaults={"rest": ""}, methods=["GET", "POST", "PUT", "DELETE", "PATCH"])
@bp.route("/__solve/<path:rest>", methods=["GET", "POST", "PUT", "DELETE", "PATCH"])
def solve_not_found(rest: str):
    return _plain(404, "not found\n")
