from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from nexaflow_worker import executor  # noqa: E402
from nexaflow_worker.core import Worker  # noqa: E402

STATE_DIR = os.environ.get("WORKER_STATE_DIR", "/srv/worker")
TOKEN = "5f0c2a9e7b14d3c68a91e2f40b7d6c35"


@pytest.fixture(scope="session", autouse=True)
def fork_server():
    executor.start()
    yield


@pytest.fixture
def make_worker():
    def _make(module: str, mode: str = "vulnerable", values: dict | None = None) -> Worker:
        worker = Worker(f"test-{module.replace('_', '-')}", module, STATE_DIR)
        worker.reset({"node_token": TOKEN, "values": values or {}})
        worker.set_mode(mode)
        return worker
    return _make


def run(worker: Worker, operation: str, params: dict) -> tuple[int, dict]:
    return worker.run_op(operation, params, {"actor": "test", "request_ref": "T-1", "trigger": "interactive"})
