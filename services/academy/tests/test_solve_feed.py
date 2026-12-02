"""Solve notification on the academy side (templates/solve-notification.md): the /__solve/ contract, the
server-side poller that announces solves without any academy request, and the academy markup.

Run inside the image with the network disabled (as `./nexaflow test` does).
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import textwrap
import threading
import time
from pathlib import Path
from datetime import datetime, timedelta, timezone

import pytest

from test_academy import FIXTURES, ACADEMY_PKG, FakeValidator  # noqa: F401  (shared fixtures)

from academy import create_app, views
from academy.catalog import Catalog
from academy.config import load_settings

# SHA-256 of templates/solve-notification/notify.js, notify-worker.js and notify.css: copied unchanged.
NOTIFY_SHA256 = {
    "notify.js": "6a4386bfca8a0b703a87784b4e99f51f47af591b056f73a9a403714db373ee37",
    "notify-worker.js": "97b7ce59b12ccea525d2e997b9c9140bde80375817f9ffe52469717a2e057527",
    "notify.css": "30e2dd8e1f4d5ea42e90a3015691dff5fcc66545225e95f551b790e581d9e852",
}
LAB = "ssti-basic-invoice-note"
SWITCH = ('<div class="solve-switch" data-solve-switch role="group" aria-label="Solve message in NexaFlow">',
          '<span class="small muted">Solve message in NexaFlow:</span>',
          '<button type="button" class="btn btn-secondary" data-solve-value="on" aria-pressed="true">On</button>',
          '<button type="button" class="btn btn-secondary" data-solve-value="off" aria-pressed="false">Off</button>',
          '<button type="button" class="btn btn-secondary btn-block" data-solve-desktop>Desktop alerts</button>')


def assert_no_cookie_or_cors(resp) -> None:
    """/__solve/ sits outside the academy's session handling: no cookie, no CORS headers."""
    assert "Set-Cookie" not in resp.headers, resp.headers
    assert not [h for h in resp.headers.keys() if h.lower().startswith("access-control-")], resp.headers


def now_iso(delta: timedelta = timedelta()) -> str:
    return (datetime.now(timezone.utc) + delta).strftime("%Y-%m-%dT%H:%M:%SZ")


def make_app(db_path, validator=None):
    views._invalidate()
    settings = load_settings(database_path=db_path, labs_dir=FIXTURES / "labs", sources_dir=FIXTURES / "sources",
                             secret_key="test", public_app_url="http://127.0.0.1:8580")
    validator = validator or FakeValidator(Catalog(settings.labs_dir))
    app = create_app(settings, validator=validator)
    app.config.update(TESTING=True, SOLVE_STREAM_TICK=0.05)
    return app, validator


@pytest.fixture()
def env(tmp_path):
    app, validator = make_app(tmp_path / "academy.db")
    yield app, validator
    views._invalidate()


def solve(validator, lab_id: str, generation: int, solved_at: str | None = None) -> None:
    validator.states[lab_id].update(solved=True, solved_at=solved_at or now_iso(), generation=generation)


def read_events(app, seconds: float, headers: dict | None = None, during=None) -> list[tuple[str, object]]:
    """Open /__solve/events for `seconds` and return (event, data) pairs plus ("comment", text) lines."""
    app.config["SOLVE_STREAM_MAX_SECONDS"] = seconds
    client = app.test_client()
    resp = client.get("/__solve/events", headers=headers or {}, buffered=False)
    assert resp.status_code == 200
    assert_no_cookie_or_cors(resp)
    assert resp.headers["Content-Type"].startswith("text/event-stream")
    assert resp.headers["Cache-Control"] == "no-cache"
    if during:
        threading.Timer(0.15, during).start()
    text = "".join(chunk.decode() if isinstance(chunk, bytes) else chunk for chunk in resp.response)
    out = []
    for block in text.split("\n\n"):
        if not block.strip():
            continue
        if block.startswith(":"):
            out.append(("comment", block[1:].strip()))
            continue
        name = re.search(r"^event: (.+)$", block, re.M).group(1)
        data = json.loads(re.search(r"^data: (.+)$", block, re.M).group(1))
        out.append((name, data))
    return out


