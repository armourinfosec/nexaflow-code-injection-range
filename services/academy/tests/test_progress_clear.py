"""Cleared progress stays cleared.

Clearing progress (Reset all progress, or a lab's Clear on the Progress page) resets no lab, so the validator keeps
reporting a cleared lab as solved until the lab is reset. Nothing that mirrors the validator's verdicts may record or
announce that solve again: the page loads and their sync, the lab page and its live status, an answer submission and
the solve feed (its server-side poller, its replay and open streams). A new solve after the clear counts as usual,
including the same lab solved again after a reset. A solve is told apart by the validator's generation (a reset
starts the next one) and the time of the solve, so a clear and a new solve in the same second are not confused.

The academy runs two gunicorn processes, and a clear made by one can come at any moment of the other's work: the
check for a cleared solve and the write it decides must be one transaction.

Run inside the image with the network disabled (as `./nexaflow test` does).
"""
from __future__ import annotations

import re
import sqlite3
import threading
import time
from datetime import datetime, timedelta, timezone

import pytest

from test_academy import FIXTURES, FakeValidator, _csrf
from test_solve_feed import read_events

from academy import create_app, views
from academy import store as store_module
from academy.catalog import Catalog
from academy.config import load_settings
from academy.solvefeed import SolveFeed
from academy.store import ProgressStore

LAB = "ssti-basic-invoice-note"
OTHER = "ci-js-automation-script"
ANSWER_LAB = "ssti-basic-email-preview"    # completed by naming the engine, an answer submitted to the validator
LABS = (LAB, OTHER, ANSWER_LAB)

# The schema of a database written before cleared solves were remembered (the progress store and the solve feed).
OLD_SCHEMA = """
CREATE TABLE lab_progress (lab_id TEXT PRIMARY KEY, status TEXT NOT NULL DEFAULT 'not_started', started_at TEXT,
    solved_at TEXT, last_reset_at TEXT, resets INTEGER NOT NULL DEFAULT 0, hints_revealed INTEGER NOT NULL DEFAULT 0,
    solved_evidence TEXT);
CREATE TABLE hint_reveals (id INTEGER PRIMARY KEY AUTOINCREMENT, lab_id TEXT NOT NULL, hint_index INTEGER NOT NULL,
    revealed_at TEXT NOT NULL, UNIQUE (lab_id, hint_index));
CREATE TABLE activity (id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, lab_id TEXT, kind TEXT NOT NULL,
    detail TEXT NOT NULL DEFAULT '');
CREATE INDEX idx_activity_ts ON activity (ts DESC);
CREATE TABLE solve_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE solve_events (id INTEGER PRIMARY KEY AUTOINCREMENT, lab_id TEXT NOT NULL, title TEXT NOT NULL,
    generation INTEGER NOT NULL, solved_at TEXT NOT NULL, UNIQUE (lab_id, generation));
CREATE TABLE solve_generations (lab_id TEXT PRIMARY KEY, generation INTEGER NOT NULL);
"""


def at(seconds: float = 0) -> str:
    """A time `seconds` from now, as the validator writes it."""
    return (datetime.now(timezone.utc) + timedelta(seconds=seconds)).strftime("%Y-%m-%dT%H:%M:%SZ")


