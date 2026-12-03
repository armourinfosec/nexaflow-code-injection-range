"""The launcher's address switch: `./nexaflow up [address]` (standard library only).

Runs a copy of the launcher in a temporary folder with stub `docker`, `curl` and `ss` commands on PATH, so
nothing is built or started: the stubs record every call together with the BIND_ADDRESS it saw. The real
compose file is also resolved with `docker compose config` (when Docker is available) to check where the
gateway publishes and which URL the Academy links to.

    python3 -m unittest discover -s tests/launcher -v
"""
from __future__ import annotations

import ipaddress
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

APP = Path(__file__).resolve().parents[2]

STUB_DOCKER = r"""#!/usr/bin/env bash
printf 'docker %s | BIND_ADDRESS=%s\n' "$*" "${BIND_ADDRESS-<unset>}" >> "$STUB_LOG"
case "$*" in
  "version --format"*) echo 28.5.2 ;;
  "compose version"*) echo "Docker Compose version v2.40.3" ;;
  *"port gateway 8080"*) [ -n "${STUB_RUNNING-}" ] && echo "${STUB_RUNNING}:8580" || echo "${STUB_UP_ADDR-}${STUB_UP_ADDR:+:8580}" ;;
  *"port gateway 8090"*) [ -n "${STUB_RUNNING-}" ] && echo "${STUB_RUNNING}:8590" || echo "${STUB_UP_ADDR-}${STUB_UP_ADDR:+:8590}" ;;
  *" ps -q "*) echo stub-container ;;
  "inspect "*) echo healthy ;;
esac
exit 0
"""
STUB_CURL = r"""#!/usr/bin/env bash
printf 'curl %s\n' "$*" >> "$STUB_LOG"
exit 0
"""
STUB_SS = "#!/usr/bin/env bash\nexit 0\n"

BASE_ENV = ("BIND_ADDRESS=127.0.0.1\nAPP_PORT=8580\nDASHBOARD_PORT=8590\nLAB_ACCOUNT_PASSWORD=NexaFlow!2026\n"
            "WEB_SECRET_KEY=0123456789abcdef\n")
# Every internal secret of .env.example: a complete .env, so `ensure_env` has nothing to add and the file must stay
# byte for byte the same.
SECRET_KEYS = [line.split("=", 1)[0] for line in (APP / ".env.example").read_text().splitlines()
               if line.endswith("=change-me")]
ENV_TEXT = BASE_ENV + "".join(f"{key}=fixed-{key.lower()}\n" for key in SECRET_KEYS if key != "WEB_SECRET_KEY")


def local_ipv4s() -> list[str]:
    try:
        out = subprocess.run(["ip", "-4", "-o", "addr", "show"], capture_output=True, text=True).stdout
    except FileNotFoundError:
        return []
    return [line.split()[3].split("/")[0] for line in out.splitlines() if len(line.split()) > 3]


def lan_address() -> str | None:
    for addr in local_ipv4s():
        if not ipaddress.ip_address(addr).is_loopback:
            return addr
    return None


def foreign_address() -> str:
    mine = set(local_ipv4s())
    for candidate in ("203.0.113.7", "198.51.100.23", "192.0.2.45"):   # documentation ranges
        if candidate not in mine:
            return candidate
    raise unittest.SkipTest("every documentation address is configured here")


class Launcher:
    """A throwaway copy of the launcher with stubbed tools."""

    def __init__(self, with_env: bool = True):
        self.dir = Path(tempfile.mkdtemp(prefix="nexaflow-launcher-"))
        for name in ("nexaflow", "docker-compose.yml", ".env.example"):
            shutil.copy2(APP / name, self.dir / name)
        if with_env:
            (self.dir / ".env").write_text(ENV_TEXT)
        self.bin = self.dir / "stub-bin"
        self.bin.mkdir()
        for name, text in (("docker", STUB_DOCKER), ("curl", STUB_CURL), ("ss", STUB_SS)):
            path = self.bin / name
            path.write_text(text)
            path.chmod(0o755)
        self.log = self.dir / "calls.log"
        self.log.write_text("")

    def run(self, *args: str, **env: str) -> subprocess.CompletedProcess:
        environ = {k: v for k, v in os.environ.items() if k not in ("BIND_ADDRESS", "APP_PORT", "DASHBOARD_PORT")}
        environ.update(PATH=f"{self.bin}:{os.environ['PATH']}", STUB_LOG=str(self.log), **env)
        return subprocess.run(["bash", str(self.dir / "nexaflow"), *args], cwd=self.dir, env=environ,
                              capture_output=True, text=True, timeout=120)

    def calls(self) -> list[str]:
        return self.log.read_text().splitlines()

    def env_text(self) -> str | None:
        env = self.dir / ".env"
        return env.read_text() if env.exists() else None

    def cleanup(self) -> None:
        shutil.rmtree(self.dir, ignore_errors=True)


