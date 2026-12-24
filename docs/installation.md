# Installation

> **Intentionally vulnerable.** NexaFlow Code Injection Range contains deliberate server-side template
> injection and code injection vulnerabilities. Run it only on your own machine, keep it bound to
> `127.0.0.1`, and never expose it to a network.

## Requirements

| Requirement | Why |
|---|---|
| Linux, macOS or Windows with WSL 2 | Docker containers (Linux images only) |
| **Docker Engine 28 or newer** with the Compose plugin (`docker compose`) | The lab network uses `com.docker.network.bridge.gateway_mode_ipv4: isolated`, added in Engine 28. It removes the host from the lab network. |
| About 5 GB of free RAM (about 3.3 GiB, 3,414 MiB, is in use when idle) | 68 containers: 62 lab workers (26 Python, 14 Java, 13 PHP, 9 Node.js) plus NexaFlow, its queue runner, PostgreSQL, the Academy, the validator and the gateway. Their memory limits add up to 15,904 MiB. |
| About 3 GB of disk | Images (Python, PHP, Java, Node, PostgreSQL, nginx) |
| Internet access **while building** only | Base images and pinned packages (pip, Composer, Maven) are downloaded during `./nexaflow up`. The running range needs no internet. |
| Free ports `8580` and `8590` on 127.0.0.1 | NexaFlow and the Academy (change them in `.env`) |
| `curl` | The launcher waits for both sites with it |

## Start

```bash
./nexaflow up
```

The first start copies `.env.example` to `.env` and fills every `change-me` with a random value, builds the
images and starts the range. When a later version adds an internal secret (for example a new lab worker's
control key), the launcher appends it to the existing `.env` with a random value and changes nothing else. It prints:

```
  NexaFlow (business application):   http://127.0.0.1:8580
  Code Injection Range (training):   http://127.0.0.1:8590
```

Open the Academy at <http://127.0.0.1:8590>, pick a lab, and use **Launch lab**. NexaFlow opens at the lab's
starting page. The seven published accounts share the password in `.env` (`LAB_ACCOUNT_PASSWORD`, default
`NexaFlow!2026`).

`python3 main.py` does the same and opens the Academy in your browser.

## Reaching the range from another machine

The range binds to `127.0.0.1` by default. On a **trusted, isolated lab network** you can start it on one of
this machine's own IPv4 addresses instead (list them with `ip -4 -o addr show`):

```bash
./nexaflow up 192.168.1.7    # NexaFlow http://192.168.1.7:8580, Academy http://192.168.1.7:8590
./nexaflow up                # back to 127.0.0.1
```

> **Warning.** On that address the intentionally vulnerable range is reachable by every machine that can
> reach it, and anyone who can open it can run code inside its lab containers. Use it only on a trusted,
> isolated lab network.

* The address is for that run only. The launcher passes it to Docker Compose as `BIND_ADDRESS` after reading
  `.env` and never writes it to `.env` or any other file; `.env.example` and the compose default stay
  `127.0.0.1`.
* Only the gateway publishes ports, on that address only (not on `127.0.0.1` at the same time). The Academy's
  links to NexaFlow (*Open NexaFlow*, *Launch lab*) use the same address, and every lab works the same way.
* `status`, `logs`, `stop` and `reset` read the address from the running gateway, so a reset keeps the range
  on it. `test` always uses its own loopback copy.
* `0.0.0.0`, host names, malformed addresses and addresses that are not on this machine are refused with a
  one-line reason (exit code 2) before anything is built or started.

## Everyday commands

| Command | What it does |
|---|---|
| `./nexaflow up [address]` | Build (cached) and start everything on `127.0.0.1` (or on the given address of this machine); prints the URLs and accounts. |
| `./nexaflow status` | Container status and the URLs the range is actually running on. |
| `./nexaflow logs [service]` | Follow logs, for example `./nexaflow logs render-invoice`. |
| `./nexaflow reset <lab-id>` | Recreate the lab's worker, rotate its secrets and restore its NexaFlow data. |
| `./nexaflow reset all` | The same for all 62 labs, plus a full restore of the NexaFlow data. |
| `./nexaflow stop` | Stop the containers and keep their data (progress, NexaFlow data). |
| `./nexaflow down` | **Remove** containers, networks, volumes and the range's images. |
| `./nexaflow test` | Run every test suite in a separate, throwaway copy of the range (see below). |

Academy progress (solved labs, revealed hints) survives `reset`. Clear it on the Academy's **Progress** page
(**Reset all progress**, or **Clear** on one lab's row). Clearing progress resets no lab: a cleared lab that
you solved since its last reset shows **Solve cleared** until you reset it, and its next solve counts as usual.

## Settings (`.env`)

| Variable | Default | Notes |
|---|---|---|
| `BIND_ADDRESS` | `127.0.0.1` | **Keep it.** Read only by plain `docker compose`; any other value publishes remote code execution (inside containers) to your network. `./nexaflow up` uses `127.0.0.1`, or the address you give it for that run, and never changes this line. |
| `APP_PORT`, `DASHBOARD_PORT` | `8580`, `8590` | Host ports of NexaFlow and the Academy |
| `EDGE_SUBNET`, `FRONT_SUBNET`, `CORE_SUBNET`, `LABNET_SUBNET` | `172.30.50–53.0/24` | Pinned because Docker's automatic allocator fails on hosts with VPN routes that cover all of IPv4. Change them if they collide. |
| `BUILD_NETWORK` | `host` | Network used only during image builds. Use `default` if your Docker forbids host networking for builds. |
| `LAB_ACCOUNT_PASSWORD` | `NexaFlow!2026` | Password of the published accounts |
| `*_SECRET_KEY`, `*_TOKEN`, `SERVICE_KEY`, `DB_*_PASSWORD`, `WORKER_KEY_*` | random | Internal secrets. Delete `.env` and run `./nexaflow down && ./nexaflow up` to regenerate them. |

## Tests

```bash
./nexaflow test
```

builds everything, runs the launcher's own tests (address switch, missing secrets, validator secrets, files in git, test
summary) on the host and the worker, validator and Academy unit suites in containers with no network, then starts a second copy of the
range (`nexaflow-codeinj-test`, subnets `172.30.56–59.0/24`, random localhost ports, its own volumes) and runs the
host-side isolation inspection, the NexaFlow application suite and the end-to-end suite. The test copy is removed afterwards; a running range and its progress are untouched.

The end-to-end image includes a headless Chromium (Playwright) for the solve-notification tests, about 1.5 GB
of extra disk while tests run; `./nexaflow down` removes it with the other images.

The summary lists every suite with its passed, failed and skipped counts (read from each runner's own output
by `tools/test_counts.py`) and a `TOTAL: N passed, N failed, N skipped` line. `ALL TEST SUITES PASSED` and
exit code 0 mean nothing failed and nothing was skipped; a crashed suite, a suite that did not run, or one
whose counts cannot be read counts as a failure.

## Uninstall

```bash
./nexaflow down
```

removes the containers, networks, volumes (database, progress, validator state) and the range's images.
Base images (`python`, `php`, `eclipse-temurin`, `maven`, `node`, `postgres`, `nginx`, `composer`) stay in
Docker's cache; remove them with `docker image rm` if you no longer need them.
