#!/usr/bin/env python3
"""NexaFlow Code Injection Range: launcher.

    python3 main.py                       build and start the range in Docker, then open the Academy
    python3 main.py --screenshot out.png  render the Academy's Labs page locally (no Docker, no lab workers,
                                          nothing executed) and save a picture of it
    python3 main.py --self-test out.json  start a disposable copy of the range in Docker, play SSTI-01 the way
                                          a learner does, check the patched build, isolation and reset, write
                                          the results and remove the copy again

INTENTIONALLY VULNERABLE TRAINING ENVIRONMENT. Everything binds to 127.0.0.1. Injected templates and code run
only inside the isolated lab worker containers, never on this computer and never inside NexaFlow itself.
Stop and remove it with ./nexaflow down.
"""
from __future__ import annotations

import argparse
import html
import http.cookiejar
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from pathlib import Path

HERE = Path(__file__).resolve().parent
LAB = "ssti-basic-invoice-note"
ACCOUNT = "marcus.lindqvist"
INVOICE = "INV-2026-0142"


# ----------------------------------------------------------------------------- small HTTP client
class Browser:
    """Cookie-keeping HTTP client (standard library only)."""

    def __init__(self, base: str, headers: dict | None = None):
        self.base = base.rstrip("/")
        self.headers = headers or {}
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))

    def request(self, path: str, data: dict | None = None, json_body: dict | None = None,
                timeout: float = 60) -> tuple[int, str]:
        headers = dict(self.headers)
        body = None
        if json_body is not None:
            body = json.dumps(json_body).encode()
            headers["Content-Type"] = "application/json"
        elif data is not None:
            body = urllib.parse.urlencode(data).encode()
        req = urllib.request.Request(self.base + path, data=body, headers=headers,
                                     method="POST" if body is not None else "GET")
        try:
            with self.opener.open(req, timeout=timeout) as resp:
                return resp.status, resp.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read().decode("utf-8", "replace")

    def get(self, path: str, **kw):
        return self.request(path, **kw)

    def post(self, path: str, data: dict, **kw):
        return self.request(path, data, **kw)


def csrf(page: str) -> str:
    m = (re.search(r'<meta name="csrf-token" content="([^"]+)"', page)
         or re.search(r'name="csrf_token"\s+value="([^"]+)"', page)
         or re.search(r'value="([^"]+)"\s+name="csrf_token"', page))
    if not m:
        raise RuntimeError("no CSRF token on page")
    return html.unescape(m.group(1))


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait_http(url: str, timeout: float) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=3) as resp:
                if resp.status == 200:
                    return True
        except (urllib.error.URLError, OSError):
            pass
        time.sleep(0.5)
    return False


def read_env_file() -> dict:
    env: dict[str, str] = {}
    for name in (".env", ".env.example"):
        path = HERE / name
        if path.is_file():
            for line in path.read_text().splitlines():
                if "=" in line and not line.lstrip().startswith("#"):
                    key, value = line.split("=", 1)
                    env.setdefault(key.strip(), value.strip())
    return env


# ----------------------------------------------------------------------------- --screenshot
SERVER = (
    "import sys\n"
    "from werkzeug.serving import make_server\n"
    "from academy import create_app\n"
    "make_server('127.0.0.1', int(sys.argv[1]), create_app(), threaded=True).serve_forever()\n"
)