# ---------------------------------------------------------------------------- shared files
def test_shared_files_are_copied_unchanged_and_served():
    client = make_app_client()
    for name, digest in NOTIFY_SHA256.items():
        body = (ACADEMY_PKG / "solve" / name).read_bytes()
        assert hashlib.sha256(body).hexdigest() == digest, f"{name} differs from templates/solve-notification"
        resp = client.get(f"/__solve/{name}")
        assert resp.status_code == 200 and resp.data == body
        assert resp.headers["Cache-Control"] == "max-age=3600"
        expected = "text/javascript" if name.endswith(".js") else "text/css"
        assert resp.headers["Content-Type"] == f"{expected}; charset=utf-8"
        assert_no_cookie_or_cors(resp)


def make_app_client():
    import tempfile
    from pathlib import Path
    app, _ = make_app(Path(tempfile.mkdtemp()) / "academy.db")
    return app.test_client()


# ---------------------------------------------------------------------------- the switch
def test_settings_start_on_and_change_only_with_json(env):
    app, _ = env
    client = app.test_client()
    assert client.get("/__solve/settings").get_json() == {"in_app": True}
    # a plain form (what another site could send) is refused and changes nothing
    assert client.post("/__solve/settings", data={"in_app": "false"}).status_code == 415
    assert client.post("/__solve/settings", data="in_app=false",
                       content_type="text/plain").status_code == 415
    assert client.get("/__solve/settings").get_json() == {"in_app": True}
    # JSON without a boolean in_app
    for body in ({}, {"in_app": "false"}, {"in_app": 0}, ["in_app"]):
        assert client.post("/__solve/settings", json=body).status_code == 400
    assert client.get("/__solve/settings").get_json() == {"in_app": True}
    # JSON with a boolean: no CSRF token needed
    resp = client.post("/__solve/settings", json={"in_app": False})
    assert resp.status_code == 204 and resp.data == b""
    assert_no_cookie_or_cors(resp)
    assert_no_cookie_or_cors(client.get("/__solve/settings"))
    assert client.get("/__solve/settings").get_json() == {"in_app": False}
    assert client.post("/__solve/settings", json={"in_app": True}).status_code == 204
    assert client.get("/__solve/settings").get_json() == {"in_app": True}


def test_setting_survives_a_restart(tmp_path):
    db = tmp_path / "academy.db"
    first, _ = make_app(db)
    assert first.test_client().post("/__solve/settings", json={"in_app": False}).status_code == 204
    restarted, _ = make_app(db)                       # a new process on the same store
    assert restarted.test_client().get("/__solve/settings").get_json() == {"in_app": False}


def test_other_solve_paths_are_404(env):
    client = env[0].test_client()
    for path in ("/__solve/", "/__solve/nope", "/__solve/notify.js/x", "/__solve/settings/x"):
        assert client.get(path).status_code == 404, path
    assert client.post("/__solve/notify.js", json={}).status_code == 404


# ---------------------------------------------------------------------------- solves
def test_poller_announces_a_solve_without_any_academy_request(env):
    app, validator = env
    feed = app.extensions["solvefeed"]
    assert feed.poll_once() == []
    solve(validator, LAB, generation=3)
    new = feed.poll_once()
    assert new == [{"lab": LAB, "title": app.extensions["catalog"].get(LAB).title, "generation": 3}]
    assert feed.poll_once() == []                     # announced once
    events = read_events(app, 0.3, headers={"Host": "192.0.2.10:8590"})
    assert events[0] == ("settings", {"in_app": True})
    solved = [d for name, d in events if name == "solved"]
    assert len(solved) == 1
    assert set(solved[0]) == {"lab", "title", "generation", "solved_at", "academy_url"}
    assert solved[0]["lab"] == LAB and solved[0]["generation"] == 3
    assert solved[0]["title"] == app.extensions["catalog"].get(LAB).title
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", solved[0]["solved_at"])
    assert solved[0]["academy_url"] == f"http://192.0.2.10:8590/labs/{LAB}"