def compose_up_calls(calls: list[str]) -> list[str]:
    return [c for c in calls if c.startswith("docker compose up")]


class AddressSwitchTest(unittest.TestCase):
    def setUp(self):
        self.launcher = Launcher()

    def tearDown(self):
        self.launcher.cleanup()

    # ------------------------------------------------------------------ no address: loopback, as before
    def test_up_without_address_binds_loopback(self):
        r = self.launcher.run("up", STUB_UP_ADDR="127.0.0.1")
        self.assertEqual(r.returncode, 0, r.stderr)
        ups = compose_up_calls(self.launcher.calls())
        self.assertEqual(len(ups), 1, self.launcher.calls())
        self.assertTrue(ups[0].endswith("BIND_ADDRESS=127.0.0.1"), ups[0])
        curls = [c for c in self.launcher.calls() if c.startswith("curl")]
        self.assertTrue(curls and all("http://127.0.0.1:" in c for c in curls), curls)
        self.assertIn("http://127.0.0.1:8580", r.stdout)
        self.assertNotIn("reachable by every machine", r.stdout)
        self.assertEqual(self.launcher.env_text(), ENV_TEXT)

    def test_loopback_spellings_bind_loopback(self):
        for spelling in ("127.0.0.1", "localhost"):
            with self.subTest(spelling=spelling):
                self.launcher.log.write_text("")
                r = self.launcher.run("up", spelling, STUB_UP_ADDR="127.0.0.1")
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertTrue(compose_up_calls(self.launcher.calls())[0].endswith("BIND_ADDRESS=127.0.0.1"))
                self.assertEqual(self.launcher.env_text(), ENV_TEXT)

    def test_up_without_address_returns_to_loopback_even_if_the_shell_has_one(self):
        r = self.launcher.run("up", STUB_UP_ADDR="127.0.0.1", BIND_ADDRESS="10.9.8.7")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(compose_up_calls(self.launcher.calls())[0].endswith("BIND_ADDRESS=127.0.0.1"))

    # ------------------------------------------------------------------ bad addresses: refused, nothing started
    def test_bad_addresses_are_refused_before_anything_starts(self):
        for bad in ("0.0.0.0", "999.1.1.1", "example.com", foreign_address(), "1.2.3", "01.2.3.4", "::1",
                    "192.168.1.7/24"):
            with self.subTest(address=bad):
                self.launcher.log.write_text("")
                r = self.launcher.run("up", bad)
                self.assertEqual(r.returncode, 2, (bad, r.stdout, r.stderr))
                self.assertEqual(len(r.stderr.strip().splitlines()), 1, r.stderr)
                self.assertEqual(self.launcher.calls(), [], "something ran before the address was checked")
                self.assertEqual(self.launcher.env_text(), ENV_TEXT)

    def test_refusal_does_not_create_env(self):
        launcher = Launcher(with_env=False)
        try:
            r = launcher.run("up", "0.0.0.0")
            self.assertEqual(r.returncode, 2)
            self.assertIsNone(launcher.env_text())
            self.assertEqual(launcher.calls(), [])
        finally:
            launcher.cleanup()

    # ------------------------------------------------------------------ a LAN address: for this run only
    def test_lan_address_is_used_for_this_run_only(self):
        lan = lan_address()
        if not lan:
            self.skipTest("this machine has no non-loopback IPv4 address")
        r = self.launcher.run("up", lan, STUB_UP_ADDR=lan)
        self.assertEqual(r.returncode, 0, r.stderr)
        ups = compose_up_calls(self.launcher.calls())
        self.assertTrue(ups[0].endswith(f"BIND_ADDRESS={lan}"), ups[0])
        curls = [c for c in self.launcher.calls() if c.startswith("curl")]
        self.assertTrue(curls and all(f"http://{lan}:" in c for c in curls), curls)
        self.assertIn(f"http://{lan}:8580", r.stdout)
        self.assertIn(f"http://{lan}:8590", r.stdout)
        self.assertIn("reachable by every machine", r.stdout)
        self.assertIn("./nexaflow up (no address)", r.stdout)
        self.assertEqual(self.launcher.env_text(), ENV_TEXT, ".env must never receive the address")
        for name in ("docker-compose.yml", ".env.example"):
            self.assertEqual((self.launcher.dir / name).read_bytes(), (APP / name).read_bytes())

    # ------------------------------------------------------------------ commands on a running range
    def test_status_and_reset_use_the_running_address(self):
        r = self.launcher.run("status", STUB_RUNNING="192.0.2.10")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("http://192.0.2.10:8580", r.stdout)
        self.assertIn("http://192.0.2.10:8590", r.stdout)
        self.launcher.log.write_text("")
        self.launcher.run("reset", "ssti-basic-invoice-note", STUB_RUNNING="192.0.2.10")
        recreate = [c for c in self.launcher.calls() if "--force-recreate" in c]
        self.assertTrue(recreate and recreate[0].endswith("BIND_ADDRESS=192.0.2.10"), self.launcher.calls())
        self.assertEqual(self.launcher.env_text(), ENV_TEXT)

    def test_test_copy_stays_on_loopback(self):
        r = self.launcher.run("test", BIND_ADDRESS="10.9.8.7")
        iso_up = [c for c in self.launcher.calls() if "-p nexaflow-codeinj-test up" in c]
        self.assertEqual(len(iso_up), 1, (r.stdout[-800:], self.launcher.calls()))
        self.assertTrue(iso_up[0].endswith("BIND_ADDRESS=127.0.0.1"), iso_up[0])

    def test_help_shows_the_address(self):
        r = self.launcher.run("help")
        self.assertIn("up [address]", r.stdout)