def screenshot(out: Path) -> int:
    """Run the Academy on the host (manifests and docs only; the validator is offline, so no lab runs and
    nothing is executed) and capture its Labs page, the page learners start from."""
    out.parent.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix="nexaflow-preview-"))
    port = free_port()
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", SECRET_KEY=secrets.token_hex(16),
               DATABASE_PATH=str(work / "academy.db"), LABS_DIR=str(HERE / "labs"), DOCS_DIR=str(HERE / "docs"),
               SOURCES_DIR=str(HERE), VALIDATOR_URL="http://127.0.0.1:9", VALIDATOR_TIMEOUT="0.5",
               PUBLIC_APP_URL="http://127.0.0.1:8580",
               LAB_ACCOUNT_PASSWORD=read_env_file().get("LAB_ACCOUNT_PASSWORD", "NexaFlow!2026"))
    server = subprocess.Popen([sys.executable, "-c", SERVER, str(port)], cwd=HERE / "services" / "academy",
                              env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    try:
        if not wait_http(f"http://127.0.0.1:{port}/healthz", 60):
            err = server.stderr.read().decode(errors="replace")[-2000:] if server.poll() is not None else ""
            print(f"Academy preview did not start (needs Python packages flask, pyyaml, markdown). {err}",
                  file=sys.stderr)
            return 1
        url = f"http://127.0.0.1:{port}/"
        ok = _capture(url, out, work) or _capture_cli(url, out, work)
        if not ok or not out.exists() or out.stat().st_size < 10_000:
            print("screenshot FAILED", file=sys.stderr)
            return 1
        print(f"screenshot saved to {out}")
        return 0
    finally:
        server.terminate()
        try:
            server.wait(10)
        except subprocess.TimeoutExpired:
            server.kill()
        shutil.rmtree(work, ignore_errors=True)


def _capture(url: str, out: Path, work: Path) -> bool:
    node = shutil.which("node")
    if not node:
        return False
    # The reference pictures show the default light theme; pin it so the OS dark setting does not change it.
    plan = {"width": 1280, "height": 800, "colorScheme": "light", "shots": [{"url": url, "out": str(out)}]}
    plan_file = work / "plan.json"
    plan_file.write_text(json.dumps(plan))
    result = subprocess.run([node, str(HERE / "tools" / "capture.mjs"), "--plan", str(plan_file)],
                            capture_output=True, text=True, timeout=120)
    if result.returncode != 0:
        print(result.stderr.strip(), file=sys.stderr)
    return result.returncode == 0


def _capture_cli(url: str, out: Path, work: Path) -> bool:
    for name in ("chromium", "chromium-browser", "google-chrome", "google-chrome-stable", "chrome", "msedge"):
        browser = shutil.which(name)
        if browser:
            subprocess.run([browser, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--no-first-run",
                            "--blink-settings=preferredColorScheme=1", f"--user-data-dir={work / 'chrome'}",
                            "--window-size=1280,800", f"--screenshot={out}", url],
                           capture_output=True, timeout=120)
            return out.exists()
    return False


# ----------------------------------------------------------------------------- --self-test
SELFTEST_PROJECT = "nexaflow-codeinj-selftest"


class Isolated:
    """A disposable copy of the range: own project, networks, volumes and random localhost ports."""

    def __init__(self):
        saved = read_env_file()
        self.env = dict(os.environ)
        self.env.update({k: v for k, v in saved.items() if k in ("LAB_ACCOUNT_PASSWORD", "BUILD_NETWORK")})
        self.env.update({
            "EDGE_SUBNET": "172.30.70.0/24", "FRONT_SUBNET": "172.30.71.0/24", "CORE_SUBNET": "172.30.72.0/24",
            "LABNET_SUBNET": "172.30.73.0/24", "APP_PORT": "", "DASHBOARD_PORT": "", "BIND_ADDRESS": "127.0.0.1",
        })
        for key in ("WEB_SECRET_KEY", "ACADEMY_SECRET_KEY", "SERVICE_KEY", "OBSERVER_TOKEN", "ACADEMY_TOKEN",
                    "LAB_CONTROL_TOKEN", "DB_ADMIN_PASSWORD", "DB_APP_PASSWORD"):
            self.env[key] = secrets.token_hex(16)
        self.password = self.env.get("LAB_ACCOUNT_PASSWORD", "NexaFlow!2026")

    def compose(self, *args: str, timeout: float = 1800) -> subprocess.CompletedProcess:
        return subprocess.run(["docker", "compose", "-p", SELFTEST_PROJECT, *args], cwd=HERE, env=self.env,
                              capture_output=True, text=True, timeout=timeout)

    def port(self, service: str, inner: int) -> str:
        result = self.compose("port", service, str(inner), timeout=30)
        return "http://" + result.stdout.strip().splitlines()[-1].replace("0.0.0.0", "127.0.0.1")


def self_test(out: Path) -> int:
    steps: list[dict] = []

    def record(step: str, passed: bool, detail: str):
        steps.append({"step": step, "passed": bool(passed), "detail": detail})
        print(f"[{'PASS' if passed else 'FAIL'}] {step}: {detail}")

    def write():
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps({"version": 1, "steps": steps}, indent=2))

    if not shutil.which("docker"):
        for step in ("start", "move", "act", "hud"):
            record(step, False, "Docker is required: lab templates and code only ever run inside isolated containers")
        write()
        return 1

    iso = Isolated()
    iso.compose("down", "--volumes", "--remove-orphans", timeout=180)
    try:
        started = time.time()
        build = iso.compose("build")
        up = iso.compose("up", "-d", "--wait", "--wait-timeout", "300") if build.returncode == 0 else build
        if up.returncode != 0:
            record("start", False, "environment did not start: " + (up.stderr or up.stdout).strip()[-400:])
            for step in ("move", "act", "hud"):
                record(step, False, "skipped: environment did not start")
            write()
            return 1
        services = [s for s in iso.compose("ps", "--services", "--status", "running", timeout=60).stdout.split() if s]
        record("start", True, f"{len(services)} containers running and healthy after {time.time() - started:.0f} s "
                              "(gateway, NexaFlow, jobs, PostgreSQL, Academy, validator, 46 lab workers)")
        app, academy = Browser(iso.port("gateway", 8080)), Browser(iso.port("gateway", 8090))
        _run_steps(app, academy, iso.password, record)
    except Exception as exc:  # report, never crash without a result file
        record("error", False, f"{type(exc).__name__}: {exc}")
    finally:
        iso.compose("down", "--volumes", "--remove-orphans", timeout=300)
        for required in ("move", "act", "hud"):
            if not any(s["step"] == required for s in steps):
                record(required, False, "not reached")
        write()
    return 0 if all(s["passed"] for s in steps) else 1


