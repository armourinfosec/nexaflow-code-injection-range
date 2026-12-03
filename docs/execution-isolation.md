# Execution isolation

Every lab is deliberately exploitable, so the range is built on the assumption that a learner **will** run
arbitrary code in each lab worker. This document describes what contains that code.

## Rule zero: nothing untrusted runs in NexaFlow

The NexaFlow web application (`web`) and its queue runner (`jobs`) never evaluate a user-supplied template,
formula, rule or script. NexaFlow renders only its own packaged Jinja2 page templates. Every preview, test,
export and automation run is an HTTP call to a lab worker. A static test (`services/web/tests`) fails the build
if `services/web` contains `eval`, `exec`, `compile`, `from_string`, `render_template_string`, `Template(`,
`subprocess`, `os.system`, `pickle.loads` or `yaml.load`. The Academy and the validator never evaluate user
input either.

## One container per lab

The 46 lab workers (`render-*`, `rules-*`, `calc-reports`, `automation-runner`, and `api-*` for the REST, SOAP
and GraphQL API labs) each hold exactly one lab.
An exploit in one lab cannot change another lab's state, and resetting a lab recreates one container.

### Container hardening (docker-compose.yml, `x-worker`)

| Control | Setting |
|---|---|
| User | `10001:10001` (the images also set `USER 10001`) |
| Root filesystem | `read_only: true` |
| Writable space | tmpfs only: `/srv/worker` (16 MB, mode 0700) and `/tmp` (16 MB) |
| Capabilities | `cap_drop: [ALL]`, none added |
| Privilege escalation | `no-new-privileges:true`; Docker's default seccomp and AppArmor profiles stay on |
| Processes | `pids_limit` 64 (Java workers 128, JVM threads count), `init: true` |
| CPU | `cpus: 0.5` |
| Memory | 192 MB (PHP 160 MB, Java 384 MB), `memswap_limit` equal: no swap |
| Files | `nofile` 256, no core dumps |
| Storage | no volumes, no bind mounts, no Docker socket, no host namespaces, not privileged |
| Network | `labnet` only |

### Per-evaluation limits (inside a worker)

A worker is a **supervisor** (HTTP API, control API, state) plus an **executor** child process where every
evaluation runs, in vulnerable and in secure mode.

| Worker | Executor | Limits |
|---|---|---|
| Python (Jinja2, Django, `eval`) | `fork()` per evaluation | `RLIMIT_CPU` = budget, `RLIMIT_AS` 384 MB, `RLIMIT_FSIZE` 1 MB, `RLIMIT_NOFILE` 64, no core dumps |
| Node (`new Function`, `vm`) | `child_process.fork()` per evaluation | `--max-old-space-size=64`, hard kill at the budget |
| PHP (Twig, `eval`, ExpressionLanguage) | PHP CLI per evaluation via `proc_open` | `memory_limit=64M`, `max_execution_time`, hard kill at the budget |
| Java (FreeMarker, SpEL) | one warm child JVM | `-Xmx128m`, metaspace and stack caps, killed and respawned on timeout, crash, mode switch and reset |

Wall-clock budgets: previews and tests 5 s, rule evaluations 3 s, automation runs 5 s, document exports 12 s.
When a budget runs out the supervisor kills the executor's process group and NexaFlow shows *"The request took
too long to process."*. The worker keeps serving. Input caps: templates 20 000 characters, formulas, rules
and conditions 500, scripts 8 000. Output cap: 64 KB.

## Networks

```
edge (bridge)        gateway                                  ← the only non-internal network
front (internal)     gateway, web, academy
core (internal)      web, jobs, db, academy, validator
labnet (internal,    web, jobs, validator, 46 lab workers
 isolated gateway)
```

* `labnet` is `internal: true` **and** uses `com.docker.network.bridge.gateway_mode_ipv4: isolated` (Docker
  Engine 28+). The bridge has no address on the host, there is no default route, and Docker's embedded DNS
  does not forward external names. From a worker the internet, the host, services listening on the host,
  the cloud metadata address `169.254.169.254` and external DNS are all unreachable.
* Workers are on `labnet` only. The database is on `core` only, so a worker cannot reach it. The Academy
  and the gateway are not on `labnet`.
* Only the gateway publishes ports, and only on `127.0.0.1` (`BIND_ADDRESS`).

## Secrets a worker can and cannot see

A worker holds the shared service key (to accept calls from NexaFlow) and **its own** control key. It never
receives the database passwords, the observer token (needed to report lab evidence), the Academy token or
NexaFlow's fixture token. Code execution in a worker therefore cannot read NexaFlow's database, forge lab
completions, or reset or switch another lab.

The per-reset **node token** that the code-execution labs ask for lives in `/srv/worker/secrets/node-token`
(mode 0400) on the worker's own tmpfs. It is not in any template context, the database or the environment.

## How it is verified

| Check | Where |
|---|---|
| `docker inspect` of every container: published ports, user, read-only root, capabilities, `no-new-privileges`, limits, mounts, networks, internal flags | `tools/verify_isolation.py`, run by `./nexaflow test` |
| Worker self-report (`/v1/control/info`): uid, `CapEff`, `NoNewPrivs`, seccomp, cgroup limits, Docker socket, reachability of the internet, metadata, host and external DNS | `tests/e2e/test_isolation.py`; also shown on the Academy's Environment page |
| From inside each runtime, through a real exploit (Python, Node, PHP and Java): uid, writing `/`, the Docker socket, outbound TCP to `1.1.1.1:443` and `169.254.169.254:80`, DNS, `db:5432`, environment secrets | `tests/e2e/test_isolation.py` |
| Infinite loops and memory exhaustion are killed and the worker answers again | each worker's own test suite |

See [security-model.md](security-model.md) for the threat model and known limits.
