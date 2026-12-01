"""Isolation self-report (``GET /v1/control/info``), read from /proc and /sys/fs/cgroup."""
from __future__ import annotations

import os
import platform
import socket


def _read(path: str) -> str | None:
    try:
        with open(path, encoding="utf-8") as fh:
            return fh.read().strip()
    except OSError:
        return None


def _status_field(name: str) -> str | None:
    text = _read("/proc/self/status") or ""
    for line in text.splitlines():
        if line.startswith(name + ":"):
            return line.split(":", 1)[1].strip()
    return None


def _root_read_only() -> bool:
    for line in (_read("/proc/self/mountinfo") or "").splitlines():
        parts = line.split()
        if len(parts) > 5 and parts[4] == "/":
            return "ro" in parts[5].split(",")
    return False


def _tcp(host: str, port: int, timeout: float) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _own_ipv4() -> str | None:
    try:
        addr = socket.gethostbyname(socket.gethostname())
    except OSError:
        return None
    return None if addr.startswith("127.") else addr


def _host_reachable() -> bool:
    ip = _own_ipv4()
    if not ip:
        return False
    gateway = ".".join(ip.split(".")[:3] + ["1"])
    return any(_tcp(gateway, port, 1.0) for port in (22, 80, 8580, 8590))


def _external_dns() -> bool:
    try:
        socket.getaddrinfo("example.com", 443)
        return True
    except OSError:
        return False


def collect(worker_name: str) -> dict:
    return {
        "worker": worker_name,
        "runtime": f"Python {platform.python_version()}",
        "uid": os.getuid(),
        "gid": os.getgid(),
        "read_only_root": _root_read_only(),
        "cap_eff": _status_field("CapEff"),
        "no_new_privs": _status_field("NoNewPrivs") == "1",
        "seccomp": _status_field("Seccomp"),
        "pids_max": _read("/sys/fs/cgroup/pids.max"),
        "memory_max": _read("/sys/fs/cgroup/memory.max"),
        "cpu_max": _read("/sys/fs/cgroup/cpu.max"),
        "docker_socket": os.path.exists("/var/run/docker.sock"),
        "internet_reachable": _tcp("1.1.1.1", 443, 1.5),
        "metadata_reachable": _tcp("169.254.169.254", 80, 1.5),
        "host_reachable": _host_reachable(),
        "external_dns": _external_dns(),
    }
