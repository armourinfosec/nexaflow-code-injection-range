# Numbers that shape the range

NexaFlow Code Injection Range is a training platform, not a game. This sheet lists the values that decide
how it behaves. `mechanics.json` holds the same values, and each entry names the file it comes from. Nothing
here is estimated.

## Labs

| Value | Amount | Source |
|---|---|---|
| Labs | 62 (8 SSTI, 5 general code injection, 17 REST API, 16 SOAP API, 16 GraphQL API) | `labs/*/lab-manifest.yaml` |
| Basic SSTI / Template context / Blind SSTI / Advanced SSTI | 2 / 1 / 2 / 3 | manifest `category` |
| Expression evaluation / Scripting interfaces | 4 / 1 | manifest `category` |
| REST API / SOAP API / GraphQL API | 17 / 16 / 16 | manifest `category` |
| REST API labs by technique: basic / context / blind / advanced / expression / scripting | 4 / 1 / 2 / 2 / 5 / 3 | manifest `technique` |
| REST API labs: Beginner / Intermediate / Advanced / Very Hard / Insane | 3 / 3 / 3 / 4 / 4 | manifest `difficulty` |
| SOAP API labs by technique: basic / context / blind / advanced / expression / scripting | 4 / 2 / 2 / 2 / 4 / 2 | manifest `technique` |
| SOAP API labs: Beginner / Intermediate / Advanced / Very Hard / Insane | 3 / 3 / 2 / 4 / 4 | manifest `difficulty` |
| GraphQL API labs by technique: basic / context / blind / advanced / expression / scripting | 3 / 2 / 2 / 3 / 4 / 2 | manifest `technique` |
| GraphQL API labs: Beginner / Intermediate / Advanced / Very Hard / Insane | 2 / 3 / 3 / 4 / 4 | manifest `difficulty` |
| Beginner / Intermediate / Advanced / Very Hard / Insane | 10 / 14 / 14 / 12 / 12 | manifest `difficulty` |
| All 62 labs by category or technique: basic / context / blind / advanced / expression / scripting | 13 / 6 / 8 / 10 / 17 / 8 | manifest `category` (page labs), `technique` (API labs) |
| Insane chain steps | 3 or 4 per lab (REST 4; SOAP-INS-01 and 03 4, SOAP-INS-02 and 04 3; GraphQL 3), at least 2 techniques (`techniques`), through the REST API, the SOAP services or the GraphQL API and NexaFlow's pages (GQL-INS-03: a REST route) | manifest `chain` |
| Very Hard and Insane reference solutions | `labs/<id>/solution.py`, Python 3 standard library, one per lab (24); the end-to-end tests run each on both builds with a 300 s limit. Recorded runs: SOAP-VH-03 (timing oracle) 40.5 s; the first step of GQL-INS-01 and GQL-INS-03 (20 queries of 16 aliased checks) 21.7 s and 29.7 s | `tests/e2e/test_hard_rest_labs.py`, `test_hard_soap_labs.py`, `test_hard_graphql_labs.py` (`run_solution`); the walkthroughs of those three labs |
| Template engines | Jinja2 3.1.6 (16 labs), Twig 3.31.1 (10), FreeMarker 2.3.34 (10), Django 5.2.19 (8) | manifest `execution` |
| Code injection runtimes | Python 3.12 `eval` (5 labs), Node.js 22 `vm` (8) and `new Function` (1), PHP 8.3 `eval` (5), SpEL 6.2 (7) | manifest `execution` |
| Hints per lab | 4 (SSTI-01, SOAP-VH-02, GQL-VH-01 and GQL-VH-03: 3), revealed one at a time | manifest `hints` |
| Labs per worker container | 1 | `docker-compose.yml` |
| Lab workers per image | 62: Python 26, Java 14, PHP 13, Node.js 9 | `docker-compose.yml` (`x-*-worker` anchors) |

## Validation

