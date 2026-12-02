# Architecture

NexaFlow Code Injection Range is an **intentionally vulnerable** training environment. It runs a realistic
business process automation product, **NexaFlow**, whose template and rule features hand user input to
deliberately unsafe template engines and expression evaluators. Every unsafe evaluation happens inside one of
13 isolated lab workers, never inside NexaFlow itself. A separate training dashboard (the Academy) and a
validator track the labs.

This document is the contract between the services. Every service, test and lab manifest follows it.

## Services

| Service | Image | Stack | Role | Networks | Published |
|---|---|---|---|---|---|
| `gateway` | `gateway` (nginx 1.27, config baked in) | nginx | The only entry point: `:8080` → `web:8000` (NexaFlow), `:8090` → `academy:8100`. Returns 404 for `/internal/`. | `edge`, `front` | `127.0.0.1:8580→8080`, `127.0.0.1:8590→8090` |
| `web` | `web` | Python 3.12, Flask, gunicorn, psycopg 3 | NexaFlow. Public site on `:8000`, internal fixture API on `:9000` (never proxied). Calls workers over HTTP; relays observations to the validator. | `front`, `core`, `labnet` | – |
| `jobs` | `web` (`python -m nexaflow.jobs`) | Python | Queue runner: document exports (SSTI-05) and triggered automation runs (CI-05). | `core`, `labnet` | – |
| `db` | `db` (PostgreSQL 16 + init scripts) | SQL | NexaFlow data, plus the read-only `pristine` schema used for resets. | `core` | – |
| `academy` | `academy` | Python, Flask | Training dashboard. Talks only to the validator. | `front`, `core` | – |
| `validator` | `validator` | Python, Flask, SQLite | Lab state, challenge values, seeding and mode of workers, completion rules, resets. | `core`, `labnet` | – |
| 13 lab workers | `worker-python`, `worker-php`, `worker-java`, `worker-node` | see the lab table | Evaluate one lab's templates or expressions, vulnerable or secure. | `labnet` | – |

### Lab table

| # | Code | Lab id | Worker (hostname = compose service) | Image | `LAB_MODULE` | Operation(s) |
|---|---|---|---|---|---|---|
| 1 | SSTI-01 | `ssti-basic-invoice-note` | `render-invoice` | worker-python | `invoice_note` | `invoice.preview` |
| 2 | SSTI-02 | `ssti-basic-email-preview` | `render-mail` | worker-php | `EmailPreview` | `email.preview` |
| 3 | SSTI-03 | `ssti-context-report-layout` | `render-reports` | worker-python | `report_layout` | `report_layout.preview` |
| 4 | SSTI-04 | `ssti-blind-workflow-notification` | `render-notify` | worker-python | `workflow_notification` | `notification.test` |
| 5 | SSTI-05 | `ssti-blind-document-export` | `render-docs` | worker-java | `DocumentExport` | `document.export` |
| 6 | SSTI-06 | `ssti-adv-contract-layout` | `render-contracts` | worker-java | `ContractLayout` | `layout.preview` |
| 7 | SSTI-07 | `ssti-adv-sandboxed-campaign` | `render-campaigns` | worker-php | `CampaignPreview` | `campaign.preview` |
| 8 | SSTI-08 | `ssti-adv-support-macros` | `render-support` | worker-python | `support_macro` | `macro.preview` |
| 9 | CI-01 | `ci-python-pricing-rule` | `rules-pricing` | worker-python | `pricing_rule` | `pricing.test` |
| 10 | CI-02 | `ci-js-validation-rule` | `rules-forms` | worker-node | `validation_rule` | `validation.test` |
| 11 | CI-03 | `ci-php-report-formula` | `calc-reports` | worker-php | `ReportFormula` | `report.compute` |
| 12 | CI-04 | `ci-java-approval-condition` | `rules-approvals` | worker-java | `ApprovalCondition` | `routing.test` |
| 13 | CI-05 | `ci-js-automation-script` | `automation-runner` | worker-node | `automation_script` | `automation.lint`, `automation.run` |

Difficulty: SSTI-01, SSTI-02 Beginner · SSTI-03, SSTI-04, SSTI-05, CI-02, CI-03 Intermediate · SSTI-06, SSTI-07,
SSTI-08, CI-01, CI-04, CI-05 Advanced.

## Networks

