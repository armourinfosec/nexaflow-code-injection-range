"""Executor: every evaluation runs in a fresh process forked from a clean fork server.

The supervisor is multi-threaded, so it never forks itself. A ``multiprocessing`` fork server (a
single-threaded process started before any thread exists, with the template engines preloaded) forks
one child per evaluation. The child:

* starts its own session, so the supervisor can kill everything it spawned (``killpg``);
* applies resource limits (CPU seconds, address space, file size, open files, no core dumps);
* runs the lab function and writes one JSON document back over a pipe (never pickle).

The supervisor waits for the wall-clock budget, then kills the child's process group.
"""
from __future__ import annotations

import json
import multiprocessing
import os
import signal
import time

MAX_RESULT_BYTES = 1024 * 1024        # what the supervisor accepts from a child
OUTPUT_CAP = 64 * 1024                # per text field of a result
AS_LIMIT = 384 * 1024 * 1024          # RLIMIT_AS
FSIZE_LIMIT = 1024 * 1024             # RLIMIT_FSIZE
NOFILE_LIMIT = 64                     # RLIMIT_NOFILE

_ctx = multiprocessing.get_context("forkserver")
_ctx.set_forkserver_preload(["nexaflow_worker.child"])


class Outcome:
    __slots__ = ("kind", "result", "error", "elapsed_ms")

    def __init__(self, kind: str, result=None, error: str = "", elapsed_ms: int = 0):
        self.kind = kind          # ok | user | timeout | crash
        self.result = result
        self.error = error
        self.elapsed_ms = elapsed_ms


def start() -> None:
    """Start the fork server now, while the process is still single-threaded."""
    from multiprocessing import forkserver

    forkserver.ensure_running()


def _kill_group(pid: int) -> None:
    try:
        os.killpg(pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass


def run(module: str, func: str, params: dict, ctx: dict, budget: float) -> Outcome:
    """Run ``nexaflow_worker.labs.<module>.<func>(params, ctx)`` in a fresh child process."""
    from .child import child_main

    receiver, sender = _ctx.Pipe(duplex=False)
    started = time.monotonic()
    proc = _ctx.Process(target=child_main, args=(sender, module, func, params, ctx, int(budget) + 1), daemon=True)
    proc.start()
    sender.close()
    data = None
    ready = False
    try:
        ready = receiver.poll(budget)          # True as soon as the child wrote a result or exited
        if ready:
            try:
                data = receiver.recv_bytes(MAX_RESULT_BYTES)
            except (EOFError, OSError):
                data = None
    finally:
        elapsed_ms = int((time.monotonic() - started) * 1000)
        if not ready:                          # wall-clock budget exhausted
            _kill_group(proc.pid)
            proc.kill()
            proc.join(2)
            receiver.close()
            return Outcome("timeout", elapsed_ms=elapsed_ms)
        proc.join(2)
        if proc.is_alive():
            proc.kill()
            proc.join(1)
        _kill_group(proc.pid)        # anything the evaluation left running in its session
        receiver.close()
    if data is None:
        return Outcome("crash", elapsed_ms=elapsed_ms)
    try:
        doc = json.loads(data.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return Outcome("crash", elapsed_ms=elapsed_ms)
    if doc.get("ok"):
        return Outcome("ok", result=doc.get("result"), elapsed_ms=elapsed_ms)
    if doc.get("kind") == "user":
        return Outcome("user", error=str(doc.get("error", ""))[:2000], elapsed_ms=elapsed_ms)
    return Outcome("crash", elapsed_ms=elapsed_ms)
