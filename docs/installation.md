# Installation

> **Intentionally vulnerable.** NexaFlow Code Injection Range contains deliberate server-side template
> injection and code injection vulnerabilities. Run it only on your own machine, keep it bound to
> `127.0.0.1`, and never expose it to a network.

## Requirements

| Requirement | Why |
|---|---|
| Linux, macOS or Windows with WSL 2 | Docker containers (Linux images only) |
| **Docker Engine 28 or newer** with the Compose plugin (`docker compose`) | The lab network uses `com.docker.network.bridge.gateway_mode_ipv4: isolated`, added in Engine 28. It removes the host from the lab network. |
| About 3 GB of free RAM (about 1 GB is used when idle) | 13 lab workers (three of them JVMs) plus NexaFlow, PostgreSQL, the Academy and the validator |
| About 3 GB of disk | Images (Python, PHP, Java, Node, PostgreSQL, nginx) |
| Internet access **while building** only | Base images and pinned packages (pip, Composer, Maven) are downloaded during `./nexaflow up`. The running range needs no internet. |
| Free ports `8580` and `8590` on 127.0.0.1 | NexaFlow and the Academy (change them in `.env`) |
| `curl` | The launcher waits for both sites with it |

## Start

```bash
./nexaflow up
```

The first start copies `.env.example` to `.env` and fills every `change-me` with a random value, builds the
images and starts the range. It prints:

```
  NexaFlow (business application):   http://127.0.0.1:8580
  Code Injection Range (training):   http://127.0.0.1:8590
```

Open the Academy at <http://127.0.0.1:8590>, pick a lab, and use **Launch lab**. NexaFlow opens at the lab's
starting page. The seven published accounts share the password in `.env` (`LAB_ACCOUNT_PASSWORD`, default
`NexaFlow!2026`).

`python3 main.py` does the same and opens the Academy in your browser.

## Everyday commands

| Command | What it does |
|---|---|
| `./nexaflow up` | Build (cached) and start everything; prints the URLs and accounts. |
| `./nexaflow status` | Container status and URLs. |
| `./nexaflow logs [service]` | Follow logs, for example `./nexaflow logs render-invoice`. |
| `./nexaflow reset <lab-id>` | Recreate the lab's worker, rotate its secrets and restore its NexaFlow data. |
| `./nexaflow reset all` | The same for all 13 labs, plus a full restore of the NexaFlow data. |
| `./nexaflow stop` | Stop the containers and keep their data (progress, NexaFlow data). |
| `./nexaflow down` | **Remove** containers, networks, volumes and the range's images. |
| `./nexaflow test` | Run every test suite in a separate, throwaway copy of the range (see below). |

Academy progress (solved labs, revealed hints) survives `reset`. Clear it on the Academy's **Progress** page.

## Settings (`.env`)

| Variable | Default | Notes |
|---|---|---|
| `BIND_ADDRESS` | `127.0.0.1` | **Keep it.** Any other value publishes remote code execution (inside containers) to your network. The launcher warns. |
| `APP_PORT`, `DASHBOARD_PORT` | `8580`, `8590` | Host ports of NexaFlow and the Academy |
| `EDGE_SUBNET`, `FRONT_SUBNET`, `CORE_SUBNET`, `LABNET_SUBNET` | `172.30.50–53.0/24` | Pinned because Docker's automatic allocator fails on hosts with VPN routes that cover all of IPv4. Change them if they collide. |
| `BUILD_NETWORK` | `host` | Network used only during image builds. Use `default` if your Docker forbids host networking for builds. |
| `LAB_ACCOUNT_PASSWORD` | `NexaFlow!2026` | Password of the published accounts |
| `*_SECRET_KEY`, `*_TOKEN`, `SERVICE_KEY`, `DB_*_PASSWORD`, `WORKER_KEY_*` | random | Internal secrets. Delete `.env` and run `./nexaflow down && ./nexaflow up` to regenerate them. |

## Tests

```bash
./nexaflow test
```

builds everything, runs the worker, validator and Academy unit suites in containers with no network, then
starts a second copy of the range (`nexaflow-codeinj-test`, subnets `172.30.56–59.0/24`, random localhost
ports, its own volumes) and runs the host-side isolation inspection, the NexaFlow application suite and the
end-to-end suite. The test copy is removed afterwards; a running range and its progress are untouched.

## Uninstall

```bash
./nexaflow down
```

removes the containers, networks, volumes (database, progress, validator state) and the range's images.
Base images (`python`, `php`, `eclipse-temurin`, `maven`, `node`, `postgres`, `nginx`, `composer`) stay in
Docker's cache; remove them with `docker image rm` if you no longer need them.
