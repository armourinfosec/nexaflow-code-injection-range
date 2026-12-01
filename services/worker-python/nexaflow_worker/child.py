"""Code that runs inside an executor child process (forked from the fork server).

Importing this module preloads every lab module and its template engine in the fork server, so a child
starts in a few milliseconds.
"""
from __future__ import annotations

import importlib
import json
import os
import resource

from . import LAB_MODULES
from .errors import UserError
from .executor import AS_LIMIT, FSIZE_LIMIT, NOFILE_LIMIT, OUTPUT_CAP

for _name in LAB_MODULES:                    # preload (fork server only)
    importlib.import_module(f"nexaflow_worker.labs.{_name}")


def _limit(cpu_seconds: int) -> None:
    resource.setrlimit(resource.RLIMIT_CPU, (cpu_seconds, cpu_seconds + 1))
    resource.setrlimit(resource.RLIMIT_AS, (AS_LIMIT, AS_LIMIT))
    resource.setrlimit(resource.RLIMIT_FSIZE, (FSIZE_LIMIT, FSIZE_LIMIT))
    resource.setrlimit(resource.RLIMIT_NOFILE, (NOFILE_LIMIT, NOFILE_LIMIT))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))


def _cap(value):
    if isinstance(value, str) and len(value) > OUTPUT_CAP:
        return value[:OUTPUT_CAP]
    if isinstance(value, dict):
        return {k: _cap(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_cap(v) for v in value[:1000]]
    return value


def child_main(conn, module: str, func: str, params: dict, ctx: dict, cpu_seconds: int) -> None:
    try:
        os.setsid()
    except OSError:
        pass
    _limit(cpu_seconds)
    try:
        lab = importlib.import_module(f"nexaflow_worker.labs.{module}")
        result = getattr(lab, func)(params, ctx)
        doc = {"ok": True, "result": _cap(result)}
    except UserError as exc:
        doc = {"ok": False, "kind": "user", "error": exc.message}
    except MemoryError:
        doc = {"ok": False, "kind": "crash"}
    except Exception:  # noqa: BLE001 - never leak a traceback to the caller
        doc = {"ok": False, "kind": "crash"}
    try:
        payload = json.dumps(doc, default=str).encode("utf-8")
    except (TypeError, ValueError):
        payload = b'{"ok": false, "kind": "crash"}'
    try:
        conn.send_bytes(payload)
    finally:
        conn.close()
        os._exit(0)