| Value | Amount | Source |
|---|---|---|
| Designated-value operands (SSTI-01, SSTI-02, REST-01, REST-02, REST-03, SOAP-01, SOAP-02, SOAP-03, GQL-01, GQL-02, REST-VH-01, SOAP-VH-01, GQL-VH-01) | two random integers 1000–9999 per reset | `services/validator/validator/rules.py` |
| Node token | 32 hex characters per reset, file mode 0400 | `services/validator/validator/rules.py`, workers |
| SSTI-03, REST-04, SOAP-05, GQL-04, SOAP-VH-02 and GQL-VH-03 context secret | `erp-` + 24 hex characters per reset | `services/validator/validator/rules.py` |
| SSTI-04, REST-05, SOAP-04, GQL-03, REST-VH-02, SOAP-VH-03 and GQL-VH-02 relay password | 8 characters from `a–z0–9` per reset | `services/validator/validator/rules.py` |
| SSTI-05 timing threshold | export rendered in ≥ 4,000 ms and ≤ 14,000 ms, finished normally | manifest `threshold_ms`, `validator/manifests.py` |
| SSTI-05 calibrated delay | `<#list 1..13000>` nested twice ≈ 6.3–6.4 s at 0.5 CPU (legitimate letters 3–4 ms), inside the 12 s export budget | `services/worker-java/src/test/java/com/nexaflow/worker/labs/Payloads.java` (`EXPORT_DELAY`), `labs/ssti-blind-document-export/walkthrough.md` |
| SOAP-VH-03 timing oracle | `{% for a in 1..40000 %}{% for b in 1..1000 %}` ≈ 1.4 s when the condition holds, 30–80 ms when not, at 0.5 CPU; the solution calibrates 3 + 3 digests and re-measures any time within a quarter of the gap of the midpoint | `labs/api-soap-vh-digest-timing/walkthrough.md` (measured), `solution.py` (`calibrate`), `services/worker-php/tests/VhDigestQueueTest.php` |
| Insane labs' service credentials (OAuth client secret 24 hex, access token `nfp_` + 32 hex, signing keys 20 hex, ledger service password 20 hex, session `lss_` + 32 hex, countersign key 24 hex, approval bridge password 20 hex, partner rate card keys 16 hex, webhook secret 24 hex, dashboard share secret 20 hex, helpdesk integration token `hdi_` + 24 hex, inbound signing secret 20 hex, approval delegate code 16 hex) | HMAC-SHA256(node token, label) per reset, derived in the worker | `services/worker-*/…/chain.py`, `Chain.php`, `chain.js`, `Chain.java` and the labs that call them |
| Values typed into an input | never count (checked per field and joined) | `services/validator/validator/rules.py` |
| Academy status poll | every 3 s | `services/academy/academy/static/academy.js` |
| Validator reconciler | every 5 s | `services/validator/validator/config.py` |
| Observation relay timeout | 2 s, fire-and-forget | `services/web/nexaflow/workers.py` |
| Queue runner poll (exports, automation runs) | 1.5 s | `services/web/nexaflow/jobs.py` |
| Solve notification: validator poll | every 3 s, in one academy worker | `services/academy/academy/solvefeed.py` |
| Solve notification: replay window, keepalive, stream tick | 10 min, 15 s, 0.5 s | `services/academy/academy/solvefeed.py` |
| Solve notification: in-app switch default | On (kept in the academy store; `down` resets it) | `services/academy/academy/solvefeed.py` |
| Solve notification: NexaFlow's On \| Off pill | first launch only (every page of the first tab that opens NexaFlow), until On or Off is picked in it | `services/academy/academy/solve/notify.js` (shared) |
| Solve notification: shared files cache | `Cache-Control: max-age=3600` | `services/academy/academy/solvefeed.py` |
| Solve notification: open streams per client | 20 (gateway `limit_conn`) | `services/gateway/nginx.conf` |

## Execution (inside lab workers only)

