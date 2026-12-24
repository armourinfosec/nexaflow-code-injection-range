# Architecture

NexaFlow Code Injection Range is an **intentionally vulnerable** training environment. It runs a realistic
business process automation product, **NexaFlow**, whose template and rule features hand user input to
deliberately unsafe template engines and expression evaluators, in its web pages, through its REST API, through
its SOAP integration services and through its GraphQL API. Every unsafe evaluation happens inside one of 62 isolated lab workers, never inside NexaFlow itself. A separate training dashboard (the Academy) and a
validator track the labs.

This document is the contract between the services. Every service, test and lab manifest follows it.

## Services

| Service | Image | Stack | Role | Networks | Published |
|---|---|---|---|---|---|
| `gateway` | `gateway` (nginx 1.27, config baked in) | nginx | The only entry point: `:8080` → `web:8000` (NexaFlow), `:8090` → `academy:8100`. Returns 404 for `/internal/`. | `edge`, `front` | `127.0.0.1:8580→8080`, `127.0.0.1:8590→8090` |
| `web` | `web` | Python 3.12, Flask, gunicorn, psycopg 3 | NexaFlow. Public site, REST API (`/api`), SOAP services (`/soap`) and GraphQL API (`/graphql`, `/graphql/partner`, `/graphql/notifications`) on `:8000`, internal fixture API on `:9000` (never proxied). Calls workers over HTTP; relays observations to the validator. | `front`, `core`, `labnet` | – |
| `jobs` | `web` (`python -m nexaflow.jobs`) | Python | Queue runner: document exports (SSTI-05) and triggered automation runs (CI-05). | `core`, `labnet` | – |
| `db` | `db` (PostgreSQL 16 + init scripts) | SQL | NexaFlow data, plus the read-only `pristine` schema used for resets. | `core` | – |
| `academy` | `academy` | Python, Flask | Training dashboard. Talks only to the validator. | `front`, `core` | – |
| `validator` | `validator` | Python, Flask, SQLite | Lab state, challenge values, seeding and mode of workers, completion rules, resets. | `core`, `labnet` | – |
| 62 lab workers | `worker-python`, `worker-php`, `worker-java`, `worker-node` | see the lab table | Evaluate one lab's templates or expressions, vulnerable or secure. | `labnet` | – |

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
| 14 | REST-01 | `api-rest-quote-notes` | `api-quote-notes` | worker-python | `api_quote_notes` | `quote.preview` |
| 15 | REST-02 | `api-rest-partner-message` | `api-partner-message` | worker-php | `PartnerMessage` | `partner_message.preview` |
| 16 | REST-03 | `api-rest-legacy-statement` | `api-legacy-statement` | worker-java | `LegacyStatement` | `statement.render` |
| 17 | REST-04 | `api-rest-report-fields` | `api-report-fields` | worker-python | `api_report_fields` | `report.render` |
| 18 | REST-05 | `api-rest-batch-notify` | `api-batch-notify` | worker-python | `api_batch_notify` | `notification.check` |
| 19 | REST-06 | `api-rest-ledger-cursor` | `api-ledger-cursor` | worker-php | `LedgerCursor` | `ledger.compute` |
| 20 | REST-07 | `api-rest-receipt-override` | `api-receipt-template` | worker-python | `api_receipt_template` | `receipt.render` |
| 21 | REST-08 | `api-rest-internal-rules` | `api-internal-rules` | worker-java | `InternalRules` | `rule.evaluate` |
| 22 | REST-09 | `api-rest-webhook-transform` | `api-webhook-transform` | worker-node | `webhook_transform` | `webhook.test` |
| 23 | SOAP-01 | `api-soap-letter-closing` | `api-soap-letter` | worker-python | `api_soap_letter` | `api.soap.letter` |
| 24 | SOAP-02 | `api-soap-email-action` | `api-soap-email` | worker-php | `SoapEmailPreview` | `api.soap.email` |
| 25 | SOAP-03 | `api-soap-statement-12` | `api-soap-statement` | worker-java | `SoapStatement` | `api.soap.statement` |
| 26 | SOAP-04 | `api-soap-template-faults` | `api-soap-validate` | worker-python | `api_soap_validate` | `api.soap.validate` |
| 27 | SOAP-05 | `api-soap-report-namespace` | `api-soap-report` | worker-python | `api_soap_report` | `api.soap.report` |
| 28 | SOAP-06 | `api-soap-rating-charrefs` | `api-soap-rating` | worker-python | `api_soap_rating` | `api.soap.rating` |
| 29 | SOAP-07 | `api-soap-clause-wsse` | `api-soap-clause` | worker-java | `SoapClause` | `api.soap.clause` |
| 30 | SOAP-08 | `api-soap-transform-steps` | `api-soap-transform` | worker-node | `soap_transform` | `api.soap.transform` |
| 31 | GQL-01 | `api-gql-report-title` | `api-gql-title` | worker-python | `api_gql_title` | `api.gql.title` |
| 32 | GQL-02 | `api-gql-template-fragment` | `api-gql-snippet` | worker-php | `GqlSnippet` | `api.gql.snippet` |
| 33 | GQL-03 | `api-gql-alias-oracle` | `api-gql-deliverable` | worker-python | `api_gql_deliverable` | `api.gql.deliverable` |
| 34 | GQL-04 | `api-gql-partner-suggestions` | `api-gql-layout` | worker-python | `api_gql_layout` | `api.gql.layout` |
| 35 | GQL-05 | `api-gql-column-input` | `api-gql-columns` | worker-php | `GqlColumns` | `api.gql.columns` |
| 36 | GQL-06 | `api-gql-nested-layout` | `api-gql-document` | worker-java | `GqlDocument` | `api.gql.document` |
| 37 | GQL-07 | `api-gql-approval-mutation` | `api-gql-routing` | worker-java | `GqlRouting` | `api.gql.routing` |
| 38 | GQL-08 | `api-gql-transform-scalar` | `api-gql-transform` | worker-node | `gql_transform` | `api.gql.transform` |
| 39 | REST-VH-01 | `api-rest-vh-legacy-dialect` | `api-vh-dialect` | worker-php | `VhPartnerDialect` | `partner_message.render` |
| 40 | REST-VH-02 | `api-rest-vh-status-oracle` | `api-vh-dry-run` | worker-python | `api_vh_dry_run` | `notification.dry_run` |
| 41 | REST-VH-03 | `api-rest-vh-routing-reflection` | `api-vh-routing` | worker-java | `VhRoutingRules` | `routing.rule_test` |
| 42 | REST-VH-04 | `api-rest-vh-automation-import` | `api-vh-automation` | worker-node | `vh_automation_import` | `automation_bundle.import`, `automation_bundle.dry_run` |
| 43 | REST-INS-01 | `api-rest-ins-partner-pricing` | `api-ins-pricing` | worker-python | `api_ins_partner_pricing` | `portal.welcome_preview`, `oauth.client_token`, `oauth.token_check`, `quote.simulate` |
| 44 | REST-INS-02 | `api-rest-ins-signed-exports` | `api-ins-exports` | worker-python | `api_ins_signed_exports` | `export.pattern_check`, `export.template_list`, `export.template_upload`, `export.render` |
| 45 | REST-INS-03 | `api-rest-ins-ledger-session` | `api-ins-ledger` | worker-php | `InsLedgerSession` | `dunning.preview`, `ledger.session_open`, `ledger.column_put`, `ledger.custom_view` |
| 46 | REST-INS-04 | `api-rest-ins-signed-automation` | `api-ins-automation` | worker-node | `ins_signed_automation` | `form.rule_test`, `signed_automation.import`, `signed_automation.list`, `signed_automation.dry_run` |
| 47 | SOAP-VH-01 | `api-soap-vh-mtom-cover-note` | `api-vh-cover-note` | worker-python | `api_vh_cover_note` | `cover_note.render` |
| 48 | SOAP-VH-02 | `api-soap-vh-utf16-footer` | `api-vh-footer` | worker-python | `api_vh_footer` | `report_footer.render` |
| 49 | SOAP-VH-03 | `api-soap-vh-digest-timing` | `api-vh-digest` | worker-php | `VhDigestQueue` | `digest.queue` |
| 50 | SOAP-VH-04 | `api-soap-vh-rating-nfkc` | `api-vh-rating` | worker-python | `api_vh_rating` | `rating.quote_v2` |
| 51 | SOAP-INS-01 | `api-soap-ins-countersigned` | `api-ins-contracts` | worker-java | `InsCountersigned` | `contract.approval_check`, `contract_layout.upload`, `contract_layout.list`, `contract.render_countersigned` |
| 52 | SOAP-INS-02 | `api-soap-ins-approval-bridge` | `api-ins-bridge` | worker-java | `InsApprovalBridge` | `approval.notice_preview`, `approval.bridge_route` |
| 53 | SOAP-INS-03 | `api-soap-ins-rate-cards` | `api-ins-rate-cards` | worker-python | `api_ins_rate_cards` | `rate_card.validate`, `rate_card.import`, `rate_card.list`, `rate_card.quote` |
| 54 | SOAP-INS-04 | `api-soap-ins-partner-triggers` | `api-ins-triggers` | worker-node | `ins_partner_triggers` | `trigger.describe`, `trigger.register`, `trigger.list`, `trigger.fire` |
| 55 | GQL-VH-01 | `api-gql-vh-square-syntax` | `api-vh-layout` | worker-java | `VhLayoutSyntax` | `layout_preview.render` |
| 56 | GQL-VH-02 | `api-gql-vh-batched-oracle` | `api-vh-deliverability` | worker-python | `api_vh_deliverability` | `deliverability.check` |
| 57 | GQL-VH-03 | `api-gql-vh-literal-escapes` | `api-vh-email-blocks` | worker-php | `VhEmailBlocks` | `email_block.preview` |
| 58 | GQL-VH-04 | `api-gql-vh-theme-snippets` | `api-vh-themes` | worker-python | `api_vh_themes` | `theme.preview` |
| 59 | GQL-INS-01 | `api-gql-ins-shared-dashboards` | `api-ins-dashboards` | worker-php | `InsSharedDashboards` | `template.lint`, `dashboard.import`, `dashboard.list`, `dashboard.view` |
| 60 | GQL-INS-02 | `api-gql-ins-helpdesk-integration` | `api-ins-helpdesk` | worker-python | `api_ins_helpdesk` | `helpdesk.signature_preview`, `helpdesk.token_check`, `reply_template.upsert`, `reply_template.list`, `reply_template.preview` |
| 61 | GQL-INS-03 | `api-gql-ins-inbound-events` | `api-ins-inbound` | worker-node | `ins_inbound_events` | `automation.guard`, `inbound_event.receive`, `inbound_event.list`, `inbound_event.replay` |
| 62 | GQL-INS-04 | `api-gql-ins-delegated-routing` | `api-ins-delegation` | worker-java | `InsDelegatedRouting` | `document_template.check`, `delegation.grant`, `delegation.status`, `legacy_route.simulate` |