def test_academy_url_follows_the_address_used_on_the_nexaflow_origin(env):
    app, validator = env
    solve(validator, LAB, generation=1)
    app.extensions["solvefeed"].poll_once()
    # through the gateway's NexaFlow side: same host, the academy's published port
    events = read_events(app, 0.2, headers={"Host": "192.168.1.7:8580", "X-Solve-Origin": "app"})
    assert [d["academy_url"] for n, d in events if n == "solved"] == [f"http://192.168.1.7:8590/labs/{LAB}"]
    events = read_events(app, 0.2, headers={"Host": "127.0.0.1:8580", "X-Solve-Origin": "app"})
    assert [d["academy_url"] for n, d in events if n == "solved"] == [f"http://127.0.0.1:8590/labs/{LAB}"]


def test_answer_submitted_labs_are_announced_the_same_way(env):
    app, validator = env
    feed = app.extensions["solvefeed"]
    for lab_id in ("ssti-basic-email-preview", "ssti-blind-workflow-notification"):
        if app.extensions["catalog"].get(lab_id) is None:
            pytest.fail(f"{lab_id} missing from the fixture catalogue")
        solve(validator, lab_id, generation=2)
    assert {s["lab"] for s in feed.poll_once()} == {"ssti-basic-email-preview", "ssti-blind-workflow-notification"}


def test_a_new_solve_and_a_switch_change_reach_an_open_stream(env):
    app, validator = env
    feed = app.extensions["solvefeed"]

    def meanwhile():
        solve(validator, LAB, generation=4)
        feed.poll_once()
        feed.set_in_app(False)

    events = read_events(app, 0.8, during=meanwhile)
    names = [n for n, _ in events]
    assert names[0] == "settings" and events[0][1] == {"in_app": True}
    assert ("solved" in names) and ("settings", {"in_app": False}) in events
    assert [d["generation"] for n, d in events if n == "solved"] == [4]


def test_replay_covers_only_the_last_ten_minutes_oldest_first(env):
    app, validator = env
    feed = app.extensions["solvefeed"]
    solve(validator, LAB, generation=1, solved_at=now_iso(-timedelta(minutes=20)))
    solve(validator, "ssti-basic-email-preview", generation=1, solved_at=now_iso(-timedelta(minutes=5)))
    solve(validator, "ci-js-automation-script", generation=1, solved_at=now_iso(-timedelta(minutes=1)))
    feed.poll_once()
    solved = [d["lab"] for n, d in read_events(app, 0.2) if n == "solved"]
    assert solved == ["ssti-basic-email-preview", "ci-js-automation-script"]


def test_a_reset_and_new_solve_is_a_new_generation(env):
    app, validator = env
    feed = app.extensions["solvefeed"]
    solve(validator, LAB, generation=1)
    assert len(feed.poll_once()) == 1
    validator.states[LAB].update(solved=False)
    assert feed.poll_once() == []
    solve(validator, LAB, generation=2)
    assert [s["generation"] for s in feed.poll_once()] == [2]


def test_only_each_labs_current_generation_is_replayed(env):
    app, validator = env
    feed = app.extensions["solvefeed"]
    solve(validator, LAB, generation=1)
    solve(validator, "ssti-basic-email-preview", generation=5)
    feed.poll_once()
    # the invoice lab is reset (generation 2, not solved yet): its earlier solve is history now
    validator.states[LAB].update(solved=False, generation=2)
    feed.poll_once()
    replayed = [(d["lab"], d["generation"]) for n, d in read_events(app, 0.2) if n == "solved"]
    assert replayed == [("ssti-basic-email-preview", 5)]
    solve(validator, LAB, generation=2)
    feed.poll_once()
    replayed = [(d["lab"], d["generation"]) for n, d in read_events(app, 0.2) if n == "solved"]
    assert sorted(replayed) == sorted([(LAB, 2), ("ssti-basic-email-preview", 5)])


