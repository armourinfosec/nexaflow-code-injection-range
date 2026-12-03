"""Which secrets the validator is given, read from the real compose file with `docker compose config`.

The validator checks NexaFlow's observations (OBSERVER_TOKEN), answers the Academy (ACADEMY_TOKEN), asks NexaFlow
to reset lab data (LAB_CONTROL_TOKEN) and seeds, switches and resets each lab worker with that worker's own control
key (WORKER_KEY_<NAME>). It never calls a worker operation, so it must not hold the service key that NexaFlow uses
for those calls (SERVICE_KEY), nor any session, database or account secret.

    python3 -m unittest discover -s tests/launcher -v
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import unittest
from pathlib import Path

APP = Path(__file__).resolve().parents[2]
CONFIG = APP / "services" / "validator" / "validator" / "config.py"

SECRET_NAMES = {"SERVICE_KEY", "OBSERVER_TOKEN", "LAB_CONTROL_TOKEN", "ACADEMY_TOKEN", "WEB_SECRET_KEY",
                "ACADEMY_SECRET_KEY", "DB_ADMIN_PASSWORD", "DB_APP_PASSWORD", "DATABASE_URL", "POSTGRES_PASSWORD",
                "LAB_ACCOUNT_PASSWORD", "WORKER_CONTROL_KEY"}


def is_secret(name: str) -> bool:
    return name in SECRET_NAMES or name.startswith("WORKER_KEY_")


@unittest.skipUnless(shutil.which("docker"), "docker is not installed")
class ValidatorSecretsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        environ = {k: v for k, v in os.environ.items() if not is_secret(k)}
        out = subprocess.run(["docker", "compose", "--env-file", "/dev/null", "config", "--format", "json"],
                             cwd=APP, env=environ, capture_output=True, text=True, check=True).stdout
        cls.services = json.loads(out)["services"]

    def secrets_of(self, service: str) -> set[str]:
        return {name for name in (self.services[service].get("environment") or {}) if is_secret(name)}

    def worker_keys(self) -> set[str]:
        names = {svc["environment"]["WORKER_NAME"] for svc in self.services.values()
                 if "WORKER_NAME" in (svc.get("environment") or {})}
        return {"WORKER_KEY_" + name.upper().replace("-", "_") for name in names}

    def test_validator_does_not_hold_the_service_key(self):
        self.assertNotIn("SERVICE_KEY", self.secrets_of("validator"))

    def test_validator_holds_exactly_the_secrets_it_uses(self):
        expected = {"OBSERVER_TOKEN", "ACADEMY_TOKEN", "LAB_CONTROL_TOKEN"} | self.worker_keys()
        self.assertEqual(len(self.worker_keys()), 62)
        self.assertEqual(self.secrets_of("validator"), expected)

    def test_validator_code_reads_no_service_key(self):
        source = "\n".join(p.read_text(encoding="utf-8") for p in CONFIG.parent.glob("*.py"))
        self.assertNotRegex(source, re.compile(r"SERVICE_KEY|X-NexaFlow-Service-Key", re.I))
        for name in ("OBSERVER_TOKEN", "ACADEMY_TOKEN", "LAB_CONTROL_TOKEN"):
            self.assertIn(f'"{name}"', CONFIG.read_text(encoding="utf-8"))

    def test_nexaflow_and_the_workers_keep_the_service_key(self):
        holders = {name for name, svc in self.services.items() if "SERVICE_KEY" in (svc.get("environment") or {})}
        workers = {name for name, svc in self.services.items() if "WORKER_NAME" in (svc.get("environment") or {})}
        self.assertEqual(holders, {"web", "jobs"} | workers)


if __name__ == "__main__":
    unittest.main()