class Validator(FakeValidator):
    """The fake validator with what a clear depends on: each lab's generation (a reset starts the next one) and the
    time of its solve, recorded once per generation. Every read returns copies, as the real API does."""

    def __init__(self, catalog: Catalog):
        super().__init__(catalog)
        for state in self.states.values():
            state.update(generation=1, solved=False, solved_at=None)

    def solve(self, lab_id: str, when: str | None = None) -> None:
        state = self.states[lab_id]
        if not state["solved"]:
            when = when or at()
            state.update(solved=True, solved_at=when, evidence=[{"at": when, "summary": "Completion condition met"}])

    def labs(self):
        self._check()
        return [dict(state) for state in self.states.values()]

    def lab(self, lab_id):
        self._check()
        return dict(self.states[lab_id])

    def reset(self, lab_id):
        self._check()
        self.calls.append(("reset", lab_id))
        state = self.states[lab_id]
        state.update(solved=False, solved_at=None, evidence=[], generation=state["generation"] + 1,
                     last_reset_at=at())
        return {**state, "ok": True, "problems": []}

    def submit(self, lab_id, body):
        self._check()
        self.calls.append(("submit", lab_id, body))
        accepted = body.get("engine") == "Twig"
        if accepted:
            self.solve(lab_id)
        return {"accepted": accepted, "message": "Correct." if accepted else "Wrong.",
                "lab": dict(self.states[lab_id])}


class Env:
    def __init__(self, db_path):
        views._invalidate()
        settings = load_settings(database_path=db_path, labs_dir=FIXTURES / "labs", sources_dir=FIXTURES / "sources",
                                 secret_key="test", public_app_url="http://127.0.0.1:8580")
        self.validator = Validator(Catalog(settings.labs_dir))
        self.app = create_app(settings, validator=self.validator)
        self.app.config.update(TESTING=True, SOLVE_STREAM_TICK=0.05)
        self.client = self.app.test_client()
        self.store: ProgressStore = self.app.extensions["store"]
        self.feed: SolveFeed = self.app.extensions["solvefeed"]

    def post(self, path: str, data: dict | None = None) -> None:
        resp = self.client.post(path, data={**(data or {}), "csrf_token": _csrf(self.client, "/progress")})
        assert resp.status_code in (302, 303), (path, resp.status_code)

    def clear(self, lab_id: str | None = None) -> None:
        """The Progress page: Reset all progress, or the Clear of one lab's row."""
        self.post("/progress/reset", {"lab_id": lab_id} if lab_id else {})

    def read_everything(self) -> None:
        """Everything that mirrors the validator's verdicts: the solve feed's poller and the page loads (each runs the
        sync), the lab pages and their live status. Twice, the second time past the pages' cache of the validator."""
        for _ in range(2):
            self.feed.poll_once()
            for path in ("/", "/progress", *[f"/labs/{lab}" for lab in LABS],
                         *[f"/api/labs/{lab}/status" for lab in LABS]):
                assert self.client.get(path).status_code == 200, path
            views._invalidate()

    def status(self, lab_id: str) -> str:
        return self.store.progress(lab_id)["status"]

    def shown_solved(self, lab_id: str) -> list[bool]:
        """Every place the dashboard records or shows this lab as solved (all False while its solve is cleared)."""
        page = self.client.get(f"/labs/{lab_id}").get_data(as_text=True)
        api = self.client.get(f"/api/labs/{lab_id}/status").get_json()
        row = re.search(rf'href="/labs/{lab_id}".*?</tr>', self.client.get("/progress").get_data(as_text=True),
                        re.S).group(0)
        card = re.search(rf'href="/labs/{lab_id}"[^>]*data-status="(\w+)"',
                         self.client.get("/").get_data(as_text=True)).group(1)
        return [self.status(lab_id) == "solved", api["solved"], api["progress_status"] == "solved",
                'id="progress-badge">Solved<' in page, ">Lab solved<" in page, ">Solved<" in row, card == "solved"]

    def announced(self) -> list[tuple[str, int]]:
        """(lab, generation) of every solve a page opened now is told about (the stream's replay)."""
        return [(data["lab"], data["generation"]) for name, data in read_events(self.app, 0.2) if name == "solved"]

    def cleared_records(self) -> list[tuple]:
        with sqlite3.connect(self.store.path) as db:
            return db.execute("SELECT * FROM cleared_solves ORDER BY id").fetchall()


@pytest.fixture()
def env(tmp_path):
    yield Env(tmp_path / "academy.db")
    views._invalidate()


