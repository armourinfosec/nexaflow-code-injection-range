"""Per-reset credentials and stored records for the services that issue their own secrets.

Some NexaFlow services hold credentials of their own (an OAuth client secret, a signing key, a service
account password). They are derived from the worker's node token, so they change at every reset and nobody
can work them out from outside: HMAC-SHA256(node token, label), shown as hex. Knowing one never reveals the
node token or another credential.

Records a service keeps between requests (uploaded templates, imported automations) live in the worker's
state directory, which is wiped at every reset.
"""
from __future__ import annotations

import fcntl
import hashlib
import hmac
import json
import os
import secrets
from pathlib import Path


def node_token(state_dir: str) -> str:
    return (Path(state_dir) / "secrets" / "node-token").read_text("ascii").strip()


def derive(state_dir: str, label: str, length: int = 24) -> str:
    """A credential of this service for the current reset (hex, `length` characters)."""
    return hmac.new(node_token(state_dir).encode(), label.encode(), hashlib.sha256).hexdigest()[:length]


def same(supplied, expected: str) -> bool:
    """Constant-time comparison of a presented credential with the expected one."""
    return isinstance(supplied, str) and bool(expected) and hmac.compare_digest(supplied.strip().encode(),
                                                                              expected.encode())


def sign(key: str, body: str) -> str:
    return hmac.new(key.encode(), body.encode("utf-8"), hashlib.sha256).hexdigest()


class RecordStore:
    """A small JSON list of records in the worker's state directory, safe across concurrent requests."""

    def __init__(self, state_dir: str, name: str, prefix: str, limit: int = 50):
        self.path = Path(state_dir) / "records" / f"{name}.json"
        self.prefix = prefix
        self.limit = limit

    def _locked(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(str(self.path) + ".lock", os.O_RDWR | os.O_CREAT, 0o600)
        handle = os.fdopen(fd, "r+")
        fcntl.flock(handle, fcntl.LOCK_EX)
        return handle

    def _read(self) -> list[dict]:
        try:
            data = json.loads(self.path.read_text("utf-8"))
        except (OSError, ValueError):
            return []
        return data if isinstance(data, list) else []

    def all(self) -> list[dict]:
        with self._locked():
            return self._read()

    def get(self, record_id: str) -> dict | None:
        return next((r for r in self.all() if r.get("id") == record_id), None)

    def add(self, record: dict) -> dict:
        with self._locked():
            records = self._read()
            record = {"id": f"{self.prefix}{secrets.token_hex(4)}", **record}
            records = (records + [record])[-self.limit:]
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(records), "utf-8")
            os.replace(tmp, self.path)
        return record
