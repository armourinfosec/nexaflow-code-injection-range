# Execution isolation

Every lab is deliberately exploitable, so the range is built on the assumption that a learner **will** run
arbitrary code in each lab worker. This document describes what contains that code.

## Rule zero: nothing untrusted runs in NexaFlow

The NexaFlow web application (`web`) and its queue runner (`jobs`) never evaluate a user-supplied template,
formula, rule or script. NexaFlow renders only its own packaged Jinja2 page templates; its REST API, SOAP
services and GraphQL API only parse requests (GraphQL documents with graphql-core, which executes NexaFlow's own
resolvers). Every preview, test, render, export, dry run and automation run is an HTTP call to a lab worker. A
static test (`services/web/tests/test_static_guard.py`) fails the build if `services/web/nexaflow` calls `eval`,
`exec`, `compile`, `__import__`, `Template`, `Environment`, `from_string`, `render_template_string`, `os.system`
or `os.popen`, `pickle`, `marshal` or `yaml` loaders, or imports `subprocess`, `pickle`, `yaml`, `marshal`,
`importlib`, `code`, `codeop` or `jinja2.sandbox`. The Academy and the validator never evaluate user input either.

## One container per lab

The 62 lab workers (`render-*`, `rules-*`, `calc-reports`, `automation-runner`, and `api-*` for the REST, SOAP
and GraphQL API labs) each hold exactly one lab.
An exploit in one lab cannot change another lab's state, and resetting a lab recreates one container.

### Container hardening (docker-compose.yml, `x-worker`)

| Control | Setting |
|---|---|
| User | `10001:10001` (the images also set `USER 10001`) |
| Root filesystem | `read_only: true` |
| Writable space | tmpfs only: `/srv/worker` (16 MB, mode 0700) and `/tmp` (16 MB, mode 1777), both owned by 10001 |
| Capabilities | `cap_drop: [ALL]`, none added |
| Privilege escalation | `no-new-privileges:true`; Docker's default seccomp and AppArmor profiles stay on |
| Processes | `pids_limit` 64 (Java workers 128, JVM threads count), `init: true` |
| CPU | `cpus: 0.5` |
| Memory | `mem_limit` by image: worker-python and worker-node 192 MB, worker-php 160 MB, worker-java 384 MB; `memswap_limit` equal: no swap |
| Files | `nofile` 256, no core dumps |
| Storage | no volumes, no bind mounts, no Docker socket, no host namespaces, not privileged |
| Network | `labnet` only |
| Restart | `unless-stopped` |

### Per-evaluation limits (inside a worker)

A worker is a **supervisor** (HTTP API, control API, state) plus an **executor** child process where every
evaluation runs, in vulnerable and in secure mode.

| Worker | Executor | Limits |
|---|---|---|
| Python (Jinja2, Django, `eval`) | a child forked from a fork server per evaluation, in its own session | `RLIMIT_CPU` = budget + 1 s, `RLIMIT_AS` 384 MB, `RLIMIT_FSIZE` 1 MB, `RLIMIT_NOFILE` 64, no core dumps; process group killed at the budget and after every run |
| Node (`new Function`, `vm`) | `child_process.fork()` per evaluation, detached, minimal environment | `--max-old-space-size=64`, `--v8-pool-size=1` (secure mode adds `--disallow-code-generation-from-strings`); process group killed at the budget and after every result |
| PHP (Twig, `eval`, ExpressionLanguage) | `setsid php` per evaluation via `proc_open`, minimal environment | `memory_limit=64M`, `max_execution_time` = budget + 2 s; process group killed at the budget and after every run |
| Java (FreeMarker, SpEL) | one warm child JVM, cleared environment | `-Xmx128m`, metaspace and stack caps; killed (descendants first) and respawned on timeout, crash, out of memory, mode switch and reset |

Wall-clock budgets are set per operation in each lab module: 1, 3, 4, 5, 6 or 12 s (`automation.guard` 1 s,
`digest.queue` 6 s, `document.export` 12 s); the budget table in [architecture.md](architecture.md) lists every
operation. When a budget runs out the supervisor kills the executor and NexaFlow shows *"The request took too long
to process."*. The worker keeps serving. Input caps are set per lab: templates at most 20 000 characters,
formulas, rules and conditions 400 to 1 000 (500 in most labs), scripts 8 000. Output cap: 64 KB.

## Networks

```
edge (bridge)        gateway                                  ← the only non-internal network
front (internal)     gateway, web, academy
core (internal)      web, jobs, db, academy, validator
labnet (internal,    web, jobs, validator, 62 lab workers
 isolated gateway)
```

* `labnet` is `internal: true` **and** uses `com.docker.network.bridge.gateway_mode_ipv4: isolated` (Docker
  Engine 28+). The bridge has no address on the host, there is no default route, and Docker's embedded DNS
  does not forward external names. From a worker the internet, the host, services listening on the host,
  the cloud metadata address `169.254.169.254` and external DNS are all unreachable.
* Workers are on `labnet` only. The database is on `core` only, so a worker cannot reach it. The Academy
  and the gateway are not on `labnet`.
* Only the gateway publishes ports (`8580` and `8590`), on `127.0.0.1` by default (`BIND_ADDRESS`, or the address
  given to `./nexaflow up <address>` for that run).

## Secrets a worker can and cannot see

A worker holds the shared service key (to accept calls from NexaFlow) and **its own** control key. It never
receives the database passwords, the observer token (needed to report lab evidence), the Academy token or
NexaFlow's fixture token. Code execution in a worker therefore cannot read NexaFlow's database, forge lab
completions, or reset or switch another lab.

The per-reset **node token** that the code-execution labs ask for lives in `/srv/worker/secrets/node-token`
(mode 0400) on the worker's own tmpfs. It is not in any template context, the database or the environment.

The 24 Very Hard and Insane labs add no secret to this list. The credentials the Insane labs' services issue (OAuth
client secrets and tokens, signing and countersign keys, service passwords and sessions, rate card keys, webhook and
inbound secrets, the integration token, the delegate code) are derived inside each worker from its node token
(HMAC-SHA256, cut to 16 to 32 hex characters) and change at every reset; none is in `.env`, the environment or
NexaFlow's database. What their chains store between requests (uploaded and signed templates, imported automations,
saved ledger columns, contract layouts, rate cards, triggers, dashboards, reply templates, inbound events,
delegations) is kept in `/srv/worker/records/` on the same tmpfs, the last 50 records a kind, and is wiped with the
rest of `/srv/worker` at every reset.

## How it is verified

| Check | Where |
|---|---|
| `docker inspect` of every container: published ports, user, read-only root, capabilities, `no-new-privileges`, limits, mounts, networks, internal flags | `tools/verify_isolation.py`, run by `./nexaflow test` |
| Worker self-report (`/v1/control/info`): uid, `CapEff`, `NoNewPrivs`, seccomp, cgroup limits, Docker socket, reachability of the internet, metadata, host and external DNS | `tests/e2e/test_isolation.py`; also shown on the Academy's Environment page |
| From inside each runtime, through a real exploit (Python, Node, PHP and Java): uid, writing `/`, the Docker socket, outbound TCP to `1.1.1.1:443` and `169.254.169.254:80`, DNS, `db:5432`, environment secrets | `tests/e2e/test_isolation.py` |
| Infinite loops and memory exhaustion are killed and the worker answers again | each worker's own test suite |

See [security-model.md](security-model.md) for the threat model and known limits.
