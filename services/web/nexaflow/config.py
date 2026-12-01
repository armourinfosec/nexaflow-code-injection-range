"""Runtime configuration, read from the environment."""
from __future__ import annotations

import os
from datetime import timedelta

APP_VERSION = "8.4.2"
APP_BUILD = "2611.3"

LAB_ACCOUNTS = ("dana.okafor", "marcus.lindqvist", "tom.becker", "leo.martins", "priya.raman", "aisha.khan",
                "elena.rossi")

PUBLIC_PORT = 8000
INTERNAL_PORT = 9000


def load_config() -> dict:
    return {
        "SECRET_KEY": os.environ.get("WEB_SECRET_KEY", "nexaflow-local-web-secret"),
        "DATABASE_URL": os.environ.get("DATABASE_URL",
                                       "postgresql://nexaflow_app:nexaflow-local-db-password@db:5432/nexaflow"),
        "LAB_ACCOUNT_PASSWORD": os.environ.get("LAB_ACCOUNT_PASSWORD", "NexaFlow!2026"),
        "SERVICE_KEY": os.environ.get("SERVICE_KEY", "nexaflow-local-service-key"),
        "OBSERVER_TOKEN": os.environ.get("OBSERVER_TOKEN", "nexaflow-local-observer-token"),
        "LAB_CONTROL_TOKEN": os.environ.get("LAB_CONTROL_TOKEN", "nexaflow-local-control-token"),
        "VALIDATOR_URL": os.environ.get("VALIDATOR_URL", "http://validator:7100"),
        "WORKER_URL_TEMPLATE": os.environ.get("WORKER_URL_TEMPLATE", "http://{name}:8700"),
        "SESSION_COOKIE_NAME": "nf_session",
        "SESSION_COOKIE_HTTPONLY": True,
        "SESSION_COOKIE_SAMESITE": "Lax",
        "PERMANENT_SESSION_LIFETIME": timedelta(hours=8),
        "MAX_CONTENT_LENGTH": 256 * 1024,
        "PAGE_SIZE": 25,
    }