class MissingSecretsTest(unittest.TestCase):
    """An existing .env gets the internal secrets it lacks (e.g. a new lab worker's key); nothing else changes."""

    def test_missing_secrets_are_appended_with_random_values(self):
        missing = [k for k in SECRET_KEYS if k.startswith("WORKER_KEY_API_")] + ["SERVICE_KEY"]
        self.assertTrue(len(missing) >= 2, SECRET_KEYS)
        kept = [line for line in ENV_TEXT.splitlines() if line.split("=", 1)[0] not in missing]
        original = "\n".join(kept)                     # no newline at the end of the last line
        launcher = Launcher()
        try:
            (launcher.dir / ".env").write_text(original)
            r = launcher.run("status")
            self.assertEqual(r.returncode, 0, r.stderr)
            text = launcher.env_text()
            self.assertTrue(text.startswith(original + "\n"), "existing lines must not change")
            added = dict(line.split("=", 1) for line in text[len(original) + 1:].splitlines())
            self.assertEqual(sorted(added), sorted(missing))
            for value in added.values():
                self.assertRegex(value, r"^[0-9a-f]{48}$")
            self.assertEqual(len(set(added.values())), len(added), "every secret gets its own value")
            launcher.run("status")
            self.assertEqual(launcher.env_text(), text, "a second run adds nothing")
        finally:
            launcher.cleanup()

    def test_a_complete_env_is_left_alone(self):
        launcher = Launcher()
        try:
            self.assertEqual(launcher.run("status").returncode, 0)
            self.assertEqual(launcher.env_text(), ENV_TEXT)
        finally:
            launcher.cleanup()

    def test_secrets_never_overwrite_existing_values(self):
        launcher = Launcher()
        try:
            text = ENV_TEXT.replace("SERVICE_KEY=fixed-service_key\n", "SERVICE_KEY=change-me\n")
            (launcher.dir / ".env").write_text(text)
            launcher.run("status")
            self.assertEqual(launcher.env_text(), text)
        finally:
            launcher.cleanup()


@unittest.skipUnless(shutil.which("docker"), "docker is not installed")
class ComposeResolutionTest(unittest.TestCase):
    """The real compose file: the default stays on loopback and the Academy links follow the bound address."""

    def config(self, **env: str) -> dict:
        environ = {k: v for k, v in os.environ.items() if k not in ("BIND_ADDRESS", "APP_PORT", "DASHBOARD_PORT")}
        environ.update(env)
        out = subprocess.run(["docker", "compose", "--env-file", "/dev/null", "config", "--format", "json"],
                             cwd=APP, env=environ, capture_output=True, text=True, check=True).stdout
        return json.loads(out)

    def published(self, cfg: dict) -> set[tuple[str, str]]:
        return {(p.get("host_ip", ""), str(p.get("published")))
                for name, svc in cfg["services"].items() for p in svc.get("ports") or []}

    def test_default_is_loopback(self):
        cfg = self.config()
        self.assertEqual(self.published(cfg), {("127.0.0.1", "8580"), ("127.0.0.1", "8590")})
        self.assertEqual(cfg["services"]["academy"]["environment"]["PUBLIC_APP_URL"], "http://127.0.0.1:8580")
        published_by = {n for n, s in cfg["services"].items() if s.get("ports")}
        self.assertEqual(published_by, {"gateway"})

    def test_bound_address_reaches_ports_and_academy_links(self):
        cfg = self.config(BIND_ADDRESS="192.0.2.10")
        self.assertEqual(self.published(cfg), {("192.0.2.10", "8580"), ("192.0.2.10", "8590")})
        self.assertEqual(cfg["services"]["academy"]["environment"]["PUBLIC_APP_URL"], "http://192.0.2.10:8580")


if __name__ == "__main__":
    unittest.main()