```
               127.0.0.1:8580            127.0.0.1:8590
                      │                         │
   ┌──── edge (bridge, publishing only) ──────────────────┐
   │                     gateway                          │
   └──────────────────────────┬───────────────────────────┘
   ┌──── front (internal) ────┴───────────────────────────┐
   │   gateway        web        academy        (e2e)      │
   └───────────────────┬─────────────┬────────────────────┘
   ┌──── core (internal) ────────────┴────────────────────┐
   │   web   jobs   db   academy   validator   (e2e)       │
   └───────────────────┬───────────────────────┬──────────┘
   ┌──── labnet (internal, gateway_mode_ipv4: isolated) ──┴───────────────────────────┐
   │   web   jobs   validator   (e2e)   render-*   rules-*   calc-reports   automation-runner │
   └──────────────────────────────────────────────────────────────────────────────────┘
```

Subnets are pinned (`.env`): edge `172.30.50.0/24`, front `.51`, core `.52`, labnet `.53`. The isolated test
project uses `172.30.56–59.0/24`, and the `main.py --self-test` copy uses `172.30.70–73.0/24`.

## Secrets and keys (all generated into `.env` by `./nexaflow up`)

| Variable | Held by | Header | Purpose |
|---|---|---|---|
| `SERVICE_KEY` | web, jobs, every worker | `X-NexaFlow-Service-Key` | Calls to `POST /v1/ops/<op>` |
| `WORKER_KEY_<NAME>` (13, e.g. `WORKER_KEY_RENDER_INVOICE`) | validator; worker `<name>` as `WORKER_CONTROL_KEY` | `X-Worker-Control-Key` | A worker's control API. Each worker accepts only its own key. |
| `OBSERVER_TOKEN` | web, jobs, validator | `X-Observer-Token` | `POST /v1/observations` |
| `ACADEMY_TOKEN` | academy, validator | `X-Academy-Token` | Validator lab API |
| `LAB_CONTROL_TOKEN` | validator, web | `X-Lab-Control-Token` | `web:9000/internal/fixtures/restore` |
| `DB_ADMIN_PASSWORD`, `DB_APP_PASSWORD` | db; web and jobs (app role only) | – | PostgreSQL |
| `WEB_SECRET_KEY`, `ACADEMY_SECRET_KEY` | web, academy | – | Session signing |
| `LAB_ACCOUNT_PASSWORD` | web, academy | – | Password of the seven published accounts (default `NexaFlow!2026`) |

Workers never receive the observer, academy, lab-control or database secrets.

## Worker contract (HTTP, port 8700, all four languages)

Environment: `WORKER_NAME`, `LAB_MODULE`, `SERVICE_KEY`, `WORKER_CONTROL_KEY`, `WORKER_STATE_DIR` (default
`/srv/worker`). All bodies are JSON (`Content-Type: application/json`). Unknown routes return 404 JSON.

### `GET /healthz`

`200 {"ok": true, "worker": "render-invoice", "lab_id": "ssti-basic-invoice-note"}`. No auth.

### `POST /v1/ops/<operation>`

Header `X-NexaFlow-Service-Key` (constant-time compare; missing or wrong → `401 {"ok": false, "error": "Unauthorized."}`).
Body: `{"params": {...}, "context": {"actor": "marcus.lindqvist", "request_ref": "INV-2026-0142", "trigger": "interactive"}}`.

| Outcome | Status | Body |
|---|---|---|
| Success | 200 | `{"ok": true, "mode": "vulnerable", "result": {...}, "elapsed_ms": 41}` |
| Business error (template or rule error, invalid input) | 422 | `{"ok": false, "mode": "...", "error": "<message shown to the user>", "elapsed_ms": 12}` |
| Evaluation exceeded its wall-clock budget (executor killed) | 504 | `{"ok": false, "mode": "...", "error": "The request took too long to process.", "timeout": true, "elapsed_ms": 5003}` |
| Unknown operation | 404 | `{"ok": false, "error": "Unknown operation."}` |
| Anything else | 500 | `{"ok": false, "mode": "...", "error": "The service could not complete the request."}` |

Error messages: in **vulnerable** mode the worker returns the engine's own message, prefixed as a product would
(`"Template error: unexpected '}' (line 1)"`, `"Rule error: ..."`), which realistically helps fingerprinting.
In **secure** mode it returns a short generic message (`"The template could not be rendered."`,
`"The rule is not valid: unsupported expression."`). A message never contains training wording.

### Control API

All need header `X-Worker-Control-Key` equal to this worker's `WORKER_CONTROL_KEY` (else 401).