def _academy_post(academy: Browser, path: str, data: dict | None = None) -> str:
    _, page = academy.get(f"/labs/{LAB}")
    _, result = academy.post(path, {**(data or {}), "csrf_token": csrf(page)})
    return result


def _lab_status(academy: Browser) -> dict:
    _, body = academy.get(f"/api/labs/{LAB}/status")
    try:
        return json.loads(body)
    except ValueError:
        return {}


def _wait_solved(academy: Browser, timeout: float = 20) -> dict:
    deadline, state = time.time() + timeout, {}
    while time.time() < deadline:
        state = _lab_status(academy)
        if state.get("solved"):
            break
        time.sleep(1)
    return state


def _operands(academy: Browser) -> tuple[int, int]:
    state = _lab_status(academy)
    a, b = (state.get("challenge") or {}).get("operands") or (0, 0)
    return int(a), int(b)


def _preview(app: Browser, note: str) -> str:
    _, page = app.get(f"/invoices/{INVOICE}")
    _, result = app.post(f"/invoices/{INVOICE}/preview", {"customer_note": note, "csrf_token": csrf(page)})
    return html.unescape(result)


def _run_steps(app: Browser, academy: Browser, password: str, record) -> None:
    # move: sign in and move through NexaFlow like a finance user
    _, login = app.get("/login")
    app.post("/login", {"username": ACCOUNT, "password": password, "csrf_token": csrf(login)})
    pages = ["/dashboard", "/customers", "/invoices", f"/invoices/{INVOICE}", "/documents", "/reports",
             "/workflows", "/approvals", "/pricing/rules", "/analytics"]
    visited = [p for p in pages if app.get(p)[0] == 200]
    signed_in = "Sign out" in app.get("/dashboard")[1]
    record("move", signed_in and len(visited) == len(pages),
           f"signed in as {ACCOUNT} and opened {len(visited)}/{len(pages)} NexaFlow pages")

    # act: the core loop — exploit SSTI-01 through the invoice note and get it validated
    _academy_post(academy, f"/labs/{LAB}/mode", {"mode": "vulnerable"})
    _academy_post(academy, f"/labs/{LAB}/reset")
    a, b = _operands(academy)
    legit = _preview(app, "Thank you for your order. Deliveries for December ship from the Bristol hub.")
    attack = _preview(app, "{{%d*%d}}" % (a, b))
    state = _wait_solved(academy)
    legit_ok = "Bristol hub" in legit
    computed = str(a * b) in attack
    record("act", legit_ok and computed and bool(state.get("solved")),
           f"note preview worked ({legit_ok}); the injected expression {{{{{a}*{b}}}}} rendered as "
           f"{a * b if computed else 'nothing'}; Academy solved={state.get('solved')} "
           f"({((state.get('evidence') or [{}])[-1]).get('summary', '-')})")

    # hud: the information the person relies on is on screen
    dashboard = app.get("/dashboard")[1]
    tiles = [label for label in ("Open invoices", "Overdue", "Approvals") if label.lower() in dashboard.lower()]
    _, catalog = academy.get("/")
    progress = re.search(r"<strong>(\d+) / (\d+)</strong>", catalog)
    cards = catalog.count('class="card lab-card')
    record("hud", len(tiles) == 3 and bool(progress) and progress.group(1) == "1" and cards == 46,
           f"NexaFlow dashboard tiles {tiles}; Academy shows "
           f"{progress.group(1) + ' / ' + progress.group(2) if progress else 'no'} labs solved and {cards} lab cards")

    # secure: the same payload against the patched build
    _academy_post(academy, f"/labs/{LAB}/mode", {"mode": "secure"})
    _academy_post(academy, f"/labs/{LAB}/reset")
    a, b = _operands(academy)
    blocked = _preview(app, "{{%d*%d}}" % (a, b))
    still = _preview(app, "Thank you for your order.")
    time.sleep(1.5)
    secure_state = _lab_status(academy)
    record("secure", str(a * b) not in blocked and "{{%d*%d}}" % (a, b) in blocked
           and not secure_state.get("solved") and "Thank you for your order." in still,
           "the patched build printed the expression literally, the lab stayed unsolved and the note still worked")

    # reset: the Academy restores the lab and goes back to the vulnerable build
    _academy_post(academy, f"/labs/{LAB}/mode", {"mode": "vulnerable"})
    _academy_post(academy, f"/labs/{LAB}/reset")
    final = _lab_status(academy)
    record("reset", not final.get("solved") and final.get("mode") == "vulnerable",
           "Reset lab cleared the completion and the lab is back on the vulnerable build")


# ----------------------------------------------------------------------------- default: start the range
def start() -> int:
    script = HERE / "nexaflow"
    if os.name == "nt" or not shutil.which("bash"):
        print("Use Docker Compose directly: docker compose up -d --build  (see docs/installation.md)")
        return 2
    code = subprocess.call(["bash", str(script), "up"], cwd=HERE)
    if code == 0:
        port = read_env_file().get("DASHBOARD_PORT", "8590") or "8590"
        webbrowser.open(f"http://127.0.0.1:{port}")
        print("Stop and remove the environment with: ./nexaflow down")
    return code


def main() -> int:
    parser = argparse.ArgumentParser(
        description="NexaFlow Code Injection Range: server-side template and code injection training (intentionally vulnerable)")
    parser.add_argument("--screenshot", metavar="FILE.png", help="save a picture of the Academy Labs page and exit")
    parser.add_argument("--self-test", dest="self_test", metavar="FILE.json", help="run the automated self-test and exit")
    args = parser.parse_args()
    if args.screenshot:
        return screenshot(Path(args.screenshot).resolve())
    if args.self_test:
        return self_test(Path(args.self_test).resolve())
    return start()


if __name__ == "__main__":
    sys.exit(main())