def assert_no_lab_was_reset(env: Env) -> None:
    assert not [call for call in env.validator.calls if call[0] in ("reset", "reset-all")], env.validator.calls


# ---------------------------------------------------------------------------- the dashboard
def test_reset_all_progress_keeps_the_solve_cleared(env):
    env.validator.solve(LAB, at(-20))
    env.read_everything()
    assert all(env.shown_solved(LAB))
    assert env.announced() == [(LAB, 1)]
    events = env.feed.max_id()
    env.clear()
    env.read_everything()
    assert not any(env.shown_solved(LAB)), "the cleared solve came back"
    assert "0 of 5 labs solved" in env.client.get("/progress").get_data(as_text=True)
    assert env.client.get(f"/api/labs/{LAB}/status").get_json()["solve_cleared"] is True
    assert ">Solve cleared<" in env.client.get(f"/labs/{LAB}").get_data(as_text=True)
    assert env.announced() == [] and env.feed.max_id() == events      # not announced or replayed again
    # clearing progress reset no lab: the validator still reports the solve, in the same generation
    assert env.validator.states[LAB]["solved"] and env.validator.states[LAB]["generation"] == 1
    assert_no_lab_was_reset(env)


def test_clearing_one_lab_keeps_it_cleared_and_the_others_solved(env):
    env.validator.solve(LAB, at(-20))
    env.validator.solve(OTHER, at(-10))
    env.read_everything()
    assert all(env.shown_solved(LAB)) and all(env.shown_solved(OTHER))
    env.clear(LAB)
    env.read_everything()
    assert not any(env.shown_solved(LAB)), "the cleared solve came back"
    assert all(env.shown_solved(OTHER))
    assert env.announced() == [(OTHER, 1)]
    assert_no_lab_was_reset(env)


def test_submitting_the_answer_again_does_not_bring_a_cleared_solve_back(env):
    env.post(f"/labs/{ANSWER_LAB}/submit", {"engine": "Twig"})
    assert env.status(ANSWER_LAB) == "solved"
    env.clear(ANSWER_LAB)
    env.post(f"/labs/{ANSWER_LAB}/submit", {"engine": "Twig"})    # accepted again: the lab is still solved
    env.read_everything()
    assert not any(env.shown_solved(ANSWER_LAB)), "the answer submission brought the cleared solve back"
    assert env.announced() == []


def test_a_solve_the_feed_had_not_seen_yet_is_not_announced_after_the_clear(env):
    env.validator.solve(LAB, at(-2))
    env.clear()                     # before the poller's next tick and before any page load
    env.read_everything()
    assert not any(env.shown_solved(LAB))
    assert env.feed.max_id() == 0 and env.announced() == []


def test_a_solve_recorded_but_not_yet_sent_is_left_out_once_cleared(env):
    env.validator.solve(LAB, at(-3))
    env.feed.poll_once()            # recorded; an open stream sends it at its next tick
    env.clear()
    assert [row["lab_id"] for row in env.feed.events_after(0) if row["current"]] == []
    assert env.announced() == []


def test_a_new_solve_after_the_clear_counts_also_after_each_reset(env):
    env.validator.solve(LAB, at(-30))
    env.read_everything()
    for generation, scope in ((2, LAB), (3, None)):     # the same lab solved again after a reset, twice
        env.clear(scope)
        env.read_everything()
        assert not any(env.shown_solved(LAB))
        env.post(f"/labs/{LAB}/reset")                  # the lab's next generation
        env.validator.solve(LAB)
        env.read_everything()
        assert env.validator.states[LAB]["generation"] == generation
        assert all(env.shown_solved(LAB)), f"the solve of generation {generation} was not recorded"
        assert env.announced() == [(LAB, generation)]


def test_a_lab_cleared_before_its_solve_records_that_solve(env):
    env.post(f"/labs/{LAB}/launch")
    env.clear()                                         # nothing solved yet, in generation 1
    env.validator.solve(LAB)                            # the same generation, after the clear
    env.read_everything()
    assert all(env.shown_solved(LAB)), "a solve made after the clear was not recorded"
    assert env.announced() == [(LAB, 1)]