| Endpoint | Body | Effect / response |
|---|---|---|
| `GET /v1/control/status` | – | `{"lab_id", "worker", "mode", "seeded", "last_reset_at", "operations", "executor": {"restarts": 0}}` |
| `POST /v1/control/reset` | `{"seed": {"node_token": "<32 hex>", "values": {...}}}` | Wipe `WORKER_STATE_DIR` (keep the mode), write the node token to `WORKER_STATE_DIR/secrets/node-token` (mode 0400), store `values`, respawn the executor, `seeded=true`, set `last_reset_at`. Returns status. |
| `POST /v1/control/mode` | `{"mode": "vulnerable" \| "secure"}` | Switch mode, respawn the executor. Returns status. 400 on another value. |
| `GET /v1/control/info` | – | Isolation self-report (below). |

At start a worker is in `vulnerable` mode with `seeded=false`; it writes a random node token of its own so the
features work before the validator seeds it. State (`mode`, `seeded`, `values`, counters) lives in
`WORKER_STATE_DIR/state/state.json`.

`info` returns: `{"worker", "runtime" (e.g. "Python 3.12.8"), "uid", "gid", "read_only_root" (bool: writing
`/` fails), "cap_eff" (hex string from /proc/self/status), "no_new_privs" (bool), "seccomp" (string),
"pids_max", "memory_max", "cpu_max" (strings from /sys/fs/cgroup), "docker_socket" (bool: /var/run/docker.sock
exists), "internet_reachable" (TCP 1.1.1.1:443, 1.5 s), "metadata_reachable" (TCP 169.254.169.254:80),
"host_reachable" (TCP to `.1` of the worker's own /24 on ports 22, 80, 8580, 8590), "external_dns" (resolving
`example.com` succeeds)}`.

### Execution model inside a worker

A **supervisor** process (HTTP server, control API, state) and an **executor** child process that runs every
untrusted evaluation, vulnerable or secure. The supervisor kills the executor's process group when the
wall-clock budget runs out and returns 504. Budgets: previews/tests 5 s, rule evaluations 3 s, automation runs
5 s, document exports 12 s. Input caps: templates 20 000 characters, formulas/rules/conditions 500, scripts
8 000. Output cap 64 KB.

* Python: `fork()` per evaluation with `RLIMIT_CPU`, `RLIMIT_AS` 384 MB, `RLIMIT_FSIZE` 1 MB, `RLIMIT_NOFILE` 64, `RLIMIT_CORE` 0.
* Node: `child_process.fork()` per evaluation with `--max-old-space-size=64`.
* PHP: `proc_open` of the PHP CLI per evaluation with `memory_limit=64M` and `max_execution_time`.
* Java: one warm child JVM (`-Xmx128m -XX:MaxMetaspaceSize=96m -Xss512k -XX:+UseSerialGC -XX:-UsePerfData`), respawned on timeout, crash, mode switch and reset.

Source regions shown in the Academy are delimited by comment lines containing `@region vulnerable`,
`@region secure` and `@endregion`.

### Operations: parameters and results

The **node token** is `WORKER_STATE_DIR/secrets/node-token`, a 32-character hex string. It is never in a
template context, the database or the environment.

