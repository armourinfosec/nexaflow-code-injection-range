"""Worker core: lab state, seeding, mode switching and operation dispatch."""
from __future__ import annotations

import importlib
import json
import os
import re
import secrets
import shutil
import threading
from datetime import datetime, timezone
from pathlib import Path

from . import LAB_MODULES, executor

MODES = ("vulnerable", "secure")
TOKEN_RE = re.compile(r"[0-9a-f]{16,128}")


def utcnow() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Worker:
    def __init__(self, name: str, module: str, state_dir: str | os.PathLike):
        if module not in LAB_MODULES:
            raise SystemExit(f"unknown LAB_MODULE {module!r}")
        self.name = name
        self.module = module
        self.lab = importlib.import_module(f"nexaflow_worker.labs.{module}")
        self.state_dir = Path(state_dir)
        self.state_path = self.state_dir / "state" / "state.json"
        self.token_path = self.state_dir / "secrets" / "node-token"
        self.lock = threading.RLock()
        self.state: dict = {}
        self._load_or_init()

    # ------------------------------------------------------------------ state
    @property
    def lab_id(self) -> str:
        return self.lab.LAB_ID

    def _load_or_init(self) -> None:
        with self.lock:
            try:
                data = json.loads(self.state_path.read_text("utf-8"))
                if data.get("lab_id") == self.lab_id and self.token_path.exists():
                    self.state = data
                    return
            except (OSError, ValueError):
                pass
            self._wipe_and_seed({}, mode="vulnerable", seeded=False)

    def _save(self) -> None:
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state, indent=1), "utf-8")
        os.replace(tmp, self.state_path)

    def _wipe_and_seed(self, seed: dict, mode: str, seeded: bool) -> None:
        self.state_dir.mkdir(parents=True, exist_ok=True)
        for child in list(self.state_dir.iterdir()):
            try:
                if child.is_dir() and not child.is_symlink():
                    shutil.rmtree(child, ignore_errors=True)
                else:
                    child.unlink()
            except OSError:
                pass
        token = seed.get("node_token") or secrets.token_hex(16)
        secret_dir = self.token_path.parent
        secret_dir.mkdir(parents=True, exist_ok=True)
        os.chmod(secret_dir, 0o700)
        self.token_path.write_text(token, "ascii")
        os.chmod(self.token_path, 0o400)
        values = dict(self.lab.default_values()) if hasattr(self.lab, "default_values") else {}
        values.update({k: v for k, v in (seed.get("values") or {}).items() if isinstance(k, str)})
        restarts = int(self.state.get("executor", {}).get("restarts", 0)) if self.state else 0
        self.state = {
            "lab_id": self.lab_id,
            "worker": self.name,
            "mode": mode,
            "seeded": seeded,
            "values": values,
            "last_reset_at": utcnow(),
            "operations": 0,
            "executor": {"restarts": restarts},
        }
        self._save()

    def status(self) -> dict:
        with self.lock:
            return {
                "lab_id": self.lab_id,
                "worker": self.name,
                "mode": self.state["mode"],
                "seeded": bool(self.state["seeded"]),
                "last_reset_at": self.state["last_reset_at"],
                "operations": int(self.state["operations"]),
                "executor": {"restarts": int(self.state["executor"]["restarts"])},
            }

    def reset(self, seed: dict) -> dict:
        if not isinstance(seed, dict):
            raise ValueError("seed must be an object")
        token = seed.get("node_token")
        if token is not None and (not isinstance(token, str) or not TOKEN_RE.fullmatch(token)):
            raise ValueError("node_token must be 16-128 lowercase hex characters")
        values = seed.get("values") or {}
        if not isinstance(values, dict):
            raise ValueError("values must be an object")
        with self.lock:
            mode = self.state.get("mode", "vulnerable")
            self._wipe_and_seed(seed, mode=mode, seeded=True)
            self.state["executor"]["restarts"] += 1     # a fresh executor serves the next request
            self._save()
            return self.status()

    def set_mode(self, mode: str) -> dict:
        if mode not in MODES:
            raise ValueError("mode must be 'vulnerable' or 'secure'")
        with self.lock:
            self.state["mode"] = mode
            self.state["executor"]["restarts"] += 1
            self._save()
            return self.status()

    # ------------------------------------------------------------ operations
    def run_op(self, operation: str, params, context) -> tuple[int, dict]:
        ops = self.lab.OPERATIONS
        if operation not in ops:
            return 404, {"ok": False, "error": "Unknown operation."}
        params = params if isinstance(params, dict) else {}
        with self.lock:
            mode = self.state["mode"]
            values = dict(self.state["values"])
        vulnerable_fn, secure_fn, budget = ops[operation]
        func = vulnerable_fn if mode == "vulnerable" else secure_fn
        ctx = {"mode": mode, "values": values, "state_dir": str(self.state_dir),
               "context": context if isinstance(context, dict) else {}}
        outcome = executor.run(self.module, func, params, ctx, budget)
        with self.lock:
            self.state["operations"] = int(self.state["operations"]) + 1
            if outcome.kind in ("timeout", "crash"):
                self.state["executor"]["restarts"] += 1
            self._save()
        base = {"mode": mode, "elapsed_ms": outcome.elapsed_ms}
        if outcome.kind == "ok":
            return 200, {"ok": True, **base, "result": outcome.result}
        if outcome.kind == "user":
            return 422, {"ok": False, **base, "error": outcome.error}
        if outcome.kind == "timeout":
            return 504, {"ok": False, **base, "error": "The request took too long to process.", "timeout": True}
        return 500, {"ok": False, **base, "error": "The service could not complete the request."}