def test_a_clear_in_the_same_second_as_the_solve(env, monkeypatch):
    """The solve, the clear and a new solve after a reset all fall in one second: the cleared solve stays cleared and
    the new one counts, which the times alone cannot tell apart."""
    second = datetime.now(timezone.utc).replace(microsecond=0)
    monkeypatch.setattr(store_module, "now_iso", lambda: second.isoformat())
    same = second.strftime("%Y-%m-%dT%H:%M:%SZ")
    env.validator.solve(LAB, same)
    env.read_everything()
    assert all(env.shown_solved(LAB))
    env.clear()
    env.read_everything()
    assert not any(env.shown_solved(LAB)), "a solve in the same second as the clear came back"
    assert env.announced() == []
    env.post(f"/labs/{LAB}/reset")
    env.validator.solve(LAB, same)                      # generation 2, solved in that same second
    env.read_everything()
    assert all(env.shown_solved(LAB)), "a new solve in the same second as the clear was not recorded"
    assert env.announced() == [(LAB, 2)]


def test_a_stale_read_of_an_older_generation_does_not_bring_a_solve_back(env):
    env.validator.solve(LAB, at(-90))
    env.read_everything()
    stale = env.validator.labs()                        # a read made in generation 1, before the reset
    env.post(f"/labs/{LAB}/reset")
    env.validator.solve(LAB, at(-30))                   # generation 2
    env.read_everything()
    env.clear()
    records = env.cleared_records()
    for path in ("/", "/progress"):                     # a page whose cached read is the stale one runs the sync
        views._CACHE["labs"] = (time.monotonic(), stale)
        assert env.client.get(path).status_code == 200
    fresh = env.validator.labs
    env.validator.labs = lambda: [dict(state) for state in stale]   # and so does the poller, given that read
    env.feed.poll_once()
    env.validator.labs = fresh
    views._CACHE["labs"] = (time.monotonic(), stale)
    assert not any(env.shown_solved(LAB)), "a stale read of generation 1 brought the solve back"
    assert env.announced() == []
    assert env.cleared_records() == records, "a read changed the clear's record"


def test_when_the_validator_cannot_be_asked_the_time_of_the_clear_decides(env):
    env.validator.solve(LAB, at(-20))
    env.read_everything()
    env.validator.online = False
    env.clear()
    env.validator.online = True
    env.read_everything()
    assert not any(env.shown_solved(LAB))
    assert env.announced() == []
    env.validator.solve(OTHER, at(-5))                  # solved before the clear, seen only now: cleared as well
    env.read_everything()
    assert not any(env.shown_solved(OTHER))
    env.post(f"/labs/{LAB}/reset")
    env.validator.solve(LAB, at(2))                     # after the clear
    env.read_everything()
    assert all(env.shown_solved(LAB)), "a solve after the clear was not recorded"
    assert env.announced() == [(LAB, 2)]


def test_an_existing_database_without_the_new_table_keeps_working_and_its_progress(tmp_path):
    path = tmp_path / "academy.db"
    solved_at = at(-60)
    with sqlite3.connect(path) as db:
        db.executescript(OLD_SCHEMA)
        db.execute("INSERT INTO lab_progress (lab_id, status, started_at, solved_at) VALUES (?, 'solved', ?, ?)",
                   (LAB, solved_at, solved_at))
        db.execute("INSERT INTO lab_progress (lab_id, status, started_at, hints_revealed) "
                   "VALUES (?, 'in_progress', ?, 2)", (OTHER, solved_at))
        db.executemany("INSERT INTO hint_reveals (lab_id, hint_index, revealed_at) VALUES (?, ?, ?)",
                       [(OTHER, 0, solved_at), (OTHER, 1, solved_at)])
        db.execute("INSERT INTO solve_events (lab_id, title, generation, solved_at) VALUES (?, 'Invoice note', 1, ?)",
                   (LAB, solved_at))
    db.close()
    env = Env(path)
    env.validator.solve(LAB, solved_at)
    env.read_everything()
    assert env.status(LAB) == "solved" and env.store.progress(LAB)["solved_at"] == solved_at
    assert env.status(OTHER) == "in_progress" and env.store.progress(OTHER)["hints_revealed"] == 2
    assert "1 of 5 labs solved" in env.client.get("/progress").get_data(as_text=True)
    env.clear(LAB)
    env.read_everything()
    assert not any(env.shown_solved(LAB))
    assert env.store.progress(OTHER)["hints_revealed"] == 2
    views._invalidate()