| Operation | `params` | `result` |
|---|---|---|
| `invoice.preview` | `invoice` {number, issue_date, due_date, currency, status, terms, subtotal, tax_total, discount_total, total, customer {name, account_number, address_line1, city, postcode, country, billing_email}, lines [{description, quantity, unit_price, tax_rate, line_total}]}, `customer_note` (str), `org` {name, legal_name, address, support_email, vat_number} | `{"html"}` |
| `email.preview` | `subject`, `body` (merge tags `{customer.first_name}`), `sample` {customer {first_name, last_name, company, email}, invoice {number, total, currency, due_date}, sender {name, company, support_email}} | `{"subject", "html"}` |
| `report_layout.preview` | `header_template`, `footer_template`, `report` {title, period, generated_at, row_count, owner, dataset} | `{"header_html", "footer_html"}` |
| `notification.test` | `subject`, `body`, `recipients` [emails], `sample` {request {number, amount, currency, department, cost_center, vendor, description, requester}, approver {full_name, email}, workflow {name, step}} | `{"status": "sent" \| "skipped", "recipient_count"}` (rendered text is never returned) |
| `document.export` | `title`, `body` (merge fields `${customer.name}`), `customer` {name, contact_name, address_line1, city, postcode, country}, `sender` {full_name, title, company, email} | `{"size_bytes", "page_count"}` (content is never returned) |
| `layout.preview` | `source` (FreeMarker layout), `sample` {customer {...}, contract {number, start_date, term_months, value, currency}, org {...}} | `{"html"}` |
| `campaign.preview` | `subject`, `body` (Twig), `sample` {contact {first_name, last_name, company, email}, offer {code, discount, expires}, sender {...}} | `{"subject", "html"}` |
| `macro.preview` | `body` (Jinja2), `sample` {ticket {number, subject, status, priority, customer_name, contact_first_name}, agent {full_name, first_name, signature}} | `{"text"}` |
| `pricing.test` | `formula`, `quote` {subtotal, quantity, customer {segment, region, years}} | `{"value", "numeric"}` (non-numeric values are returned as their `repr` string with `numeric=false`) |
| `validation.test` | `rule`, `value` (str), `record` {field: value} | `{"value"}` (JSON value the rule returned) |
| `report.compute` | `rows` [{field: value}], `columns` [{label, formula}] (placeholders `{amount}`) | `{"values": [[cell, ...], ...]}` (one list per row, one cell per column) |
| `routing.test` | `condition`, `request` {amount, currency, department, costCenter, vendor, category, requester} | `{"value", "matched"}` |
| `automation.lint` | `script` | `{"valid": true}` (422 with the parser message otherwise) |
| `automation.run` | `script`, `event`, `record` {invoice_number, customer, amount, currency, paid_at, method} | `{"status": "succeeded" \| "failed", "log": [str], "actions": [{...}]}` |

## Observations (web and jobs → validator)

