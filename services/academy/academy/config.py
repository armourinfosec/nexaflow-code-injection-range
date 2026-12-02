"""Runtime configuration of the academy (environment variables only)."""
from __future__ import annotations

import os
import secrets
from dataclasses import dataclass
from pathlib import Path

_PKG_DIR = Path(__file__).resolve().parent
_REPO_ROOT = _PKG_DIR.parent.parent.parent  # services/academy/academy -> app/


def _first_existing(*candidates: Path) -> Path:
    for candidate in candidates:
        if candidate.is_dir():
            return candidate
    return candidates[0]


@dataclass
class Settings:
    secret_key: str
    database_path: Path
    labs_dir: Path
    docs_dir: Path
    sources_dir: Path
    validator_url: str
    academy_token: str
    public_app_url: str
    account_password: str
    validator_timeout: float = 6.0
    reset_timeout: float = 90.0
    # The academy's published port: solve notifications on NexaFlow's origin link back to the academy on the
    # address the learner used and this port (templates/solve-notification.md).
    public_academy_port: int = 8590


def load_settings(**overrides) -> Settings:
    env = os.environ
    settings = Settings(
        secret_key=env.get("SECRET_KEY") or env.get("ACADEMY_SECRET_KEY") or secrets.token_hex(32),
        database_path=Path(env.get("DATABASE_PATH", "/data/academy.db")),
        labs_dir=Path(env["LABS_DIR"]) if env.get("LABS_DIR") else _first_existing(
            Path("/srv/labs"), _REPO_ROOT / "labs"),
        docs_dir=Path(env["DOCS_DIR"]) if env.get("DOCS_DIR") else _first_existing(
            Path("/srv/docs"), _REPO_ROOT / "docs"),
        # Worker sources, for the code view; paths in the manifests are relative to app/.
        sources_dir=Path(env["SOURCES_DIR"]) if env.get("SOURCES_DIR") else _first_existing(
            Path("/srv/sources"), _REPO_ROOT),
        validator_url=env.get("VALIDATOR_URL", "http://validator:7100").rstrip("/"),
        academy_token=env.get("ACADEMY_TOKEN", "nexaflow-local-academy-token"),
        public_app_url=env.get("PUBLIC_APP_URL", "http://127.0.0.1:8580").rstrip("/"),
        account_password=env.get("LAB_ACCOUNT_PASSWORD", "NexaFlow!2026"),
        validator_timeout=float(env.get("VALIDATOR_TIMEOUT", "6")),
        public_academy_port=int(env.get("PUBLIC_ACADEMY_PORT") or 8590),
    )
    for key, value in overrides.items():
        setattr(settings, key, value)
    return settings
