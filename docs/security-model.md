# Security model

> **This environment is intentionally vulnerable.** It exists to teach server-side template injection and
> code injection. It gives anyone who can reach NexaFlow the ability to run code inside its lab containers.
> Keep it on `127.0.0.1`, use only the synthetic accounts, and never expose it to a network.

## What is deliberately vulnerable

Thirteen NexaFlow features hand user input to unsafe template engines or evaluators (see
[lab-catalog.md](lab-catalog.md)). Each runs in its own lab worker and can be switched to a secure
implementation from the Academy (**Run against the patched build**). Nothing else in NexaFlow is meant to
be vulnerable: authentication, sessions, CSRF protection and roles are implemented normally.

## Threat model

| Actor | Can | Must not be able to |
|---|---|---|
| Learner using NexaFlow (the intended attacker) | Run templates and code inside a lab worker; read that worker's tmpfs and environment; reach other services on `labnet` over HTTP | Reach the host, the internet, cloud metadata or external DNS; read NexaFlow's database; affect other labs' state; persist beyond a reset; exhaust the host |
| Anyone on the local network | Nothing: every port is published on `127.0.0.1` only | Reach the range at all (unless `BIND_ADDRESS` is changed) |
| Code inside a lab worker | Use its CPU, memory and process budget; call NexaFlow's public endpoints like any user | Gain capabilities or root, write the image, open the Docker socket, outlive the evaluation budget |

## Controls

1. **Placement.** No user-supplied template or code is evaluated in NexaFlow, the queue runner, the Academy
   or the validator. Only the 62 lab workers evaluate. The REST API (`/api`), the SOAP services (`/soap`) and
   the GraphQL API (`/graphql`, `/graphql/partner`, `/graphql/notifications`) only parse requests and call the lab's worker; XML bodies
   and SOAP envelopes are parsed with defusedxml (no DTDs, no entities), and GraphQL documents are limited in
   size, tokens, depth and fields before they are executed.
2. **Container hardening.** Unprivileged user, read-only root, no capabilities, `no-new-privileges`, Docker's
   default seccomp and AppArmor profiles, CPU, memory and pids limits, tmpfs only, no volumes, no bind
   mounts, no Docker socket.
3. **Per-evaluation limits.** A child process per evaluation (a warm child JVM for Java) with wall-clock
   budgets, memory limits and process-group kills.
4. **Network isolation.** Workers sit only on `labnet` (internal, isolated gateway): no internet, no host, no
   metadata, no external DNS, no database.
5. **Secret separation.** Workers get only the shared service key and their own control key. Observation,
   Academy, fixture and database secrets stay with NexaFlow, the Academy and the validator.
6. **Exposure.** A single nginx gateway is the only container with published ports, on `127.0.0.1` only. It
   never proxies NexaFlow's internal API, the validator or the workers.
7. **Synthetic data.** Every account, company, address, e-mail address (`.example`), key and token is
   invented or generated at run time. Nothing real is committed.
8. **Builds.** Pinned base images and lock files (`composer.lock`, Maven versions, pinned pip packages).
   Network access is used only during `docker build`.

## How completion is verified

Lab completion comes from **observed behaviour**, never from matching the text of a payload:

* NexaFlow and its queue runner report every worker call to the validator: the user-controlled inputs, the
  output NexaFlow received, the time they measured and the worker's mode.
* The validator counts an observation only when both the worker and the validator's own record say
  *vulnerable*.
* It then checks the lab's rule: a value only the server could have computed (a product of per-reset random
  operands), a per-reset secret or node token that appears in the output **and in none of the inputs**, a
  render time measured by NexaFlow, or a secret the learner extracted and submitted.

## Solve notification

When a lab is solved, the Academy and (unless the learner switched it Off) NexaFlow show a "lab solved" toast
and banner. The gateway adds one same-origin script tag to NexaFlow's HTML pages for this; NexaFlow's code and
its Content-Security-Policy are unchanged, and the script draws only inside its own shadow root, sets lab titles
as text and never opens a dialog. `/__solve/` has no authentication by design: it can only change these
messages, and its one write (`POST /__solve/settings`) accepts `application/json` only, which a plain
cross-site form cannot send. It never affects whether a lab is solved.

## Known limits

Read these before using the range for anything beyond a personal workstation.

1. **Same-uid secrets inside a worker.** The worker's API process and the code a learner runs share uid
   10001. Code execution can read the worker's environment: the shared service key and that worker's own
   control key. With the service key a learner can call other workers' business endpoints directly over
   `labnet`, but those calls produce no observations and solve nothing. The control key only controls the
   learner's own lab. Separating the uids would need `CAP_SETUID`, which we chose not to grant.
2. **Evidence can be manufactured after exploitation.** A learner who already has code execution can print
   the node token on purpose. Completion proves that exploitation happened; it is not tamper-proof
   afterwards.
3. **Lateral movement on `labnet`.** From a worker, NexaFlow (`web:8000`, the same as the public site), the
   validator (every endpoint needs a token the worker does not hold) and other workers' HTTP ports are
   reachable. None of them run on the host.
4. **Containers are not virtual machines.** Workers share the host kernel. A kernel or container-runtime
   vulnerability could break out of any container. Keep Docker and the kernel patched, and for classroom or
   shared use run the range inside a dedicated VM.
5. **Do not expose it.** Changing `BIND_ADDRESS` to a routable address publishes an application that gives
   code execution (inside containers) to anyone who can reach it.
6. **Resource use.** A learner can keep a worker busy up to its CPU and memory limits. Other labs and the
   host are protected by the per-container limits.

## If something looks wrong

* A worker that can reach the internet, the host or `169.254.169.254` is a bug. Run `./nexaflow test` (the
  isolation suites will fail) and `python3 tools/verify_isolation.py`, then check that Docker Engine is 28 or
  newer.
* Stop everything at once with `./nexaflow down`.