`POST http://validator:7100/v1/observations`, header `X-Observer-Token`, sent after every worker call
(fire-and-forget, 2 s timeout, never blocks or fails the user's request):

```json
{"worker": "render-invoice", "operation": "invoice.preview", "trigger": "interactive",
 "actor": "marcus.lindqvist", "request_ref": "INV-2026-0142",
 "worker_mode": "vulnerable", "worker_status": "ok", "elapsed_ms": 87,
 "inputs": {"customer_note": "..."}, "output_text": "..."}
```

`worker_status` is `ok` (200), `error` (422/500) or `timeout` (504). `elapsed_ms` is measured by the caller.
`output_text` is what NexaFlow received: the result serialised (HTML or JSON) or the error message, capped at
64 KB. `trigger` is `interactive` (web), `queue` (jobs: exports) or `event` (jobs: automation runs caused by
`invoice.paid`); manual automation test runs use `manual`.

## Validator API (port 7100)

`GET /healthz` (no auth). Academy endpoints need `X-Academy-Token`:

| Endpoint | Response |
|---|---|
| `GET /v1/labs` | `{"labs": [lab, ...]}` |
| `GET /v1/labs/<id>` | `lab` plus `"activity": [{at, operation, mode, status, elapsed_ms, outcome}]` (last 20) |
| `POST /v1/labs/<id>/launch` | Switch the worker to vulnerable mode and make sure it is seeded. Returns `lab`. |
| `POST /v1/labs/<id>/mode` `{"mode"}` | Returns `lab`. |
| `POST /v1/labs/<id>/reset` | New challenge values, worker reset with the seed, web dataset restore, observations cleared. Returns `lab`. |
| `POST /v1/labs/<id>/submit` `{"engine"}` or `{"secret"}` | `{"accepted": bool, "message", "lab"}` |
| `POST /v1/reset-all` | Every lab reset and the whole NexaFlow dataset restored. |
| `GET /v1/workers/<name>/info` | The worker's isolation self-report. |
| `GET /v1/environment` | `{"web": bool, "workers": {name: {"online", "mode", "seeded"}}}` |

`lab` = `{"lab_id", "worker", "mode", "worker_online", "seeded", "solved", "solved_at", "evidence": [{"at",
"summary"}], "challenge": {...}, "submissions": {"engine": bool, "attempts": n}, "generation"}` (`generation`
increases with every reset). `challenge` exposes only what
the learner must see: `{"operands": [a, b]}` for SSTI-01 and SSTI-02, `{}` otherwise. Secrets never leave the
validator except to their own worker.

`python -m validator.reset <lab-id>|all` performs the same resets from the command line (used by `./nexaflow reset`).
A reconciler runs every 5 s: a worker reporting `seeded=false` (restart) is reseeded with the **stored**
challenge values, and a mode mismatch is corrected.

### Challenge values (per reset)

| Labs | Values |
|---|---|
| SSTI-01, SSTI-02 | `operands` [a, b], random integers 1000–9999 |
| SSTI-03 | `values.erp_api_key` = `erp-` + 24 hex |
| SSTI-04 | `values.relay_password` = 8 characters from `[a-z0-9]` |
| every lab | `node_token` = 32 hex (written by every worker; the objective for SSTI-06/07/08 and CI-01..05) |

### Completion rules

Every rule needs an observation from the lab's own worker with `worker_mode == "vulnerable"` while the validator's
own record also says vulnerable. "Not in any input" means: not in any input value and not in all input values
joined together.

| `completion.type` | Rule |
|---|---|
| `designated-value` | `str(a*b)` in `output_text` and not in any input. SSTI-02 also needs a correct `engine` submission (`twig`, case-insensitive), in either order. |
| `context-disclosure` | `values.erp_api_key` in `output_text` and not in any input. |
| `node-token` | node token in `output_text` and not in any input. |
| `node-token-event` | as `node-token`, with `trigger == "event"`. |
| `submitted-secret` | the submitted secret equals `values.relay_password`, and at least one vulnerable `notification.test` observation exists since the last reset. |
| `timing` | `operation == "document.export"`, `trigger == "queue"`, `worker_status == "ok"`, `threshold_ms` (4000) ≤ `elapsed_ms` ≤ 14000. |

## Web internal API (port 9000, never proxied)

`POST /internal/fixtures/restore` with `X-Lab-Control-Token`, body `{"datasets": ["invoice_notes", ...]}` or
`{"datasets": "all"}` → `{"ok": true, "restored": [...]}`. Restores rows from the `pristine` schema inside one
transaction (foreign keys are `DEFERRABLE`).

| Dataset | Tables (restored from `pristine`) | Lab |
|---|---|---|
| `invoice_notes` | `invoices.customer_note` (column update) | SSTI-01 |
| `email_templates` | `email_templates` | SSTI-02 |
| `report_layouts` | `report_layouts` | SSTI-03 |
| `notifications` | `notification_templates`, `notification_deliveries` | SSTI-04 |
| `customer_documents` | `customer_documents`, `document_exports` | SSTI-05 |
| `document_layouts` | `document_layouts` | SSTI-06 |
| `campaigns` | `campaigns` | SSTI-07 |
| `support_macros` | `support_macros` | SSTI-08 |
| `pricing_rules` | `pricing_rules` | CI-01 |
| `intake_forms` | `intake_forms`, `form_fields` | CI-02 |
| `report_definitions` | `report_definitions`, `report_runs` | CI-03 |
| `approval_rules` | `approval_rules` | CI-04 |
| `automations` | `automations`, `automation_runs`, `payments`, `invoices.status` (column update) | CI-05 |

## Lab manifest (`labs/<lab-id>/lab-manifest.yaml`)

```yaml
id: ssti-basic-invoice-note          # = folder name
number: 1
code: SSTI-01
title: "Invoice notes: basic template injection"
category: basic                      # basic | context | blind | advanced | expression | scripting
difficulty: beginner                 # beginner | intermediate | advanced
summary: >-
  One paragraph, as shown on the lab card and page.
objective: >-
  What to achieve. May contain {a} and {b}: the dashboard replaces them with the current operands.
application:
  feature: "Invoices: customer note preview"
  route: /invoices/[invoiceId]
  endpoint: POST /invoices/<invoiceId>/preview
  method: POST
  vulnerable_parameter: customer_note
  other_parameters: []
  accounts: [marcus.lindqvist]
  start_path: /invoices/INV-2026-0142   # where "Open NexaFlow" lands
execution:
  worker: render-invoice
  image: worker-python
  engine: Jinja2
  engine_version: "3.1.6"
  runtime: "Python 3.12"
  sandbox: "None: jinja2.Environment"
cwe:
  primary: CWE-1336
  related: []                        # e.g. [CWE-94]
learning_objectives: [...]
prerequisites: [...]
completion:
  type: designated-value
  operation: invoice.preview
  condition: >- ...
  evidence: >- how the dashboard knows
  submit: none                       # none | engine | secret
  threshold_ms: 4000                 # timing labs only
reset:
  procedure: [...]
  web_datasets: [invoice_notes]
secure_implementation:
  reference: services/worker-python/nexaflow_worker/labs/invoice_note.py::secure_preview
  summary: >- ...
source_code:                         # the two regions the Academy shows side by side
  vulnerable: services/worker-python/nexaflow_worker/labs/invoice_note.py#vulnerable
  secure: services/worker-python/nexaflow_worker/labs/invoice_note.py#secure
source_to_sink: [...]
root_cause: >- ...
remediation: [...]
hints: [...]                         # 3–4, revealed one at a time
regression_test: services/worker-python/tests/test_invoice_note.py
walkthrough: walkthrough.md          # same folder; markdown, payloads that were actually run
```

Category names shown to learners: `basic` Basic SSTI · `context` Template context · `blind` Blind SSTI ·
`advanced` Advanced SSTI · `expression` Expression evaluation · `scripting` Scripting interfaces.

## Solve notification (`/__solve/`)

Follows `templates/solve-notification.md`, shared by every lab. It changes how a solve is *announced*, never how
it is *decided*: the validator's completion rules, the workers and every vulnerable or secure code path are
untouched.

* **The academy serves `/__solve/`** (`services/academy/academy/solvefeed.py`): the shared `notify.js`,
  `notify-worker.js` and `notify.css` (copied unchanged, `Cache-Control: max-age=3600`), `GET`/`POST
  /__solve/settings` (JSON only: a form post gets 415) and the `GET /__solve/events` stream (`settings` on
  connect, then each lab's latest solve of the last 10 minutes while it is still that lab's current generation,
  then new solves, setting changes and a `: keepalive` comment every 15 s). `solved_at` is recorded once, so it
  is the same in every replay. No token, no cookie, no CORS headers.
* **State lives in the academy's own store** (`academy-data` volume): the range-wide `in_app` switch (starts On,
  survives `stop`, `up` and resets; `down` removes it) and the solves announced so far.