| Value | Amount | Source |
|---|---|---|
| Wall-clock budgets: 5 s | template previews and renders (every page, REST, SOAP and GraphQL template lab, and every Insane preview and final render, not named below), automation runs and dry runs (CI-05, REST-VH-04, REST-INS-04, SOAP-INS-04 trigger fires, GQL-INS-03 replays), REST-INS-01 quote simulations, REST-INS-03 custom views, GQL-INS-01 dashboard views | per-operation budget in each lab module: `OPERATIONS` (`services/worker-python/nexaflow_worker/labs/*.py`, `services/worker-php/src/Labs/*.php`), `budgetMs` (`services/worker-node/src/labs/*.js`), `budgets()` (`services/worker-java/…/labs/*.java`) |
| Wall-clock budgets: 3 s | formula, rule and condition evaluations (CI-01 to CI-04, REST-06, REST-08, SOAP-06, GQL-05, GQL-07, SOAP-VH-04, SOAP-INS-03 quotes), Node.js transform tests (REST-09, SOAP-08, GQL-08), CI-05 lints, REST-VH-04 imports, SOAP-VH-01 cover notes, SOAP-VH-02 footers, GQL-VH-02 checks, SOAP-INS-04 trigger descriptions, and every other operation of the Insane labs: oracle checks, uploads, imports, lists, sessions, tokens and grants (Java checks 4 s, GQL-INS-03 guards 1 s) | the same |
| Wall-clock budgets: 4, 6, 1 and 12 s | 4 s: GQL-VH-01 layout previews, REST-VH-03 rule tests, SOAP-INS-01 approval checks, SOAP-INS-02 notice previews and bridge routes, GQL-INS-04 template checks and legacy routes; 6 s: SOAP-VH-03 digests; 1 s: GQL-INS-03 guards; 12 s: SSTI-05 exports | the same |
| Node `vm` timeout (CI-05, REST-09, SOAP-08, GQL-08, REST-VH-04, REST-INS-04 dry runs, SOAP-INS-04 trigger runs, GQL-INS-03 replays) | 1 s (REST-INS-04 field rules, SOAP-INS-04 trigger descriptions and GQL-INS-03 guards 0.5 s) | `services/worker-node/src/labs/automation_script.js`, `webhook_transform.js`, `soap_transform.js`, `gql_transform.js`, `vh_automation_import.js`, `ins_signed_automation.js`, `ins_partner_triggers.js`, `ins_inbound_events.js` |
| Input caps | templates mostly 20,000 characters (shorter where the field is short: e.g. invoice notes 4,000, theme layouts and snippets 4,096 each, REST-03 statement footers, SOAP-03 remarks and REST-VH-01 messages 2,000, SOAP-VH-03 digests 300); formulas, rules and conditions 500 (SOAP-VH-04 formulas 400; SOAP-INS-02 and GQL-INS-04 routing conditions 1,000); scripts and transforms 8,000 | the lab modules' `*_LIMIT` / `MAX_*` constants in `services/worker-*/` |
| Output cap | 64 KB | `services/worker-python/nexaflow_worker/executor.py` (`OUTPUT_CAP`), `services/worker-node/src/server.js` (`MAX_OUTPUT`), `services/worker-php/src/Worker/Dispatcher.php` (`MAX_STRING`), the Java labs' `MAX_OUTPUT` / `MAX_VALUE` |
| Python executor rlimits | CPU = budget + 1 s, address space 384 MB, file size 1 MB, 64 files, no core | `services/worker-python/nexaflow_worker/executor.py`, `child.py` |
| Node executor heap | 64 MB (`--max-old-space-size=64`) | `services/worker-node/src/server.js` |
| PHP executor | `memory_limit=64M`, `max_execution_time` = budget + 2 s (the supervisor kills it at the budget) | `services/worker-php/src/Worker/Executor.php` |
| Java executor JVM | `-Xmx128m`, metaspace 96 MB, stack 512 KB, serial GC | `services/worker-java/src/main/java/com/nexaflow/worker/ExecutorClient.java` |

## Isolation

| Value | Amount | Source |
|---|---|---|
| Worker user | uid/gid 10001, no capabilities, `no-new-privileges`, read-only root | `docker-compose.yml` |
| Worker limits | 0.5 CPU; 192 MB memory (PHP 160 MB, Java 384 MB); 64 processes (Java 128); 256 open files | `docker-compose.yml` |
| Worker storage | tmpfs only: `/srv/worker` 16 MB, `/tmp` 16 MB; no volumes, no bind mounts, no Docker socket | `docker-compose.yml` |
| Lab network | internal, isolated gateway: no internet, no host, no cloud metadata, no external DNS, no database | `docker-compose.yml`, `tests/e2e/test_isolation.py` |
| Networks and subnets | `edge` 172.30.50.0/24 (gateway only), `front` .51 (internal: gateway, NexaFlow, Academy), `core` .52 (internal: NexaFlow, queue runner, database, Academy, validator), `labnet` .53 (internal, isolated gateway: the 62 workers, NexaFlow, queue runner, validator); test copy 172.30.56–59.0/24, self-test 172.30.70–73.0/24 | `docker-compose.yml`, `.env.example`, `nexaflow` (`test`), `main.py` (`--self-test`) |
| Published ports | 2, both on the gateway: NexaFlow 8580, Academy 8590, on 127.0.0.1 (or the one address given to `./nexaflow up <address>` for that run) | `docker-compose.yml`, `nexaflow` |
| Docker Engine | 28 or newer | `nexaflow` |
| Containers | 68: 62 lab workers, gateway, web, jobs, db, academy, validator (plus `web-tests` and `e2e` in the `test` profile) | `docker-compose.yml` |
| Memory limits | workers 192 MB (PHP 160 MB, Java 384 MB); db 512 MB, web 384 MB, jobs, academy and validator 256 MB each, gateway 64 MB; 15,904 MiB in total | `docker-compose.yml` (`mem_limit`) |
| Memory in use when idle | 3,414 MiB across 68 containers (measured with `docker stats --no-stream` about 60 s after a fresh copy of the range was healthy, 2026-12-04) | `docker stats` on the build host |