def test_a_solve_recorded_by_another_process_reaches_this_stream(tmp_path):
    """Gunicorn runs several workers: the one that polls the validator is not the one holding every stream."""
    db = tmp_path / "academy.db"
    app, _ = make_app(db)                                   # this process holds the stream
    other_process = textwrap.dedent(f"""
        import os, sys, time
        sys.path.insert(0, {str(Path(__file__).resolve().parent.parent)!r})
        from academy.catalog import Catalog
        from academy.solvefeed import SolveFeed
        class Validator:                                    # the validator as the polling worker sees it
            def labs(self):
                return [{{"lab_id": {LAB!r}, "solved": True, "generation": 7,
                          "solved_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}}]
        feed = SolveFeed({str(db)!r}, Catalog({str(FIXTURES / "labs")!r}), Validator(), 8590)
        print("pid", os.getpid(), feed.poll_once())
        """)
    procs = []
    events = read_events(app, 3.0, headers={"Host": "127.0.0.1:8590"},
                         during=lambda: procs.append(subprocess.run([sys.executable, "-c", other_process],
                                                                    capture_output=True, text=True)))
    assert procs and procs[0].returncode == 0, procs and procs[0].stderr
    child_pid = int(procs[0].stdout.split()[1])
    assert child_pid != os.getpid()                          # it really was another process
    assert [(d["lab"], d["generation"]) for n, d in events if n == "solved"] == [(LAB, 7)]


def test_solved_at_is_the_same_in_every_replay(env):
    app, validator = env
    feed = app.extensions["solvefeed"]
    stamp = now_iso(-timedelta(minutes=1))
    solve(validator, LAB, generation=3, solved_at=stamp)
    feed.poll_once()
    # the validator's clock for the solve is kept as recorded, however often (and late) it is replayed
    first = [d["solved_at"] for n, d in read_events(app, 0.2) if n == "solved"]
    validator.states[LAB]["solved_at"] = stamp.replace("Z", ".250000+00:00")
    feed.poll_once()
    second = [d["solved_at"] for n, d in read_events(app, 0.2) if n == "solved"]
    assert first == second == [stamp]


def test_keepalive_comments(env):
    app, _ = env
    app.config["SOLVE_KEEPALIVE_SECONDS"] = 0.1
    events = read_events(app, 0.45)
    assert ("comment", "keepalive") in events


# ---------------------------------------------------------------------------- academy markup
def test_every_page_loads_the_script_after_theme_js(env):
    client = env[0].test_client()
    for path in ("/", "/progress", "/accounts", "/environment", "/docs", f"/labs/{LAB}"):
        html = client.get(path).get_data(as_text=True)
        tag = re.search(r'<script src="/__solve/notify\.js" data-surface="academy"([^>]*) defer></script>', html)
        assert tag, path
        assert html.index("theme.js") < html.index("/__solve/notify.js") < html.index("</head>")
        if path.startswith("/labs/"):
            assert tag.group(1) == f' data-lab="{LAB}"'
        else:
            assert tag.group(1) == ""


def test_switch_and_desktop_button_on_the_lab_page_and_progress_page(env):
    client = env[0].test_client()
    lab = client.get(f"/labs/{LAB}").get_data(as_text=True)
    for part in SWITCH:
        assert part in lab
    # after "Open NexaFlow" and before the rule above "Check your solution"
    assert lab.index("Open NexaFlow ↗</a>") < lab.index("data-solve-switch") < lab.index('<hr class="rule">') \
        < lab.index("Check your solution")
    progress = client.get("/progress").get_data(as_text=True)
    for part in SWITCH:
        assert part in progress
    actions = progress[progress.index('<div class="row actions-row">'):]
    assert actions.index("data-solve-switch") < actions.index("</div>\n\n")


def test_switch_styles_use_tokens_only():
    css = (ACADEMY_PKG / "static" / "academy.css").read_text()
    tail = css[css.index("/* lab-specific */"):]
    assert '.solve-switch .btn[aria-pressed="true"] { background: var(--accent); color: var(--on-accent); ' \
           'border-color: var(--accent); }' in tail