# ---------------------------------------------------------------------------- two processes, one database
def clear_lands_after_the_check(monkeypatch, clear) -> threading.Thread:
    """Run `clear` in another thread, as the academy's other gunicorn process would, right after the next check for a
    cleared solve, and give it a second to finish. It finishes at once unless the checking side already holds the
    write lock for the write that check decides, so without one transaction it lands between them every time."""
    real = store_module.solve_cleared
    other = threading.Thread(target=clear, daemon=True)

    def check_then_clear(db, *args, **kwargs):
        answer = real(db, *args, **kwargs)
        if other.ident is None:
            other.start()
            other.join(timeout=1.0)
        return answer

    monkeypatch.setattr(store_module, "solve_cleared", check_then_clear)
    return other


@pytest.mark.parametrize("scope", [LAB, None], ids=["one-lab", "every-lab"])
@pytest.mark.parametrize("recorded", [False, True], ids=["first-sync", "next-sync"])
def test_a_clear_between_the_check_and_the_write_sticks(tmp_path, monkeypatch, scope, recorded):
    path = tmp_path / "academy.db"
    sync, web = ProgressStore(path), ProgressStore(path)       # one per process: they share no thread lock
    solved_at = at(-5)
    state = {"lab_id": LAB, "solved": True, "generation": 2, "solved_at": solved_at}
    if recorded:
        assert sync.mark_solved(LAB, [], 2, solved_at)
    other = clear_lands_after_the_check(monkeypatch, lambda: web.reset_progress(scope, [state]))
    sync.mark_solved(LAB, [], 2, solved_at)                    # the sync, with what the validator reports
    other.join(timeout=30)
    monkeypatch.undo()
    assert other.ident is not None and not other.is_alive(), "the clear did not run, or never finished"
    assert sync.progress(LAB)["status"] != "solved", "the cleared solve came back"
    assert not sync.mark_solved(LAB, [], 2, solved_at)
    assert sync.mark_solved(LAB, [], 3, at())                  # a new generation counts


def test_a_clear_between_the_feeds_check_and_its_store_is_not_announced(tmp_path, monkeypatch):
    path = tmp_path / "academy.db"
    catalog = Catalog(FIXTURES / "labs")
    validator = Validator(catalog)
    validator.solve(LAB, at(-5))
    feed, web = SolveFeed(path, catalog, validator, 8590), ProgressStore(path)
    stored_at_the_clear: list[int] = []

    def clear():
        web.reset_progress(None, validator.labs())
        stored_at_the_clear.append(feed.max_id())

    other = clear_lands_after_the_check(monkeypatch, clear)
    feed.poll_once()                                           # the poller, in the other process
    other.join(timeout=30)
    monkeypatch.undo()
    assert stored_at_the_clear, "the clear did not run, or never finished"
    assert feed.max_id() == stored_at_the_clear[0], "the feed stored the cleared solve after the clear"
    assert [row["lab_id"] for row in feed.events_after(0) if row["current"]] == []
    assert list(feed.recent(feed.max_id())) == []
    validator.reset(LAB)
    validator.solve(LAB)                                       # a new generation is announced as usual
    assert [solve["generation"] for solve in feed.poll_once()] == [2]