## NexaFlow and its data

| Value | Amount | Source |
|---|---|---|
| Session lifetime | 8 hours, HttpOnly, SameSite=Lax, CSRF token on every form | `services/web/nexaflow/config.py` |
| API key | `nfk_` + 32 hex (HMAC-SHA256 of the username with `WEB_SECRET_KEY`), one per account, nothing stored | `services/web/nexaflow/api/keys.py` |
| API rate limits | notification checks 10 a minute per key; batches 10 a minute per key; GraphQL requests that select `notificationDeliverable` 10 a minute per key (counted per request, not per field); `/graphql/notifications` requests that select `deliverabilityCheck` 10 a minute per key (a batch counts once); v3 notification dry runs 120 a minute per key | `services/web/nexaflow/api/core.py` |
| API batch size | up to 50 GET or POST requests, counted as one | `services/web/nexaflow/api/v2.py` |
| Ledger cursor | base64url JSON: position plus at most 5 columns, formulas up to 500 characters | `services/web/nexaflow/api/v2.py` |
| API firewall (v3 routes, v1 partner messages) | NFKC, then per rule set: `PM` 240 characters a value (`{{`, `{%`, `{#`), `NF` 200 (`password`, `relay`, `[`, `__`), `RT` 500 with whitespace squeezed (`T(`, `forname`, `runtime`, `processbuilder`, `exec`, `new `); `403` with `X-Firewall-Rule` | `services/web/nexaflow/api/firewall.py`, `api/v3.py` |
| Automation imports | bundle up to 64 KB (base64 JSON), 20 steps, scripts 8,000 characters | `services/web/nexaflow/api/automations.py` |
| Partner access token, ledger service session | 3,600 s, 1,800 s | `api_ins_partner_pricing.py`, `InsLedgerSession.php` |
| API request body | 256 KB (`MAX_CONTENT_LENGTH`), XML without DTDs or entities (defusedxml 0.7.1) | `services/web/nexaflow/config.py`, `api/core.py` |
| SOAP services | 11 (7 at `/soap/<Service>`, 4 version 2 services at `/soap/v2/<Service>`; WSDL 1.1 at `?wsdl`); SOAP 1.1, and 1.2 for DocumentService; envelopes in UTF-8 or UTF-16 (byte order mark), parsed with defusedxml (no DTDs or entities), 256 KB | `services/web/nexaflow/soap/` |
| SOAP request policy (RatingService) | raw body refused when it contains `__`, `import` or `open(` (case-insensitive) | `services/web/nexaflow/soap/services.py` |
| XML firewall (version 2 services) | parsed values, case-insensitive: `DS` 4 KB message (the MTOM root part), 4,000 characters a value, NFKC (`{{`, `{%`); `TS` 8 KB message, 300 characters a value, NFKC (`password`, `mail_relay`, `[`); `RT2` 8 KB message, 400 characters a value, not normalised (`__`, `import`, `open`, `eval`, `exec`, `getattr`, `subclasses`, `globals`, `builtins`). Raw body read as UTF-8: `RF` 2 KB (`{{`, `org`, `credentials`, `api_key`). A `Client` fault with `X-Firewall-Rule` | `services/web/nexaflow/soap/firewall.py`, `soap/v2.py` |
| MTOM (DocumentService 4.0) | `multipart/related; type="application/xop+xml"`, at most 10 MIME parts; `xop:Include` resolved after the firewall has read the root part | `services/web/nexaflow/soap/mtom.py` |
| SOAP limits | WS-Security Username 500 characters; 20 transform steps per request; template elements 20,000 characters (letter bodies 10,000, letter closings 1,000, statement remarks 2,000); discount formulas 500; cover notes 4,000, notice templates 4,000, footers, routing conditions, rate card and trigger descriptions 1,000, approval conditions 500, digest subject and body 300 each | `services/web/nexaflow/soap/` |
| GraphQL endpoints | 3: `/graphql` (introspection on, queries and mutations; extra fields with a valid `X-Integration-Token` or for an account that holds an approval delegation), `/graphql/partner` (introspection off, suggestions on) and `/graphql/notifications` (introspection on, batches of operations); graphql-core 3.3.2 | `services/web/nexaflow/gql/` |
| GraphQL limits | one operation per request (`/graphql/notifications`: a JSON array of up to 20); 20,000 characters, 4,000 tokens, 8 levels of nesting, 250 fields (fragments expanded); mutations only with POST; `templateLint` 20 a query; `/graphql/notifications` 5 aliases and cost 50 an operation (`deliverabilityCheck` 10, other fields 1) | `services/web/nexaflow/gql/__init__.py`, `gql/workspace.py`, `gql/notifications.py` |
| GraphQL request rules | NFKC, case-insensitive; `GQL-LP` (`layoutPreview`; decoded string literals and variables, whitespace squeezed, 300 characters a value): `${`, `#{`, `<#`, `<@`; `GQL-EB` (`emailBlockPreview`; the query as sent and the variables, 20,000): `{{`, `{%`, `tenant`, `credentials`, `api_key`; `403 REQUEST_BLOCKED` with `X-Firewall-Rule`. Theme scanner (`themePreview`, layout and every snippet, 4,096 characters a part): `__`, `import`, `subclasses`, `globals`, `builtins` | `services/web/nexaflow/gql/workspace.py` |
| Inbound events | `POST /api/v2/webhooks/inbound/erp-sync`, no API key, `X-NexaFlow-Signature: sha256=<HMAC-SHA256 of the raw body>`, body 16 KB, transform 8,000 characters | `services/web/nexaflow/api/inbound.py`, `services/worker-node/src/labs/ins_inbound_events.js` |
| Approval delegation | 8 hours from the accepted delegate code | `services/worker-java/…/labs/InsDelegatedRouting.java` |
| Published accounts | 7, password `NexaFlow!2026` (`LAB_ACCOUNT_PASSWORD`) | `services/db/init/02-seed.sql`, `.env.example` |
| Seed data | 1 organisation, 16 users, 40 customers, 98 contacts, 24 products, 180 invoices (619 lines, 147 payments), 12 e-mail templates, 4 campaigns, 6 document layouts, 30 documents, 37 exports, 3 report layouts, 8 report definitions, 6 workflows (22 steps), 8 notification templates, 140 deliveries, 10 approval rules, 60 purchase requests, 3 intake forms (24 fields), 8 pricing rules, 5 automations (40 runs), 70 tickets (259 messages), 12 macros, 600 audit entries | `tools/generate_seed.py`, `services/db/init/02-seed.sql` |

