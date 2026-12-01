"""Runtime configuration of the validator (environment variables only)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

_PKG_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _PKG_DIR.parent.parent.parent  # services/validator/validator -> app/


def worker_key_env(worker: str) -> str:
    """render-invoice -> WORKER_KEY_RENDER_INVOICE"""
    return "WORKER_KEY_" + worker.upper().replace("-", "_")


@dataclass
class Settings:
    database_path: Path
    labs_dir: Path
    academy_token: str
    observer_token: str
    lab_control_token: str
    web_internal_url: str
    web_health_url: str
    worker_url_template: str = "http://{name}:8700"
    worker_keys: dict = field(default_factory=dict)
    worker_timeout: float = 4.0
    reset_timeout: float = 20.0
    restore_timeout: float = 60.0
    reconcile_interval: float = 5.0

    def worker_url(self, name: str) -> str:
        return self.worker_url_template.format(name=name).rstrip("/")

    def worker_key(self, name: str) -> str:
        if name in self.worker_keys:
            return self.worker_keys[name]
        return os.environ.get(worker_key_env(name), "")


def _labs_dir() -> Path:
    if os.environ.get("LABS_DIR"):
        return Path(os.environ["LABS_DIR"])
    for candidate in (Path("/srv/labs"), _REPO_ROOT / "labs"):
        if candidate.is_dir():
            return candidate
    return Path("/srv/labs")


def load_settings(**overrides) -> Settings:
    env = os.environ
    settings = Settings(
        database_path=Path(env.get("DATABASE_PATH", "/data/validator.db")),
        labs_dir=_labs_dir(),
        academy_token=env.get("ACADEMY_TOKEN", "nexaflow-local-academy-token"),
        observer_token=env.get("OBSERVER_TOKEN", "nexaflow-local-observer-token"),
        lab_control_token=env.get("LAB_CONTROL_TOKEN", "nexaflow-local-control-token"),
        web_internal_url=env.get("WEB_INTERNAL_URL", "http://web:9000").rstrip("/"),
        web_health_url=env.get("WEB_HEALTH_URL", "http://web:8000/healthz"),
        worker_url_template=env.get("WORKER_URL_TEMPLATE", "http://{name}:8700"),
        worker_timeout=float(env.get("WORKER_TIMEOUT", "4")),
        reconcile_interval=float(env.get("RECONCILE_INTERVAL", "5")),
    )
    for key, value in overrides.items():
        setattr(settings, key, value)
    return settings
