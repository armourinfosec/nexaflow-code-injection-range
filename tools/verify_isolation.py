#!/usr/bin/env python3
"""Host-side isolation inspection of a running NexaFlow Code Injection Range (standard library only).

    python3 tools/verify_isolation.py [--project nexaflow-codeinj-range]

Reads `docker inspect` for every container of the compose project and checks the isolation model in
docs/execution-isolation.md: only the gateway publishes ports, and only on loopback; every lab worker
runs unprivileged on a read-only root with no capabilities, no-new-privileges, CPU / memory / process
limits, tmpfs only (no volumes or bind mounts, no Docker socket) and sits on the internal lab network
only; the database is not on the lab network; front, core and labnet are internal networks.
Exits 0 when every check passes.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys

WORKERS = {
    "render-invoice", "render-mail", "render-reports", "render-notify", "render-docs", "render-contracts",
    "render-campaigns", "render-support", "rules-pricing", "rules-forms", "calc-reports", "rules-approvals",
    "automation-runner", "api-quote-notes", "api-partner-message", "api-legacy-statement", "api-report-fields",
    "api-batch-notify", "api-ledger-cursor", "api-receipt-template", "api-internal-rules", "api-webhook-transform",
    "api-soap-letter", "api-soap-email", "api-soap-statement", "api-soap-validate", "api-soap-report",
    "api-soap-rating", "api-soap-clause", "api-soap-transform",
    "api-gql-title", "api-gql-snippet", "api-gql-deliverable", "api-gql-layout", "api-gql-columns",
    "api-gql-document", "api-gql-routing", "api-gql-transform",
    "api-vh-dialect", "api-vh-dry-run", "api-vh-routing", "api-vh-automation", "api-ins-pricing",
    "api-ins-exports", "api-ins-ledger", "api-ins-automation",
    "api-vh-cover-note", "api-vh-footer", "api-vh-digest", "api-vh-rating", "api-ins-contracts", "api-ins-bridge",
    "api-ins-rate-cards", "api-ins-triggers",
    "api-vh-layout", "api-vh-deliverability", "api-vh-email-blocks", "api-vh-themes", "api-ins-dashboards",
    "api-ins-helpdesk", "api-ins-inbound", "api-ins-delegation",
}
LOOPBACK = {"127.0.0.1", "::1", "localhost"}


def docker_json(*args: str):
    out = subprocess.run(["docker", *args], capture_output=True, text=True, check=True).stdout
    return json.loads(out)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--project", default="nexaflow-codeinj-range")
    args = ap.parse_args()

    ids = subprocess.run(["docker", "ps", "-q", "--filter", f"label=com.docker.compose.project={args.project}"],
                         capture_output=True, text=True, check=True).stdout.split()
    if not ids:
        print(f"no running containers for project {args.project}")
        return 1
    containers = docker_json("inspect", *ids)
    failures: list[str] = []
    checked = 0

    def check(ok: bool, what: str) -> None:
        nonlocal checked
        checked += 1
        if not ok:
            failures.append(what)

    services = {}
    for c in containers:
        svc = c["Config"]["Labels"].get("com.docker.compose.service", c["Name"])
        services[svc] = c
        host = c["HostConfig"]
        published = [(b.get("HostIp", ""), b.get("HostPort", ""))
                     for bindings in (c["NetworkSettings"].get("Ports") or {}).values() if bindings
                     for b in bindings]
        nets = set((c["NetworkSettings"].get("Networks") or {}).keys())
        short_nets = {n.split("_", 1)[-1] if n.startswith(args.project + "_") else n for n in nets}

        check(host.get("NetworkMode") != "host", f"{svc}: network_mode host")
        check(not host.get("Privileged"), f"{svc}: privileged")
        binds = [m for m in c.get("Mounts", []) if m.get("Type") == "bind"]
        check(not binds, f"{svc}: bind mounts {[m.get('Source') for m in binds]}")
        check(not any("docker.sock" in (m.get("Source") or "") for m in c.get("Mounts", [])), f"{svc}: Docker socket mounted")
        if svc == "gateway":
            check(bool(published), "gateway: publishes no port")
            for ip, port in published:
                check(ip in LOOPBACK, f"gateway: port {port} published on {ip or 'all interfaces'}")
        else:
            check(not published, f"{svc}: publishes {published}")

        if svc in WORKERS:
            user = c["Config"].get("User") or ""
            check(user not in ("", "0", "root") and not user.startswith("0:"), f"{svc}: runs as root ({user!r})")
            check(bool(host.get("ReadonlyRootfs")), f"{svc}: root filesystem is writable")
            check("ALL" in (host.get("CapDrop") or []), f"{svc}: capabilities not dropped")
            check(not host.get("CapAdd"), f"{svc}: capabilities added {host.get('CapAdd')}")
            check(any("no-new-privileges" in s for s in host.get("SecurityOpt") or []), f"{svc}: no-new-privileges missing")
            check((host.get("PidsLimit") or 0) > 0, f"{svc}: no pids limit")
            check((host.get("Memory") or 0) > 0, f"{svc}: no memory limit")
            check((host.get("NanoCpus") or 0) > 0, f"{svc}: no CPU limit")
            check(not c.get("Mounts"), f"{svc}: has volumes or mounts {[m.get('Destination') for m in c.get('Mounts', [])]}")
            check(bool(host.get("Tmpfs")), f"{svc}: no tmpfs workspace")
            check(short_nets == {"labnet"}, f"{svc}: networks {sorted(short_nets)} (expected labnet only)")
        if svc == "db":
            check("labnet" not in short_nets, "db: attached to labnet")

    for name in WORKERS:
        check(name in services, f"{name}: not running")

    nets = docker_json("network", "inspect", *[f"{args.project}_{n}" for n in ("edge", "front", "core", "labnet")])
    by_name = {n["Name"].split("_", 1)[-1]: n for n in nets}
    for n in ("front", "core", "labnet"):
        check(bool(by_name.get(n, {}).get("Internal")), f"network {n}: not internal")
    check(by_name.get("labnet", {}).get("Options", {}).get("com.docker.network.bridge.gateway_mode_ipv4") == "isolated",
          "network labnet: gateway not isolated")
    check(not by_name.get("edge", {}).get("Internal"), "network edge: must be a normal bridge for publishing")
    edge_members = {v["Name"] for v in (by_name.get("edge", {}).get("Containers") or {}).values()}
    check(all("gateway" in m for m in edge_members), f"network edge: non-gateway members {sorted(edge_members)}")

    for f in failures:
        print(f"FAIL  {f}")
    print(f"{checked - len(failures)}/{checked} isolation checks passed across {len(containers)} containers")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