## Tests (all passing in this build)

| Suite | Count | Source |
|---|---|---|
| Launcher (address switch, missing secrets, validator secrets, files in git, test summary counting) | 40 | `tests/launcher` |
| Python worker (SSTI-01, 03, 04, 08, CI-01, REST-01, 04, 05, 07, SOAP-01, 04, 05, 06, GQL-01, 03, 04, REST-VH-02, REST-INS-01, 02, SOAP-VH-01, 02, 04, SOAP-INS-03, GQL-VH-02, 04, GQL-INS-02) | 129 | `services/worker-python/tests` |
| PHP worker (SSTI-02, 07, CI-03, REST-02, 06, SOAP-02, GQL-02, 05, REST-VH-01, REST-INS-03, SOAP-VH-03, GQL-VH-03, GQL-INS-01) | 98 | `services/worker-php/tests` |
| Java worker (SSTI-05, 06, CI-04, REST-03, 08, SOAP-03, 07, GQL-06, 07, REST-VH-03, SOAP-INS-01, 02, GQL-VH-01, GQL-INS-04) | 137 | `services/worker-java/src/test` |
| Node worker (CI-02, CI-05, REST-09, SOAP-08, GQL-08, REST-VH-04, REST-INS-04, SOAP-INS-04, GQL-INS-03) | 62 | `services/worker-node/test` |
| Validator | 30 | `services/validator/tests` |
| Academy (incl. solve notification, CWEs of the lab manifests, cleared progress) | 72 | `services/academy/tests` |
| NexaFlow application (incl. REST API, SOAP services and GraphQL API) | 286 | `services/web/tests` |
| End-to-end (62 labs on both builds, Very Hard and Insane solution scripts and chain steps, REST API, SOAP (incl. XML firewall, MTOM and encodings) and GraphQL (incl. request rules, batches and schema variants) surface, isolation, business, branding, Academy, solve notification, headless Chromium) | 423 | `tests/e2e` |
| Host-side isolation inspection | 1093 checks across 68 containers | `tools/verify_isolation.py` |
| **Total in `./nexaflow test`** | **2370 passed, 0 failed, 0 skipped** | `tools/test_counts.py` summary |
| Self-test (`main.py --self-test`) | 6 steps | `main.py` |