Difficulty: SSTI-01, SSTI-02, REST-01, REST-02, REST-03, SOAP-01, SOAP-02, SOAP-03, GQL-01, GQL-02 Beginner ·
SSTI-03, SSTI-04, SSTI-05, CI-02, CI-03, REST-04, REST-05, REST-06, SOAP-04, SOAP-05, SOAP-06, GQL-03, GQL-04, GQL-05
Intermediate · SSTI-06, SSTI-07, SSTI-08, CI-01, CI-04, CI-05, REST-07, REST-08, REST-09, SOAP-07, SOAP-08, GQL-06,
GQL-07, GQL-08 Advanced · REST-VH-01–04, SOAP-VH-01–04, GQL-VH-01–04 Very Hard · REST-INS-01–04, SOAP-INS-01–04,
GQL-INS-01–04 Insane.

The REST labs (category `rest-api`) reach the same kinds of flaw through NexaFlow's REST API; each one names the
injection category it teaches as its `technique` (REST-01–03 basic, REST-04 context, REST-05 blind, REST-06 and
REST-08 expression, REST-07 advanced, REST-09 scripting). The SOAP labs (category `soap-api`) do the same through
NexaFlow's SOAP services (SOAP-01–03 basic, SOAP-04 blind, SOAP-05 context, SOAP-06 expression, SOAP-07 advanced,
SOAP-08 scripting), and the GraphQL labs (category `graphql-api`) through its GraphQL API (GQL-01–02 basic, GQL-03
blind, GQL-04 context, GQL-05 and GQL-07 expression, GQL-06 advanced, GQL-08 scripting).

The Very Hard REST labs put one technique behind layered defences (REST-VH-01 basic behind the API firewall and a
template dialect only a header or the v1 route selects, REST-VH-02 blind through a status-only dry run with a merge
patch and a firewall, REST-VH-03 expression behind a firewall and a type allowlist, REST-VH-04 scripting in a
hardened `vm` context). The Insane REST labs are chains of four steps through the REST API and NexaFlow's pages; their
manifests list the steps under `chain` and the techniques used under `techniques` (REST-INS-01 context then
expression, REST-INS-02 blind then advanced, REST-INS-03 context then expression, REST-INS-04 blind then scripting).

The Very Hard SOAP labs put one technique behind the XML firewall of a version 2 service (SOAP-VH-01 basic behind
rules on the parsed message, past which an MTOM attachment travels; SOAP-VH-02 context behind rules on the raw
request, which read it as UTF-8; SOAP-VH-03 blind through a digest queue that always answers the same, with a
calibrated timing oracle; SOAP-VH-04 expression behind rules that do not normalise identifiers). The Insane SOAP
labs are chains of three or four steps through the SOAP services, operations the Developers page does not list,
and NexaFlow's pages (SOAP-INS-01 blind then advanced, SOAP-INS-02 context then expression, SOAP-INS-03 blind then
expression, SOAP-INS-04 context then scripting).