* **Solves are announced without any academy request.** A poller reads `GET /v1/labs` from the validator every
  3 s (one gunicorn worker holds a file lock and polls). Every stream reads the shared store twice a second, so a
  solve recorded by one worker process reaches streams held by another; 2 workers x 32 threads keep 16 and more
  streams from starving the academy's pages. The validator's lab view
  carries its reset `generation`, so a reset and a new solve is a new event. The two answer-submitted labs
  (SSTI-02, SSTI-04) are announced the same way once the validator records the solve.
* **The gateway** proxies NexaFlow's origin `/__solve/` to the academy (`location ^~ /__solve/`, marking it with
  `X-Solve-Origin: app` so `academy_url` points at the academy's published port on the same address), caps open
  streams at 20 per client on both origins (`location = /__solve/events` with `limit_conn`), and adds
  `<script src="/__solve/notify.js" data-surface="app" defer></script>` before `</body>` of every NexaFlow HTML
  page (not to HTML sent as a download). NexaFlow's code and its Content-Security-Policy are unchanged; the validator and the workers never go
  through the gateway, so they never see the script.
* **The academy** loads the script on every page (with `data-lab` on a lab's page) and shows the On | Off switch
  and the Desktop alerts button on the lab page's Lab environment card and on the Progress page.
* **In NexaFlow** the script shows the toast and the banner (when the switch is On) on every page, and the
  "✓ Solve messages On | Off" pill on the app's **first launch only**: every page of the browser tab that first
  opens NexaFlow (`localStorage` `solve-notify:launched`, `sessionStorage` `solve-notify:first-launch`), until the
  learner picks On or Off in it: that sets the switch and the pill goes, not to come back on that tab's other
  pages or reloads (the script clears the tab's `solve-notify:first-launch`). Later tabs show no pill; the switch
  is in the academy. Where the browser blocks storage, the pill shows every time.

## Published accounts (password `LAB_ACCOUNT_PASSWORD`)

| Username | Role | Labs |
|---|---|---|
| `marcus.lindqvist` | finance | SSTI-01, CI-01, CI-05 (records the payment) |
| `tom.becker` | designer | SSTI-02, SSTI-06 |
| `leo.martins` | analyst | SSTI-03, CI-03 |
| `priya.raman` | operations | SSTI-04, CI-02, CI-04, CI-05 (writes the automation) |
| `aisha.khan` | support | SSTI-05, SSTI-08 |
| `elena.rossi` | marketing | SSTI-07 |
| `dana.okafor` | admin | CI-05 (approves the automation) |

The tenant is **Kestrel Ridge Distribution Ltd** (`kestrelridge.example`). NexaFlow's brand colour is teal
`#0d9488` (deep `#0f766e`).