The Very Hard GraphQL labs put one technique behind the API's own defences (GQL-VH-01 basic behind request rules on
the decoded strings, past which an enum value only introspection shows switches the template syntax; GQL-VH-02 blind
behind alias, cost and rate limits on `/graphql/notifications`, which still takes a batch of operations in one
request; GQL-VH-03 context behind request rules that read the query as it was sent, while the parser decodes
`\uXXXX` escapes in string literals; GQL-VH-04 advanced behind a theme scanner, with the snippets rendered outside the
layout's sandbox). The Insane GraphQL labs are chains of three steps through the GraphQL API, fields only
introspection shows or a schema that changes with a header or the account's state, NexaFlow's pages and, for
GQL-INS-03, a REST route (GQL-INS-01 blind then expression, GQL-INS-02 context then advanced, GQL-INS-03 blind then
scripting, GQL-INS-04 blind then expression).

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
   │   api-* (the REST, SOAP and GraphQL API labs' workers)                            │
   └──────────────────────────────────────────────────────────────────────────────────┘
```

Subnets are pinned (`.env`): edge `172.30.50.0/24`, front `.51`, core `.52`, labnet `.53`. The isolated test
project uses `172.30.56–59.0/24`, and the `main.py --self-test` copy uses `172.30.90–93.0/24`.

## Secrets and keys (in `.env`, which `./nexaflow` creates from `.env.example`: every `change-me` becomes random hex)

| Variable | Held by | Header | Purpose |
|---|---|---|---|
| `SERVICE_KEY` | web, jobs, every worker (not the validator, which never calls a worker operation) | `X-NexaFlow-Service-Key` | Calls to `POST /v1/ops/<op>` |
| `WORKER_KEY_<NAME>` (62, e.g. `WORKER_KEY_RENDER_INVOICE`) | validator; worker `<name>` as `WORKER_CONTROL_KEY` | `X-Worker-Control-Key` | A worker's control API. Each worker accepts only its own key. |
| `OBSERVER_TOKEN` | web, jobs, validator | `X-Observer-Token` | `POST /v1/observations` |
| `ACADEMY_TOKEN` | academy, validator | `X-Academy-Token` | Validator lab API |
| `LAB_CONTROL_TOKEN` | validator, web (and jobs) | `X-Lab-Control-Token` | `web:9000/internal/fixtures/restore` |
| `DB_ADMIN_PASSWORD`, `DB_APP_PASSWORD` | db; web and jobs (app role only) | – | PostgreSQL |
| `WEB_SECRET_KEY`, `ACADEMY_SECRET_KEY` | web (and jobs), academy | – | Session signing; `WEB_SECRET_KEY` also derives every account's API key |
| `LAB_ACCOUNT_PASSWORD` | web (and jobs), academy | – | Password of the seven published accounts (default `NexaFlow!2026`, not randomised) |

Workers never receive the observer, academy, lab-control or database secrets. The credentials the Insane labs'
services use are not in `.env`: each worker derives its own from its node token (see the end of
[Operations](#operations-parameters-and-results)).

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
untrusted evaluation, vulnerable or secure. The supervisor kills the executor (its process group; for Java its
descendants, then the JVM) when the wall-clock budget runs out and returns 504. Every operation has its own budget
in the lab module (`OPERATIONS` / `budgets()`):

| Budget | Operations |
|---|---|
| 1 s | `automation.guard` |
| 3 s | `pricing.test`, `validation.test`, `report.compute`, `routing.test`, `automation.lint`, `ledger.compute`, `rule.evaluate`, `webhook.test`, `api.soap.rating`, `api.soap.transform`, `api.gql.columns`, `api.gql.routing`, `api.gql.transform`, `automation_bundle.import`, `oauth.client_token`, `oauth.token_check`, `export.pattern_check`, `export.template_list`, `export.template_upload`, `ledger.session_open`, `ledger.column_put`, `form.rule_test`, `signed_automation.import`, `signed_automation.list`, `cover_note.render`, `report_footer.render`, `rating.quote_v2`, `contract_layout.upload`, `contract_layout.list`, `rate_card.validate`, `rate_card.import`, `rate_card.list`, `rate_card.quote`, `trigger.describe`, `trigger.register`, `trigger.list`, `deliverability.check`, `template.lint`, `dashboard.import`, `dashboard.list`, `helpdesk.token_check`, `reply_template.upsert`, `reply_template.list`, `inbound_event.receive`, `inbound_event.list`, `delegation.grant`, `delegation.status` |
| 4 s | `routing.rule_test`, `contract.approval_check`, `approval.notice_preview`, `approval.bridge_route`, `layout_preview.render`, `document_template.check`, `legacy_route.simulate` |
| 5 s | every other operation |
| 6 s | `digest.queue` |
| 12 s | `document.export` |

NexaFlow's client (`workers.py`, `TIMEOUTS`) waits longer than the budget: 18 s for `document.export`, 12 s for
`report.compute` and `digest.queue`, 10 s for `automation.run` and every operation the map does not name, and 8 s
for the 32 others it names (the rule, formula, condition and script evaluations, and most of the hard labs' renders,
dry runs and replays). A call that runs out on NexaFlow's side shows *The request took too long to process.* and
sends no observation.

Input caps are set per lab: templates at most 20 000 characters (several labs 1 000 to 8 000), formulas, rules and
conditions 400 to 1 000 (500 in most labs), scripts 8 000. Output cap 64 KB (Python and PHP cut each text field,
Node answers 500 for a larger result, Java's template output stops with an error).

* Python: a child forked per evaluation from a fork server, with `RLIMIT_CPU` (budget + 1 s), `RLIMIT_AS` 384 MB,
  `RLIMIT_FSIZE` 1 MB, `RLIMIT_NOFILE` 64, `RLIMIT_CORE` 0.
* Node: `child_process.fork()` per evaluation (detached, minimal environment) with `--max-old-space-size=64
  --v8-pool-size=1`, plus `--disallow-code-generation-from-strings` in secure mode.
* PHP: `proc_open` of `setsid php` per evaluation (minimal environment) with `memory_limit=64M` and
  `max_execution_time` = budget + 2 s.
* Java: one warm child JVM (`-Xmx128m -XX:MaxMetaspaceSize=96m -Xss512k -XX:+UseSerialGC -XX:-UsePerfData`, cleared
  environment), respawned on timeout, crash (exit, broken pipe or invalid answer), out of memory (the request gets
  422), mode switch and reset.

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
| `pricing.test` | `formula`, `quote` {subtotal, quantity, customer {segment, region, years}} | `{"value", "numeric"}` (booleans are returned as JSON booleans, other non-numeric values as their `repr` string, both with `numeric=false`) |
| `validation.test` | `rule`, `value` (str), `record` {field: value} | `{"value"}` (JSON value the rule returned) |
| `report.compute` | `rows` [{field: value}], `columns` [{label, formula}] (placeholders `{amount}`) | `{"values": [[cell, ...], ...]}` (one list per row, one cell per column) |
| `routing.test` | `condition`, `request` {amount, currency, department, costCenter, vendor, category, requester} | `{"value", "matched"}` |
| `automation.lint` | `script` | `{"valid": true}` (422 with the parser message otherwise) |
| `automation.run` | `script`, `event`, `record` {invoice_number, customer, amount, currency, paid_at, method} | `{"status": "succeeded" \| "failed", "log": [str], "actions": [{...}]}` |
| `quote.preview` | `quote` {number, issue_date, valid_until, currency, subtotal, tax_total, total, customer {...}, lines [{sku, description, quantity, unit_price, line_total}]}, `notes` [{audience, text}], `org` {...} | `{"html"}` (customer-audience notes under the totals) |
| `partner_message.preview` | `format` (`json` \| `form` \| `xml`), `subject`, `body` (merge tags), `sample` (as `email.preview`) | `{"format", "subject", "html"}` |
| `statement.render` | `statement` {customer {...}, period {from, to}, currency, invoices [{number, issue_date, due_date, status, total, paid, balance}], totals {invoiced, paid, balance}, org {...}}, `footer` (str, v1 only; v2 sends "") | `{"html"}` |
| `report.render` | `header` (Django template), `report` {id, name, description, dataset, period, row_count, generated_at, owner} | `{"header_html"}` |
| `notification.check` | `subject`, `body`, `sample` (as `notification.test`) | `{"deliverable": bool}` (rendered text is never returned) |
| `ledger.compute` | `rows` [{invoice_number, customer, issue_date, due_date, status, currency, amount, paid, balance, days_overdue}], `columns` {name: formula} (placeholders `{amount}`) | `{"values": [{name: cell}, ...]}` (one object per row) |
| `receipt.render` | `payment` {id, reference, amount, currency, method, paid_at, invoice_number, customer {...}}, `org` {...}, `template` (draft; empty renders the published receipt) | `{"source": "published" \| "draft", "html"}` |
| `rule.evaluate` | `condition`, `request` {number, amount, currency, department, costCenter, category, vendor, requester} | `{"value", "matched"}` |
| `webhook.test` | `webhook` {name, url}, `event`, `payload` {...}, `transform` (name or object) | `{"request": {"method", "url", "headers", "body"}, "delivered": false}` |
| `api.soap.letter` | `letter` {date, reference, subject}, `body`, `closing`, `customer` {name, contact_name, address_line1, city, postcode, country}, `sender` {full_name, title, company, email}, `org` {...} | `{"html"}` |
| `api.soap.email` | `operation` (`PreviewTemplate` \| `PreviewEmail`), `subject`, `body` (merge tags), `sample` (as `email.preview`) | `{"subject", "html"}` |
| `api.soap.statement` | `statement` (as `statement.render`), `remark` | `{"html"}` |
| `api.soap.validate` | `subject`, `body`, `sample` (as `notification.test`) | `{"valid": true}` (422 *The template is not valid.* otherwise; rendered text is never returned) |
| `api.soap.report` | `header` (Django template), `report` {id, name, title, description, dataset, period, row_count, generated_at, owner} | `{"header_html"}` |
| `api.soap.rating` | `formula`, `quote` {subtotal, quantity, customer {segment, region, years}} | `{"value", "numeric"}` |
| `api.soap.clause` | `clause` (key), `signatory` (the WS-Security Username), `customer` {...}, `contract` {number, start_date, term_months, value, currency, payment_days}, `org` {...}, `generated_on` | `{"clause", "title", "html"}` |
| `api.soap.transform` | `event`, `record` {...}, `steps` [{kind: map\|set\|pick, fields [{from, to} \| {name, value} \| {name}]} \| {kind: script, source}] | `{"event", "record", "steps_applied"}` |
| `api.gql.title` | `report` {id, name, description, dataset, period, owner, generated_at, row_count}, `title` (the deprecated `titleTemplate`; empty prints the report's name), `columns` [label], `rows` [[cell]], `org` {name, legal_name, website} | `{"html"}` |
| `api.gql.snippet` | `subject`, `body` (merge tags), `sample` (as `email.preview`) | `{"subject", "html"}` |
| `api.gql.deliverable` | `subject`, `body`, `sample` (as `notification.test`) | `{"deliverable": bool}` (422 otherwise; rendered text is never returned) |
| `api.gql.layout` | `header` (Django template; the report's saved layout when none is sent), `report` {id, name, title, description, dataset, period, row_count, generated_at, owner} | `{"header_html"}` |
| `api.gql.columns` | `dataset`, `rows` [{field: value}], `columns` [{label, formula}] (placeholders `{amount}`) | `{"values": [[cell, ...], ...]}` (one list per row) |
| `api.gql.document` | `document` {id, title, status, body}, `customer` {name, account_number, address_line1, city, postcode, country, contact_name}, `sender` {...}, `org` {name, legal_name, address}, `today`, `layout` (empty uses the standard page) | `{"title", "html"}` |
| `api.gql.routing` | `condition`, `request` {number, amount, currency, department, category, requester} | `{"value", "matched"}` |
| `api.gql.transform` | `event`, `record` {...}, `transform` (name or object: pick \| rename \| script) | `{"transform", "body"}` |
| `partner_message.render` | `format` (`json` \| `form` \| `xml`), `dialect` (`standard` \| `legacy`), `subject`, `body`, `sample` (as `email.preview`) | `{"format", "dialect", "subject", "html"}` |
| `notification.dry_run` | `subject`, `body` (the saved notification with the merge patch applied), `sample` (as `notification.test`) | `{"deliverable": bool}` (false for an empty body; 422 when the template does not render; rendered text is never returned) |
| `routing.rule_test` | `combinator` (`all` \| `any`), `conditions` [{path, expr}], `request` {number, amount, currency, department, costCenter, category, vendor, requester} | `{"matched", "conditions": [{path, value, met}]}` |
| `automation_bundle.import` | `name`, `event`, `steps` [{type: tag\|notify\|set\|script, …}] | `{"id" (imp_…), "name", "event", "steps"}` (`steps` is the number of steps) |
| `automation_bundle.dry_run` | `id`, `event`, `payloads` {event: record} | `{"id", "name", "event", "dry_run", "steps": [{step, type, status, result?}], "actions", "log", "record"}` |
| `portal.welcome_preview` | `template` (Django), `partner` {company, contact_name, tier} | `{"html"}` |
| `oauth.client_token` | `client_id`, `client_secret`, `scope` | `{"access_token", "token_type", "expires_in", "scope"}` (422 for a wrong client or scope) |
| `oauth.token_check` | `token` | `{"active", "client_id"?, "scope"?}` |
| `quote.simulate` | `token`, `formula` (NexaFlow sends `subtotal * 0.04` when the partner sends none), `quote` {subtotal, quantity, customer {segment, region, years}} | `{"value", "numeric"}` (422 without an active access token) |
| `export.pattern_check` | `pattern`, `period`, `report` {id, name, slug, dataset} | `{"valid": true}` (422 otherwise; the file name is never returned) |
| `export.template_list` | – | `{"templates": [{id, name, signed, uploaded_by, uploaded_at}]}` |
| `export.template_upload` | `name`, `body`, `signature` (optional, 64 hex), `uploaded_by` | `{"id" (et_…), "name", "signed"}` (422 when the signature does not match) |
| `export.render` | `id`, `report` {id, name, dataset}, `rows` [{invoice_number, customer, issue_date, due_date, status, total}] (at most 200) | `{"name", "signed", "content"}` |
| `dunning.preview` | `template` (Twig), `invoice` {number, issue_date, due_date, currency, total, balance, days_overdue}, `customer` {name, contact_name, address_line1, city, postcode} | `{"html"}` |
| `ledger.session_open` | `account`, `password` | `{"session" (lss_…), "account", "expires_in"}` |
| `ledger.column_put` | `session`, `name`, `label`, `formula` (placeholders `{balance}`) | `{"name", "label", "formula", "status": "saved", "view"}` |
| `ledger.custom_view` | `rows` [{invoice_number, customer, issue_date, due_date, status, currency, amount, paid, balance, days_overdue}] | `{"columns": [{name, label}], "values": [{name: cell}, ...]}` (the saved columns, one object per row) |
| `form.rule_test` | `rule`, `value`, `record` {field: value}, `form` {id, key, name} | `{"valid": bool}` |
| `signed_automation.import` | `name`, `event`, `script`, `signature` (64 hex), `imported_by` | `{"id" (sig_…), "name", "event", "signed": true}` (422 when the signature does not match) |
| `signed_automation.list` | – | `{"automations": [{id, name, event, imported_by, imported_at}]}` |
| `signed_automation.dry_run` | `id`, `event`, `payloads` {event: record} | `{"id", "name", "event", "dry_run", "signed", "log", "actions", "result"}` |
| `cover_note.render` | `subject`, `note`, `letter` {date, reference}, `customer` {name, address_line1, city, postcode, country, contact_name}, `sender` {full_name, title, company, email}, `org` {...} | `{"html"}` |
| `report_footer.render` | `footer`, `report` {id, title, dataset, period, row_count, generated_at, owner} | `{"footer_html"}` |
| `digest.queue` | `subject`, `body`, `sample` {approvals [{number, amount, currency, department, requester, vendor, …}], approver {full_name, email}, workflow {name}} | `{"queued": true, "digest"}` (NexaFlow answers *accepted* whatever the result) |
| `rating.quote_v2` | `formula`, `quote` {subtotal, quantity, customer {segment, region, years}} | `{"value", "numeric"}` |
| `contract.approval_check` | `condition`, `approval` {contract {number, value, termMonths, currency, paymentDays, startDate}, customer {name, accountNumber, segment}, requestedBy} | `{"approved": bool}` |
| `contract_layout.upload` | `name`, `body`, `countersignature` (optional, 64 hex), `uploaded_by` | `{"id" (cl_…), "name", "countersigned"}` (422 when the countersignature does not match) |
| `contract_layout.list` | – | `{"layouts": [{id, name, countersigned, uploaded_by, uploaded_at}]}` |
| `contract.render_countersigned` | `id`, `signatory`, `customer` {name, account_number, address_line1, city, postcode}, `contract` {number, start_date, term_months, value, currency, payment_days}, `org` {name, legal_name, address}, `generated_on` | `{"id", "name", "countersigned", "html"}` |
| `approval.notice_preview` | `template`, `notice` {request {number, amount, currency, department, cost_center, vendor, description, requester}, approver {full_name, email}, channel} | `{"html"}` |
| `approval.bridge_route` | `account`, `password` (the UsernameToken), `condition`, `request` {number, amount, currency, department, costCenter, vendor, category, requester} | `{"authenticated": false}` or `{"authenticated": true, "matched", "value"}` (`value` as a string) |
| `rate_card.validate` | `description`, `partner` (code), `card` {name, tier, currency} | `{"valid": true}` (422 *The description is not valid: <exception class name>* otherwise) |
| `rate_card.import` | `name`, `csv` (partner_code, partner_key, tier, min_quantity, discount_formula), `imported_by` | `{"id" (rc_…), "name", "partner_code", "tiers"}` (422 *Row n: …* otherwise) |
| `rate_card.list` | – | `{"cards": [{id, name, partner_code, partner_name, tiers, imported_by, imported_at}], "partners": [{code, name}]}` |
| `rate_card.quote` | `id`, `quote` {subtotal, quantity, customer {segment, region, years}} | `{"card", "tier", "value", "numeric"}` |
| `trigger.describe` | `event`, `description`, `record` {...} | `{"text"}` |
| `trigger.register` | `name`, `event`, `script`, `secret` (optional, the integration's webhook secret), `registered_by` | `{"id" (trg_…), "name", "event", "verified"}` (422 when the secret does not match) |
| `trigger.list` | – | `{"triggers": [{id, name, event, verified, registered_by, registered_at}]}` |
| `trigger.fire` | `id`, `records` {event: record} | `{"id", "name", "event", "verified", "log", "actions" [str], "result"}` (`result` is JSON text or null) |
| `layout_preview.render` | `body`, `syntax` (`standard` \| `square_bracket`), `customer` {name, account_number, contact_name, city, country}, `document` {title, reference, date}, `sender` {full_name, title, company}, `org` {name, legal_name} | `{"syntax", "html"}` (422 for another syntax) |
| `deliverability.check` | `subject`, `body`, `sample` {request {number, amount, currency, department, cost_center, vendor, description, requester}, approver {full_name, email}, workflow {name, step}} | `{"deliverable": bool}` (false when the template does not render; 422 for an empty body) |
| `email_block.preview` | `body` (merge tags `{contact.first_name}`), `sample` {contact {first_name, last_name, company, email}, campaign {name, offer_code, expires}, sender {name, company, email}} | `{"html"}` |
| `theme.preview` | `name`, `layout`, `snippets` [{name, body}], `page` {...}, `org` {name, support_email} | `{"html"}` |
| `template.lint` | `body` (a widget caption) | `{"ok": bool}` |
| `dashboard.import` | `name`, `definition` (JSON: title, widgets [{title, formula, format}]), `signature` (optional, 64 hex), `imported_by` | `{"id" (dsh_…), "name", "signed", "widgets"}` (422 when the signature does not match) |
| `dashboard.list` | – | `{"dashboards": [{id, name, signed, widgets, imported_by, imported_at}]}` |
| `dashboard.view` | `id`, `metrics` {invoice_total, paid_total, overdue_total, open_invoices, overdue_invoices, customers} | `{"id", "name", "signed", "widgets": [{title, format, value}]}` |
| `helpdesk.signature_preview` | `template`, `agent` {...} | `{"html"}` |
| `helpdesk.token_check` | `token` | `{"active": false}` or `{"active": true, "client_id", "scopes"}` |
| `reply_template.upsert` | `token`, `key`, `name`, `body`, `updated_by` | `{"id" (rt_…), "key", "name", "source", "updated_at"}` (422 when the token is not valid, as for the two below) |
| `reply_template.list` | `token` | `{"templates": [{id, key, name, source, updated_by, updated_at}]}` |
| `reply_template.preview` | `token`, `id`, `ticket` {...}, `agent` {full_name, first_name} | `{"id", "key", "name", "text"}` |
| `automation.guard` | `expression`, `event`, `record` {...} | `{"value": bool}` |
| `inbound_event.receive` | `source`, `body` (the raw request body), `signature` (`sha256=<hex>`) | `{"id" (evt_…), "event", "verified": true, "status": "accepted"}` (422 when the signature does not match) |
| `inbound_event.list` | – | `{"events": [{id, source, event, reference, received_at, verified}]}` |
| `inbound_event.replay` | `id` | `{"id", "source", "event", "verified", "log", "actions", "result"}` |
| `document_template.check` | `layout`, `approval` {request {number, amount, currency, department, cost_center, vendor, requester}, approver {full_name, email}} | `{"renders": bool}` |
| `delegation.grant` | `account`, `code` | `{"granted": true, "account", "scope", "expires_in"}` (422 when the code is not valid) |
| `delegation.status` | `account` | `{"delegated": bool}` |
| `legacy_route.simulate` | `account`, `condition`, `request` {number, amount, currency, department, costCenter, category, requester} | `{"matched", "value"}` (`value` as a string; 422 without a delegation) |

The Insane labs' services hold credentials of their own (the partner portal's OAuth client secret and access token,
the export and automation signing keys, the ledger service password and session, the contracts office's countersign
key, the approval bridge's password, the partners' rate card keys, the integration's webhook secret, the
dashboard share secret, the helpdesk integration token, the inbound signing secret, the approval delegate code).
None is in `.env` or NexaFlow's database: each worker derives its own as the first 16 to 32 hex characters of
HMAC-SHA256(node token, label), some with a prefix (`nfp_`, `lss_`, `hdi_`), so they change at every reset and none
of them reveals the node token (`chain.py`, `Chain.php`, `chain.js`, `Chain.java`). Records a service keeps between
requests (uploaded export templates, imported and signed automations, saved ledger columns, contract layouts, rate
cards, partner triggers, shared dashboards, reply templates, inbound events, delegations) live in
`WORKER_STATE_DIR/records/<name>.json` (the last 50 of each), survive a mode switch and are wiped at every reset.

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
| `GET /v1/labs/<id>` | `lab` (checked live with the worker unless `?live=0`) plus `"activity": [{at, operation, trigger, mode, status, elapsed_ms, outcome, summary}]` (last 20) |
| `POST /v1/labs/<id>/launch` | Switch the worker to vulnerable mode and make sure it is seeded. Returns `lab`. |
| `POST /v1/labs/<id>/mode` `{"mode"}` | Returns `lab`. |
| `POST /v1/labs/<id>/reset` | New challenge values, worker reset with the seed, web dataset restore, observations cleared. Returns `lab` plus `"ok"` and `"problems"`. |
| `POST /v1/labs/<id>/submit` `{"engine"}` or `{"secret"}` | `{"accepted": bool, "message", "lab"}` |
| `POST /v1/reset-all` | Every lab reset and the whole NexaFlow dataset restored. `{"ok", "problems", "labs"}` |
| `GET /v1/workers/<name>/info` | The worker's isolation self-report. |
| `GET /v1/environment` | `{"web": bool, "workers": {name: {"lab_id", "online", "mode", "seeded", "error"}}}` |

`lab` = `{"lab_id", "code", "worker", "mode", "worker_mode", "worker_online", "worker_error", "seeded", "solved",
"solved_at", "evidence": [{"at", "summary"}], "challenge": {...}, "completion_type", "submissions": {"kind",
"engine": bool, "designated": bool, "attempts": n}, "last_reset_at", "generation", "observations"}` (`generation`
increases with every reset). `challenge` exposes only what the learner must see: `{"operands": [a, b]}` for the
`designated-value` labs (the first row of the table below), `{}` otherwise. Secrets never leave the
validator except to their own worker.

`python -m validator.reset <lab-id>|all` performs the same resets from the command line (used by `./nexaflow reset`).
A reconciler runs every 5 s: a worker reporting `seeded=false` (restart) is reseeded with the **stored**
challenge values, and a mode mismatch is corrected.

### Challenge values (per reset)

| Labs | Values |
|---|---|
| SSTI-01, SSTI-02, REST-01, REST-02, REST-03, SOAP-01, SOAP-02, SOAP-03, GQL-01, GQL-02, REST-VH-01, SOAP-VH-01, GQL-VH-01 | `operands` [a, b], random integers 1000–9999 |
| SSTI-03, REST-04, SOAP-05, GQL-04, SOAP-VH-02, GQL-VH-03 | `values.erp_api_key` = `erp-` + 24 hex |
| SSTI-04, REST-05, SOAP-04, GQL-03, REST-VH-02, SOAP-VH-03, GQL-VH-02 | `values.relay_password` = 8 characters from `[a-z0-9]` |
| every lab | `node_token` = 32 hex (written by every worker; the objective for SSTI-06/07/08, CI-01..05, REST-06..09, SOAP-06..08, GQL-05..08, REST-VH-03..04, REST-INS-01..04, SOAP-VH-04, SOAP-INS-01..04, GQL-VH-04 and GQL-INS-01..04) |

### Completion rules

Every rule needs an observation from the lab's own worker, of the lab's `completion.operation` (for an Insane lab,
the operation of its chain's last step, such as `quote.simulate` or `legacy_route.simulate`), with
`worker_mode == "vulnerable"` while the validator's own record also says vulnerable. "Not in any input" means: not
in any input value and not in all input values joined together.

| `completion.type` | Rule |
|---|---|
| `designated-value` | `str(a*b)` in `output_text` and not in any input. SSTI-02 also needs a correct `engine` submission (`twig`, or `Twig 3`, `Twig (PHP)`; case-insensitive), in either order. |
| `context-disclosure` | `values.erp_api_key` in `output_text` and not in any input. |
| `node-token` | node token in `output_text` and not in any input. |
| `node-token-event` | as `node-token`, with `trigger == "event"`. |
| `submitted-secret` | the submitted secret equals `values.relay_password`, and at least one vulnerable observation of the lab's operation (`notification.test` for SSTI-04, `notification.check` for REST-05, `api.soap.validate` for SOAP-04, `api.gql.deliverable` for GQL-03, `notification.dry_run` for REST-VH-02, `digest.queue` for SOAP-VH-03 or `deliverability.check` for GQL-VH-02) exists since the last reset. |
| `timing` | `operation == "document.export"`, `trigger == "queue"`, `worker_status == "ok"`, `threshold_ms` (4000) ≤ `elapsed_ms` ≤ 14000. |

## REST API (`/api`, on NexaFlow's port through the gateway)

NexaFlow's partner and mobile API (`services/web/nexaflow/api/`). It uses the same data, accounts and permissions as
the web pages. The handlers only check the request, load NexaFlow records and call the lab's worker operation through
`workers.call()` (which relays the observation, `actor` = the key's username; on the routes without a key, the OAuth
client id, `partner`, the service account or `inbound:<source>`); nothing is evaluated in NexaFlow.

* **Keys.** Every account has one: `nfk_` + the first 32 hex characters of HMAC-SHA256(`WEB_SECRET_KEY`, username),
  computed on demand (nothing stored). Shown on `/account` (**API access**) and `/developers`. Sent as `X-API-Key` or
  `Authorization: Bearer <key>`; otherwise `401` with `WWW-Authenticate: Bearer`. Sessions and CSRF tokens play no part.
* **Base URLs and documents.** `/api/v2` (current; OpenAPI 3 at `/api/openapi.json`, also `/api/v2/openapi.json`),
  `/api/v1` (retired, still answering; `/api/v1/openapi.json`), `/api/v3` (preview for partner integrations;
  `/api/v3/openapi.json`). Each base URL, and `/api/v2/partner`, answers `GET` without a key with a short index. The
  partner API (`/api/v2/partner`, REST-INS-01) takes a partner access token from `POST /api/v2/oauth/token` (OAuth 2.0
  client credentials, form or JSON; errors in the RFC 6749 shape `{"error", "error_description"}`) instead of an API
  key, and its document `/api/v2/partner/openapi.json` is served only to partner tokens. JavaScript client:
  `/static/js/api-client.js`. `POST /api/v2/internal/rules/evaluate` is deliberately absent from the OpenAPI
  document (REST-08) and is named only in the client.
* **Errors** are JSON: `{"error": {"code", "message", "field"?, "rule"?}}` (400, 401, 403, 404, 405, 413, 415, 422,
  429, 500, 503, 504); the OAuth token route and the v3 dry run (no body) are the exceptions. `413 too_large` for
  any body over 256 KB (through the gateway, nginx's own `client_max_body_size 256k` answers first).
* **Methods.** The API answers GET, HEAD, POST and OPTIONS; PUT, PATCH and DELETE sent directly get `405`
  (`Allow: GET, POST`). A POST with `X-HTTP-Method-Override: PUT|PATCH|DELETE` is dispatched as that method (REST-07,
  REST-INS-03); any other override is `400 invalid_method_override`.
* **Bodies.** JSON (any `*+json` type) everywhere; `POST /api/v2/messages/preview` and the v3 and v1
  `partner/messages/render` routes also take a form post (`application/x-www-form-urlencoded` or
  `multipart/form-data`) and XML (`application/xml` or `text/xml`; `<message>` with `<template>`, `<subject>`,
  `<body>`, `<customer>`; REST-02, REST-VH-01), parsed with defusedxml: DTDs, entities and external references are
  refused with `400 invalid_xml`, character references and CDATA work. Other content types get `415`.
* **Rate limit and batch.** `POST /api/v2/notifications/check` and `POST /api/v2/batch`: 10 requests a minute per key
  each (`429`, `Retry-After`, `X-RateLimit-Limit`, `X-RateLimit-Remaining`; counters in a lock-protected file shared
  by the gunicorn workers). A batch runs up to 50 GET or POST sub-requests to `/api/v2/` and counts once (REST-05);
  only the original v2 routes can be batched (the exports, forms, automations, ledger view, partner, OAuth, inbound
  and document routes answer `400` *Batches cannot be nested.*). `POST /api/v3/notifications/dry-run`: 120 a minute
  per key (REST-VH-02).
* **OPTIONS** on a route answers `204` without a key with `Allow` and, where the route announces related actions,
  `Link` headers (`GET /api/v2/forms/{id}/rules` announces `rules:test`, REST-INS-04). `GET /api/v2/exports` sends
  its related action in a `Link` header with the response (`patterns:validate`, REST-INS-02). Neither operation is in
  the OpenAPI document.
* **Inbound events** (`api/inbound.py`). `POST /api/v2/webhooks/inbound/{source}` (`erp-sync`; another source is
  `404`) takes no API key (`security: []` in the OpenAPI document): connected systems sign the raw body with the
  source's signing secret, `X-NexaFlow-Signature: sha256=<HMAC-SHA256, hex>`. The body must be JSON (`415`
  otherwise, `400 invalid_json` when it does not parse, both before the signature is looked at). NexaFlow passes the
  body and the signature to the inbound event service (`inbound_event.receive`), which checks the signature and keeps
  the event; `202 {"id", "event", "status": "accepted"}`, `401 signature_required` or `invalid_signature`,
  `413 body_too_large` (16,384 bytes), `422 invalid_event`. The events are replayed from the GraphQL API
  (`replayInboundEvent`, GQL-INS-03).
* **API firewall** (`api/firewall.py`) on the v3 routes and the v1 partner message route, after authentication, the
  permission check, the rate limit and body parsing and before the worker is called: every string of the request
  body (JSON keys and values at any depth, form field names and values, XML element text, tails and attribute
  values after character references and CDATA) is checked in NFKC form, case-insensitively, against the route's rule
  set (the original value is what the worker gets). Query parameters and headers are not checked, and the dry run
  checks only a JSON body. A hit is `403 request_blocked` with the rule in `X-Firewall-Rule` and `error.rule`; a
  value longer than the set's limit (after NFKC) is rule `<set>-LEN`. `PM` (partner messages, 240 characters a
  value): `{{`, `{%`, `{#` (PM-1001–1003). `NF` (notification dry runs, 200): `password`, `relay`, `[`, `__`
  (NF-2001–2004). `RT` (routing rules, 500): `forname`, `runtime`, `processbuilder`, `exec` with whitespace squeezed
  out (RT-3002–3005), and the patterns `\bT\s*\(` (RT-3001) and `\bnew\s` (RT-3006) on the value as sent.

| Lab | Requests | Worker operation |
|---|---|---|
| REST-01 | `POST /api/v2/quotes/preview` (`notes` = array of {audience, text}) | `quote.preview` |
| REST-02 | `POST /api/v2/messages/preview` (JSON, form or XML) | `partner_message.preview` |
| REST-03 | `GET /api/v2/customers/{account}/statement`, `GET /api/v1/customers/{account}/statement?footer=` | `statement.render` |
| REST-04 | `POST /api/v2/reports/{id}/render?fields=` (`header_html` rendered only when requested) | `report.render` |
| REST-05 | `POST /api/v2/notifications/check`, `POST /api/v2/batch` | `notification.check` |
| REST-06 | `GET /api/v2/ledger?limit=&cursor=` (cursor = base64url JSON {after, columns}) | `ledger.compute` |
| REST-07 | `GET /api/v2/receipts/{payment}`, `PATCH` via `X-HTTP-Method-Override` | `receipt.render` |
| REST-08 | `POST /api/v2/internal/rules/evaluate` (undocumented) | `rule.evaluate` |
| REST-09 | `GET /api/v2/webhooks`, `POST /api/v2/webhooks/{name}/test` (`transform` = name or object) | `webhook.test` |
| REST-VH-01 | `POST /api/v3/partner/messages/render` and `POST /api/v1/partner/messages/render` (JSON, form or XML; `X-Template-Dialect: standard \| legacy`) | `partner_message.render` |
| REST-VH-02 | `POST /api/v3/notifications/dry-run?template=` (`application/merge-patch+json` on {subject, body}; `204` or `422`, no body) | `notification.dry_run` |
| REST-VH-03 | `POST /api/v3/routing/rules:test` (`when` = {all \| any: [{expr}]}) | `routing.rule_test` |
| REST-VH-04 | `POST /api/v2/automations/import` (`{"format": "nexaflow.automation-export", "version": 1 \| 2, "bundle"}`, bundle = base64 JSON {name, event, steps}; `201`), `POST /api/v2/automations/{imp_…}/dry-run` | `automation_bundle.import`, `automation_bundle.dry_run` |
| REST-INS-01 | page `/partner-portal` (welcome message; `campaigns.edit`), `POST /api/v2/oauth/token`, `GET /api/v2/partner/openapi.json`, `POST /api/v2/partner/quotes:simulate` (`discount_formula`) | `portal.welcome_preview`, `oauth.client_token`, `oauth.token_check`, `quote.simulate` |
| REST-INS-02 | `GET /api/v2/exports` (`Link`), `POST /api/v2/exports/patterns:validate` (`200` or `422`), page `/reports/export-templates` (signed upload; `reports.edit`), `POST /api/v2/exports/{et_…}/render` | `export.pattern_check`, `export.template_list`, `export.template_upload`, `export.render` |
| REST-INS-03 | page `/invoices/dunning-letters` (letter preview; `invoices.edit`), `POST /api/v1/service-sessions`, `POST /api/v1/ledger/columns` with `X-HTTP-Method-Override: PUT` and `X-Service-Session`, `GET /api/v2/ledger/views/custom` | `dunning.preview`, `ledger.session_open`, `ledger.column_put`, `ledger.custom_view` |
| REST-INS-04 | `OPTIONS /api/v2/forms/{id}/rules` (`Link`), `POST /api/v2/forms/{id}/rules:test` (`{"valid"}`), page `/automation/partner-automations` (signed import; `automation.edit`), `POST /api/v2/automations/{sig_…}/dry-run` | `form.rule_test`, `signed_automation.import`, `signed_automation.list`, `signed_automation.dry_run` |
| GQL-INS-03 | `POST /api/v2/webhooks/inbound/erp-sync` (signed, no key; the other steps are in the GraphQL table) | `inbound_event.receive` |

Read-only helpers: `GET /api/v2/me`, `/customers`, `/products`, `/messages/templates`, `/reports`, `/payments`,
`/exports/templates`, `/forms`, `/forms/{id}/rules`, `/api/v2/partner/products` (partner token).

## SOAP services (`/soap`, on NexaFlow's port through the gateway)

NexaFlow's integration services for ERP, CRM and contract-assembly systems (`services/web/nexaflow/soap/`). Like the
REST API they use the same data, accounts and permissions as the web pages, and the handlers only read the request
elements, load NexaFlow records and call the lab's worker operation through `workers.call()` with the decoded element
values as `inputs`; nothing is evaluated in NexaFlow.

* **Services.** `/soap/<Service>` for DocumentService (`urn:nexaflow:documents`), TemplateService
  (`urn:nexaflow:templates`), ReportService (`urn:nexaflow:reports`), RatingService (`urn:nexaflow:rating`),
  ContractService (`urn:nexaflow:contracts`), AutomationService (`urn:nexaflow:automation`) and ApprovalService
  (`urn:nexaflow:approvals`), and the version 2 services `/soap/v2/<Service>`: DocumentService 4.0
  (`urn:nexaflow:documents:v2`), TemplateService 3.0 (`urn:nexaflow:templates:v2`), ReportService 3.0
  (`urn:nexaflow:reports:v2`) and RatingService 2.0 (`urn:nexaflow:rating:v2`), SOAP 1.1 only (`v2.py`).
  ApprovalService and the operations the Insane labs added to ContractService, RatingService and AutomationService
  are in `workflows.py`. `GET /soap` lists the services; `GET /soap/<Service>` describes one in plain text, with every
  operation of its SOAP 1.1 binding.
* **WSDL.** `GET /soap/<Service>?wsdl`: WSDL 1.1, document/literal, request and response elements in the service's
  namespace with unqualified children, one port type and binding per SOAP version (`<Service>Soap`, and
  `<Service>Soap12` for DocumentService), soapAction `<namespace>#<Operation>`. ReportService imports the 2019 layout
  schema, served at `?xsd=layout-2019` (namespace `urn:nexaflow:reports:layout:2019`). ContractService's bindings
  reference a WS-SecurityPolicy UsernameToken policy; ApprovalService's `EvaluateRouting` binding references
  `ServiceAccountPolicy` (a UsernameToken). DocumentService 4.0's bindings reference a policy with the MTOM
  assertion (`wsoma:OptimizedMimeSerialization`). The Developers page lists the services, their WSDLs and the
  documented operations; `RenderLetter`, `RenderStatement`, `PreviewEmail`, `CheckApprovalCondition`,
  `RenderCountersigned`, `PreviewNotice`, `EvaluateRouting`, `ValidateRateCard` and `DescribeTrigger` are not on it
  (the WSDLs list them all, and the plain-text description every one but the SOAP 1.2-only `RenderStatement`).
* **Versions and dispatch.** `text/xml` is SOAP 1.1, `application/soap+xml` is SOAP 1.2 (`/soap/DocumentService`
  only; every other service, DocumentService 4.0 included, answers `415`). The operation comes from the `SOAPAction`
  header (1.1) or the content type's `action` parameter (1.2); an action that is not in the binding is a fault
  (*Server did not recognize the value of HTTP Header SOAPAction* in 1.1, *The action … is not supported by this
  endpoint.* in 1.2), and the Body's element must be the request element of the action's operation. Without an action, the Body's request element selects the first operation of the binding that takes it
  (TemplateService's `MessageTemplate` is shared by `PreviewTemplate` and `PreviewEmail`, so it resolves to
  `PreviewTemplate`; SOAP-02). `RenderStatement` is only in the SOAP 1.2 binding (SOAP-03).
* **Envelopes** are parsed with defusedxml: a DTD, an entity or an external reference is a `Client` fault (*Document
  type declarations and entities are not allowed in SOAP messages.*); character references and CDATA are decoded. The
  envelope namespace must match the content type (`VersionMismatch` otherwise), the Body holds exactly one element,
  and a `mustUnderstand` header block the service does not process is a `MustUnderstand` fault. Element values must
  be text (markup escaped or in CDATA).
* **Faults.** SOAP 1.1: `soap:Client` / `soap:Server` (`faultcode`, `faultstring`, `detail/nf:error/nf:code` in
  `urn:nexaflow:faults`), HTTP 500. SOAP 1.2: `env:Sender` (400), `env:Receiver`, `env:VersionMismatch` and
  `env:MustUnderstand` (500). Exceptions: 401 for a missing or invalid API key (with `WWW-Authenticate: Bearer
  realm="NexaFlow integration services"`; ContractService and `EvaluateRouting` answer `wsse:` faults, HTTP 500,
  instead), 404 unknown service, 405 other methods, 413 for a body over 256 KB (through the gateway nginx answers this
  itself), 415 content type. The services' own size and length limits are `Client` faults. A worker's business error
  becomes a `Client` fault with its message; a timeout or an unavailable worker a `Server` fault.
* **Authentication.** The account's API key in `X-API-Key` (or `Authorization: Bearer`), except ContractService:
  a `wsse:Security` header (OASIS WSS 1.0) with a `UsernameToken` whose `Password` (Type PasswordText) is the API key;
  the `Username` is free text, passed to the clause service as the signatory (SOAP-07). Its faults are
  `wsse:InvalidSecurity`, `wsse:UnsupportedSecurityToken`, `wsse:InvalidSecurityToken` and
  `wsse:FailedAuthentication`.
* **Request policy.** RatingService refuses a request whose raw body contains `__`, `import` or `open(`
  (case-insensitive; *The request was blocked by the request policy.*, rule RS-1001) before it is parsed. Character
  references pass it and are decoded by the parser (SOAP-06).
* **Service accounts.** ApprovalService takes the API key, except `EvaluateRouting`, which is called by an
  integration's service account: a `wsse:Security` UsernameToken (PasswordText) whose Username and Password NexaFlow
  passes to the approval service, which checks them (`approvals-bridge`; *wsse:FailedAuthentication* otherwise, and
  also, before any call, for an empty Username or Password, a Username over 100 characters or a Password over 200).
  **Operations → Approval integrations** (`/approvals/integrations`, `workflows.edit`) shows the account, its endpoint
  and its authentication, never its password.
* **XML firewall** (`soap/firewall.py`) in front of the version 2 services; a hit is a `Client` fault *The request
  was blocked by the XML firewall (rule …)* with `detail/nf:error/nf:rule` and the `X-Firewall-Rule` header, and
  nothing reaches the worker. Matching ignores case; a message or body over the limit is rule `<set>-SIZE`, a value
  over the limit `<set>-LEN`. Message rules screen every element text, tail and attribute value of the parsed
  envelope (character references and CDATA decoded): `DS` (DocumentService 4.0; 4 KB message, 4,000 characters a
  value, NFKC): `{{`, `{%`; `TS` (TemplateService 3.0; 8 KB message, 300 characters a value, NFKC): `password`,
  `mail_relay`, `[`; `RT2` (RatingService 2.0; 8 KB message, 400 characters a value, not normalised): `__`, `import`,
  `open`, `eval`, `exec`, `getattr`, `subclasses`, `globals`, `builtins`. Body rules screen the raw request before it
  is parsed, read as UTF-8 text with comments, processing instructions and tags removed and character references and
  CDATA decoded by the firewall itself: `RF` (ReportService 3.0; 2 KB): `{{`, `org`, `credentials`, `api_key`.
* **MTOM** (`soap/mtom.py`). DocumentService 4.0 also takes `multipart/related; type="application/xop+xml"`
  packages (at most 10 parts): the root part (`application/xop+xml; type="text/xml"`) is the envelope, and an
  element whose only content is `<xop:Include href="cid:…"/>` gets the text of that MIME part once the envelope has
  been parsed and screened. The 4 KB limit and the `DS` rules apply to the root part only; an attachment is decoded
  with its part's charset (UTF-8 by default) and is not screened. Other services answer a package with `415`.
* **Encodings.** Envelopes may be UTF-8 or UTF-16; the XML parser (expat, through defusedxml) detects the encoding.
  Only the `RF` body rules and the RatingService request policy read the raw body, and they read it as UTF-8.

| Lab | Service and operation | Worker operation |
|---|---|---|
| SOAP-01 | DocumentService `RenderLetter` (`closing`; not on the Developers page) | `api.soap.letter` |
| SOAP-02 | TemplateService `PreviewEmail` (`SOAPAction: "urn:nexaflow:templates#PreviewEmail"`; not on the Developers page) | `api.soap.email` |
| SOAP-03 | DocumentService `RenderStatement` (SOAP 1.2 binding only; `remark`) | `api.soap.statement` |
| SOAP-04 | TemplateService `ValidateTemplate` (`<valid>true</valid>` or a fault) | `api.soap.validate` |
| SOAP-05 | ReportService `RenderHeader` (`lay:headerTemplate` in `urn:nexaflow:reports:layout:2019`) | `api.soap.report` |
| SOAP-06 | RatingService `QuoteDiscount` (`formula`, behind the request policy) | `api.soap.rating` |
| SOAP-07 | ContractService `RenderClause` (WS-Security `Username`) | `api.soap.clause` |
| SOAP-08 | AutomationService `RunTransforms` (`<step kind="script"><source>`) | `api.soap.transform` |
| SOAP-VH-01 | DocumentService 4.0 `RenderCoverNote` (`note`, as an MTOM attachment) | `cover_note.render` |
| SOAP-VH-02 | ReportService 3.0 `RenderFooter` (`footer`, in a UTF-16 envelope) | `report_footer.render` |
| SOAP-VH-03 | TemplateService 3.0 `QueueDigest` (`<accepted>true</accepted>` whatever happens; the time it takes) | `digest.queue` |
| SOAP-VH-04 | RatingService 2.0 `QuoteDiscountV2` (`formula`) | `rating.quote_v2` |
| SOAP-INS-01 | ContractService `CheckApprovalCondition` (`<approved>`; not on the Developers page), page `/contracts/layouts` (countersigned upload; `layouts.edit`), `RenderCountersigned` (not on the Developers page) | `contract.approval_check`, `contract_layout.upload`, `contract_layout.list`, `contract.render_countersigned` |
| SOAP-INS-02 | page `/approvals/integrations` (`workflows.edit`), ApprovalService `PreviewNotice` (not on the Developers page), `EvaluateRouting` (service account; not on the Developers page) | `approval.notice_preview`, `approval.bridge_route` |
| SOAP-INS-03 | RatingService `ValidateRateCard` (valid or a fault; not on the Developers page), page `/pricing/rate-cards` (CSV import; `pricing.edit`), `QuoteWithRateCard` | `rate_card.validate`, `rate_card.import`, `rate_card.list`, `rate_card.quote` |
| SOAP-INS-04 | AutomationService `DescribeTrigger` (not on the Developers page), page `/automation/partner-triggers` (registration; `automation.edit`), `FireTrigger` | `trigger.describe`, `trigger.register`, `trigger.list`, `trigger.fire` |

Other operations: DocumentService `ListDocuments`, `GetDocument`; TemplateService `ListTemplates`, `PreviewTemplate`;
ReportService `ListReports`; RatingService `GetCustomerRating`; ContractService `ListClauses`, `GetContractsOffice`;
AutomationService `ListEvents`; ApprovalService `ListApprovals`; DocumentService 4.0 `ListDocuments`; TemplateService
3.0 `GetDigestSchedule`; ReportService 3.0 `ListReports`; RatingService 2.0 `GetCustomerRating`.

## GraphQL API (`/graphql`, `/graphql/partner` and `/graphql/notifications`, on NexaFlow's port through the gateway)

The report builder's GraphQL API (`services/web/nexaflow/gql/`, graphql-core 3.3.2, schemas written in SDL). Like the
REST API and the SOAP services it uses the same data, accounts and permissions as the web pages. Resolvers only read
NexaFlow records and call the lab's worker operation through `workers.call()`, with the arguments the client sent as
`inputs`; nothing is evaluated in NexaFlow.

* **Endpoints.** `/graphql`: queries (`viewer`, `node`, `nodes`, `customers`, `customer`, `invoices`, `invoice`,
  `products`, `reports`, `datasets`, `reportPreview`, `previewReport`, `search`, `notificationDeliverable`,
  `automationEvents`, `automationPreview`, `layoutPreview`, `emailBlockPreview`, `themePreview`, `templateLint`,
  `sharedDashboard`, `automationGuard` (deprecated, listed only with `includeDeprecated: true`),
  `documentTemplateCheck`) and the mutations `simulateRoute` and `replayInboundEvent`; introspection is on. The
  Developers page does not list the fields the Very Hard and Insane labs use; introspection does.
  `/graphql/partner`: `partner`, `reports`, `reportHeader` for partner portals; introspection is refused
  (`NoSchemaIntrospectionCustomRule`), validation errors still suggest names (*Did you mean …?*; GQL-04).
  `/graphql/notifications` (`gql/notifications.py`): `notificationTemplates` and
  `deliverabilityCheck(template, subject, request): Boolean!` for bulk tools (GQL-VH-02); introspection is on.
  Neither `/graphql/partner` nor `/graphql/notifications` has mutations.
* **Schema variants** (`gql/workspace.py` `schema_for()`). A request with `X-Integration-Token` is checked with the
  helpdesk service (`helpdesk.token_check`; `403 FORBIDDEN` *The integration token is not valid.*, also without a
  check for a token over 200 characters; `503 SERVICE_UNAVAILABLE` when the check does not complete) and sees the
  integration schema: `replyTemplates`, `replyTemplatePreview(id, ticket)` and `upsertReplyTemplate(input)`
  (GQL-INS-02). A request from an account with `workflows.edit` that names
  `simulateLegacyRoute` or introspects is checked with the delegation service (`delegation.status`); an account that
  holds a delegation sees `simulateLegacyRoute(condition, request)` (GQL-INS-04). Without them the fields do not
  exist (`GRAPHQL_VALIDATION_FAILED`, with no suggestion of them).
* **Requests.** `POST` with `application/json` or another `+json` type (`query`, `variables`, `operationName`) or
  `GET`/`HEAD` with query parameters; mutations only with `POST` (`405 METHOD_NOT_ALLOWED` *Mutations are sent with
  POST.*). `OPTIONS` answers `204` (`Allow: GET, POST`); other methods `405`, other content types `415 BAD_REQUEST`, a
  body that is not JSON `400 BAD_REQUEST`. Keys as in the REST API (`401 UNAUTHENTICATED` with
  `WWW-Authenticate: Bearer`); no sessions or CSRF tokens.
* **Limits** before execution: one operation runs per request (`operationName` selects it; several operations
  without it are `400 OPERATION_RESOLUTION_FAILURE`), 20,000 characters, 8 levels of nesting and 250 fields with
  fragments expanded (`400 QUERY_TOO_COMPLEX`; introspection fields and `__typename` do not count), 4,000 tokens
  (`400 GRAPHQL_PARSE_FAILED`), introspection depth (`MaxIntrospectionDepthRule`, `400 GRAPHQL_VALIDATION_FAILED`).
  The size limits and the request rules apply to the whole document. Requests that select `notificationDeliverable`
  share the `deliverability` limit, 10 a minute per key (`429 RATE_LIMITED`, `Retry-After`, `X-RateLimit-Limit`,
  `X-RateLimit-Remaining`); the limit counts requests, so aliases of the field count once (GQL-03). `templateLint` is
  limited to 20 a query (`400 QUERY_TOO_COMPLEX`).
  `/graphql/notifications` also takes a JSON array of up to 20 operations in one `POST` and answers an array (each
  item is checked and answered on its own); an operation there can use at most 5 aliases and cost at most 50 (a
  `deliverabilityCheck` costs 10, any other field 1; `400 QUERY_TOO_COMPLEX`), and requests that select
  `deliverabilityCheck` are limited to 10 a minute per key, a batch counting once. `/graphql` and `/graphql/partner`
  still refuse batches.
* **Request rules** (`check_document()`, after parsing and before validation, with the API firewall's rule sets; a
  hit is `403 REQUEST_BLOCKED` with the rule in `extensions.rule` and the `X-Firewall-Rule` header, and nothing
  reaches the worker). The values are checked in NFKC form and compared case-insensitively; a value over the limit
  is rule `GQL-LP-LEN` or `GQL-EB-LEN`. `GQL-LP` (requests that select `layoutPreview`; every string literal in the
  document as the parser decoded it and every variable value and key, whitespace squeezed, 300 characters a value):
  `${`, `#{`, `<#`, `<@`. `GQL-EB` (requests that select `emailBlockPreview`; the query text as it was sent and every
  variable value and key, 20,000 characters): `{{`, `{%`, `tenant`, `credentials`, `api_key`.
* **Theme scanner.** `themePreview`'s resolver (after validation and the `support.edit` check) scans the layout and
  every snippet body (NFKC, lower case; `__`, `import`, `subclasses`, `globals`, `builtins`) and answers a hit with
  a `THEME_REJECTED` error (HTTP 200, `data: null`); a part over 4,096 characters is `BAD_USER_INPUT`. Theme and
  snippet names are not scanned.
* **Responses** keep the order of the selections (`errors` before `data`). Errors carry `extensions.code`:
  `GRAPHQL_PARSE_FAILED`, `GRAPHQL_VALIDATION_FAILED`, `BAD_USER_INPUT`, `NOT_FOUND`, `FORBIDDEN`, and the worker's
  business error as `RENDER_FAILED`, `INVALID_TEMPLATE`, `INVALID_FORMULA`, `INVALID_CONDITION`,
  `INVALID_TRANSFORM`, `INVALID_GUARD` or `SERVICE_ERROR`; a timeout is `TIMEOUT`, an unavailable worker
  `SERVICE_UNAVAILABLE`. Request-level errors: `BAD_REQUEST`, `METHOD_NOT_ALLOWED`, `OPERATION_RESOLUTION_FAILURE`,
  `UNAUTHENTICATED`, `QUERY_TOO_COMPLEX`, `RATE_LIMITED`, `REQUEST_BLOCKED`; a resolver crash is
  `INTERNAL_SERVER_ERROR`.
* **Global IDs.** Objects implement `Node` with `id` = base64(`Type:pk`); `node(id:)` and `nodes(ids:)` fetch them with
  the type's permission. `search(text:)` returns `[Node!]!` (customers, invoices, reports and e-mail templates).
* **Custom scalar.** `Transform` accepts a string (a transform's name) or an object, as a literal or a variable, and
  nothing else (`GRAPHQL_VALIDATION_FAILED` for a literal, `BAD_USER_INPUT` for a variable; GQL-08).

| Lab | Field | Worker operation |
|---|---|---|
| GQL-01 | `Query.reportPreview(id, period, titleTemplate)` (`titleTemplate` deprecated, listed only with `includeDeprecated: true`) | `api.gql.title` |
| GQL-02 | `EmailTemplate.preview(subject, body, customer)`, reached through `node`/`search` and `... on EmailTemplate` | `api.gql.snippet` |
| GQL-03 | `Query.notificationDeliverable(template, subject, request): Boolean!`, aliased | `api.gql.deliverable` |
| GQL-04 | `/graphql/partner` `Query.reportHeader(reportId, period, headerTemplate)` | `api.gql.layout` |
| GQL-05 | `Query.previewReport(input: ReportInput!)` (`columns: [ColumnInput!]!` with `formula`) | `api.gql.columns` |
| GQL-06 | `Query.customer(account) { documents(status) { preview(layout) } }` | `api.gql.document` |
| GQL-07 | `Mutation.simulateRoute(input: RouteSimulationInput!)` (`condition`) | `api.gql.routing` |
| GQL-08 | `Query.automationPreview(event: AutomationEventName!, transform: Transform)` (`{script}` object) | `api.gql.transform` |
| GQL-VH-01 | `Query.layoutPreview(input: LayoutPreviewInput!)` (`body`, `syntax: LayoutSyntax` = `STANDARD` \| `SQUARE_BRACKET`) | `layout_preview.render` |
| GQL-VH-02 | `/graphql/notifications` `Query.deliverabilityCheck(template, subject, request): Boolean!`, aliased, in a batch | `deliverability.check` |
| GQL-VH-03 | `Query.emailBlockPreview(body, contact)` (`body` as an inline string literal with `\uXXXX` escapes) | `email_block.preview` |
| GQL-VH-04 | `Query.themePreview(theme: ThemeInput!)` (`layout`, `snippets: [ThemeSnippetInput!]` with `body`) | `theme.preview` |
| GQL-INS-01 | `Query.templateLint(body) { ok }`, page `/reports/shared-dashboards` (signed import; `reports.edit`), `Query.sharedDashboard(id) { widgets { value } }` | `template.lint`, `dashboard.import`, `dashboard.list`, `dashboard.view` |
| GQL-INS-02 | page `/support/signature` (signature preview; `support.edit`), `X-Integration-Token`: `Query.replyTemplates`, `Mutation.upsertReplyTemplate(input)`, `Query.replyTemplatePreview(id, ticket)` | `helpdesk.signature_preview`, `helpdesk.token_check`, `reply_template.list`, `reply_template.upsert`, `reply_template.preview` |
| GQL-INS-03 | `Query.automationGuard(expression, sample): Boolean!` (deprecated), `POST /api/v2/webhooks/inbound/erp-sync` (signed), `Mutation.replayInboundEvent(id)` | `automation.guard`, `inbound_event.receive`, `inbound_event.replay` |
| GQL-INS-04 | `Query.documentTemplateCheck(layout): Boolean!`, page `/approvals/delegation` (delegate code; `workflows.edit`), `Mutation.simulateLegacyRoute(condition, request)` (delegated accounts) | `document_template.check`, `delegation.grant`, `delegation.status`, `legacy_route.simulate` |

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
                                     # API labs: rest-api | soap-api | graphql-api, plus:
# api: rest                          #   rest | soap | graphql (matches the category)
# technique: basic                   #   the injection category the API lab teaches (one of the six above)
difficulty: beginner                 # beginner | intermediate | advanced | very-hard | insane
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
  # entry_point: /api/v2             # API labs: base URL, WSDL (/soap/DocumentService?wsdl) or GraphQL endpoint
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
# Very Hard and Insane labs only:
# techniques: [context, expression]  #   Very Hard: [technique]; Insane: every technique the chain uses, the key
#                                    #   step's (= `technique`) last
# Insane labs only:
# chain:                             #   the steps, in order (3 or 4; no payloads); the last, the key step, is on
#   - {step: "…", via: page, technique: context}   # the lab's own API; via: page | rest | soap | graphql
#   - {step: "…", via: rest, feature: "…"}
```

The Academy validates `technique` (and `api`, `application.entry_point`) for API labs and shows the technique as a
badge; it does not display `techniques` or `chain`. `tools/generate_lab_catalog.py` prints an Insane lab's
techniques and chain in [lab-catalog.md](lab-catalog.md), and the Academy's tests check both fields.

Very Hard and Insane labs also ship `labs/<lab-id>/solution.py` (Python 3 standard library only, `--app`, `--user`
and `--password` options, plus `--operands` or `--academy` where the lab needs them; exit status 0 when solved, 1
when blocked), and their walkthrough ends with it.

Category names shown to learners: `basic` Basic SSTI · `context` Template context · `blind` Blind SSTI ·
`advanced` Advanced SSTI · `expression` Expression evaluation · `scripting` Scripting interfaces · `rest-api` REST API ·
`soap-api` SOAP API · `graphql-api` GraphQL API. Difficulty labels: Beginner, Intermediate, Advanced, Very Hard,
Insane. An API lab's card and page show its technique as a second category badge after the API badge, and its Lab
details name the API and its entry point. API labs set `reset.web_datasets: []`: they store nothing in NexaFlow's
database (the records the Insane labs' services keep live in their workers and go with a worker reset).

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
* **Cleared progress stays cleared.** Clearing progress resets no lab, so the validator still reports a cleared
  lab as solved until it is reset. The academy remembers each lab a clear forgot (`cleared_solves`: the lab's
  generation at the clear and the time of its solve, or only the time of the clear when the validator could not be
  asked) and never records, replays or announces that solve again; a solve in a later generation, or in a
  generation that was not solved at the clear, counts as usual. Every check of those records runs in the same
  `BEGIN IMMEDIATE` transaction as the write or read it decides, so a clear made by the other gunicorn worker
  cannot land in between.
* **Solves are announced without any academy request.** A poller reads `GET /v1/labs` from the validator every
  3 s (one gunicorn worker holds a file lock and polls). Every stream reads the shared store twice a second, so a
  solve recorded by one worker process reaches streams held by another; 2 workers x 32 threads keep 16 and more
  streams from starving the academy's pages. The validator's lab view
  carries its reset `generation`, so a reset and a new solve is a new event. The labs solved by a submitted answer
  (SSTI-02's engine; the relay password of SSTI-04, REST-05, SOAP-04, GQL-03, REST-VH-02, SOAP-VH-03 and GQL-VH-02)
  are announced the same way once the validator records the solve.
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
| `marcus.lindqvist` | finance | SSTI-01, CI-01, CI-05 (records the payment), REST-01, REST-07, SOAP-03, SOAP-06, GQL-05, REST-INS-03, SOAP-VH-04, SOAP-INS-03 |
| `tom.becker` | designer | SSTI-02, SSTI-06, REST-02, SOAP-07, GQL-02, REST-VH-01, SOAP-INS-01, GQL-VH-01 |
| `leo.martins` | analyst | SSTI-03, CI-03, REST-04, REST-06, SOAP-05, GQL-01, GQL-04, REST-INS-02, SOAP-VH-02, GQL-INS-01 |
| `priya.raman` | operations | SSTI-04, CI-02, CI-04, CI-05 (writes the automation), REST-05, REST-08, REST-09, SOAP-04, SOAP-08, GQL-03, GQL-07, GQL-08, REST-VH-02, REST-VH-03, REST-VH-04, REST-INS-04, SOAP-VH-03, SOAP-INS-02, SOAP-INS-04, GQL-VH-02, GQL-INS-03, GQL-INS-04 |
| `aisha.khan` | support | SSTI-05, SSTI-08, REST-03, SOAP-01, GQL-06, SOAP-VH-01, GQL-VH-04, GQL-INS-02 |
| `elena.rossi` | marketing | SSTI-07, SOAP-02, REST-INS-01, GQL-VH-03 |
| `dana.okafor` | admin | CI-05 (approves the automation) |

The tenant is **Kestrel Ridge Distribution Ltd** (`kestrelridge.example`). NexaFlow's brand colour is teal
`#0d9488` (deep `#0f766e`).
