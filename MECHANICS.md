# Numbers that shape the range

NexaFlow Code Injection Range is a training platform, not a game. This sheet lists the values that decide
how it behaves. `mechanics.json` holds the same values, and each entry names the file it comes from. Nothing
here is estimated.

## Labs

| Value | Amount | Source |
|---|---|---|
| Labs | 46 (8 SSTI, 5 general code injection, 17 REST API, 8 SOAP API, 8 GraphQL API) | `labs/*/lab-manifest.yaml` |
| Basic SSTI / Template context / Blind SSTI / Advanced SSTI | 2 / 1 / 2 / 3 | manifest `category` |
| Expression evaluation / Scripting interfaces | 4 / 1 | manifest `category` |
| REST API / SOAP API / GraphQL API | 17 / 8 / 8 | manifest `category` |
| REST API labs by technique: basic / context / blind / advanced / expression / scripting | 4 / 1 / 2 / 2 / 5 / 3 | manifest `technique` |
| REST API labs: Beginner / Intermediate / Advanced / Very Hard / Insane | 3 / 3 / 3 / 4 / 4 | manifest `difficulty` |
| SOAP API labs by technique: basic / context / blind / advanced / expression / scripting | 3 / 1 / 1 / 1 / 1 / 1 | manifest `technique` |
| SOAP API labs: Beginner / Intermediate / Advanced | 3 / 3 / 2 | manifest `difficulty` |
| GraphQL API labs by technique: basic / context / blind / advanced / expression / scripting | 2 / 1 / 1 / 1 / 2 / 1 | manifest `technique` |
| GraphQL API labs: Beginner / Intermediate / Advanced | 2 / 3 / 3 | manifest `difficulty` |
| Beginner / Intermediate / Advanced / Very Hard / Insane | 10 / 14 / 14 / 4 / 4 | manifest `difficulty` |
| Insane chain steps | 4 per lab, at least 2 techniques (`techniques`), through the REST API and NexaFlow's pages | manifest `chain` |
| Very Hard and Insane reference solutions | `labs/<id>/solution.py`, Python 3 standard library; 1–9 s each against a local range | `labs/*/solution.py`, `tests/e2e/test_hard_rest_labs.py` |
| Template engines | Jinja2 3.1.6 (12 labs), Twig 3.31.1 (7), FreeMarker 2.3.34 (6), Django 5.2.19 (5) | manifest `execution` |
| Code injection runtimes | Python 3.12 `eval`, Node.js 22 `new Function` and `vm`, PHP 8.3 `eval`, SpEL 6.2 | manifest `execution` |
| Hints per lab | 4 (SSTI-01: 3), revealed one at a time | manifest `hints` |
| Labs per worker container | 1 | `docker-compose.yml` |

## Validation

| Value | Amount | Source |
|---|---|---|
| Designated-value operands (SSTI-01, SSTI-02, REST-01, REST-02, REST-03, SOAP-01, SOAP-02, SOAP-03, GQL-01, GQL-02, REST-VH-01) | two random integers 1000–9999 per reset | `services/validator/validator/rules.py` |
| Node token | 32 hex characters per reset, file mode 0400 | `services/validator/validator/rules.py`, workers |
| SSTI-03, REST-04, SOAP-05 and GQL-04 context secret | `erp-` + 24 hex characters per reset | `services/validator/validator/rules.py` |
| SSTI-04, REST-05, SOAP-04, GQL-03 and REST-VH-02 relay password | 8 characters from `a–z0–9` per reset | `services/validator/validator/rules.py` |
| SSTI-05 timing threshold | export rendered in ≥ 4,000 ms and ≤ 14,000 ms, finished normally | manifest `threshold_ms`, `validator/manifests.py` |
| SSTI-05 calibrated delay | `<#list 1..13000>` nested twice ≈ 6.3 s at 0.5 CPU (legitimate letters 3–4 ms) | `services/worker-java` tests |
| Insane labs' service credentials (OAuth client secret 24 hex, access token `nfp_` + 32 hex, signing keys 20 hex, ledger service password 20 hex, session `lss_` + 32 hex) | HMAC-SHA256(node token, label) per reset, derived in the worker | `services/worker-*/…/chain.py`, `Chain.php`, `chain.js` |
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
| Wall-clock budgets | previews and tests 5 s, rule evaluations 3 s, automation runs 5 s, exports 12 s | `docs/architecture.md`, worker sources |
| Node `vm` timeout (CI-05, REST-09, SOAP-08, GQL-08, REST-VH-04, REST-INS-04 dry runs) | 1 s (REST-INS-04 field rules 0.5 s) | `services/worker-node/src/labs/automation_script.js`, `webhook_transform.js`, `soap_transform.js`, `gql_transform.js`, `vh_automation_import.js`, `ins_signed_automation.js` |
| Input caps | templates 20,000 characters, formulas, rules and conditions 500, scripts 8,000 | worker sources |
| Output cap | 64 KB | worker sources |
| Python executor rlimits | CPU = budget, address space 384 MB, file size 1 MB, 64 files, no core | `services/worker-python/nexaflow_worker/executor.py` |
| Node executor heap | 64 MB (`--max-old-space-size=64`) | `services/worker-node/src/server.js` |
| PHP executor | `memory_limit=64M`, `max_execution_time` = budget | `services/worker-php/src/Worker/Executor.php` |
| Java executor JVM | `-Xmx128m`, metaspace 96 MB, stack 512 KB, serial GC | `services/worker-java/src/main/java/com/nexaflow/worker/ExecutorClient.java` |

## Isolation

| Value | Amount | Source |
|---|---|---|
| Worker user | uid/gid 10001, no capabilities, `no-new-privileges`, read-only root | `docker-compose.yml` |
| Worker limits | 0.5 CPU; 192 MB memory (PHP 160 MB, Java 384 MB); 64 processes (Java 128); 256 open files | `docker-compose.yml` |
| Worker storage | tmpfs only: `/srv/worker` 16 MB, `/tmp` 16 MB; no volumes, no bind mounts, no Docker socket | `docker-compose.yml` |
| Lab network | internal, isolated gateway: no internet, no host, no cloud metadata, no external DNS, no database | `docker-compose.yml`, `tests/e2e/test_isolation.py` |
| Published ports | 2, both on the gateway: NexaFlow 8580, Academy 8590, on 127.0.0.1 (or the one address given to `./nexaflow up <address>` for that run) | `docker-compose.yml`, `nexaflow` |
| Docker Engine | 28 or newer | `nexaflow` |
| Memory in use when idle | 2,679 MiB across 52 containers (limits total 12,160 MiB) | `docker stats` on the build host, `docker-compose.yml` |

## NexaFlow and its data

| Value | Amount | Source |
|---|---|---|
| Session lifetime | 8 hours, HttpOnly, SameSite=Lax, CSRF token on every form | `services/web/nexaflow/config.py` |
| API key | `nfk_` + 32 hex (HMAC-SHA256 of the username with `WEB_SECRET_KEY`), one per account, nothing stored | `services/web/nexaflow/api/keys.py` |
| API rate limits | notification checks 10 a minute per key; batches 10 a minute per key; GraphQL requests that select `notificationDeliverable` 10 a minute per key (counted per request, not per field); v3 notification dry runs 120 a minute per key | `services/web/nexaflow/api/core.py` |
| API batch size | up to 50 GET or POST requests, counted as one | `services/web/nexaflow/api/v2.py` |
| Ledger cursor | base64url JSON: position plus at most 5 columns, formulas up to 500 characters | `services/web/nexaflow/api/v2.py` |
| API firewall (v3 routes, v1 partner messages) | NFKC, then per rule set: `PM` 240 characters a value (`{{`, `{%`, `{#`), `NF` 200 (`password`, `relay`, `[`, `__`), `RT` 500 with whitespace squeezed (`T(`, `forname`, `runtime`, `processbuilder`, `exec`, `new `); `403` with `X-Firewall-Rule` | `services/web/nexaflow/api/firewall.py`, `api/v3.py` |
| Automation imports | bundle up to 64 KB (base64 JSON), 20 steps, scripts 8,000 characters | `services/web/nexaflow/api/automations.py` |
| Partner access token, ledger service session | 3,600 s, 1,800 s | `api_ins_partner_pricing.py`, `InsLedgerSession.php` |
| API request body | 256 KB (`MAX_CONTENT_LENGTH`), XML without DTDs or entities (defusedxml 0.7.1) | `services/web/nexaflow/config.py`, `api/core.py` |
| SOAP services | 6 (`/soap/<Service>`, WSDL 1.1 at `?wsdl`); SOAP 1.1, and 1.2 for DocumentService; envelopes parsed with defusedxml (no DTDs or entities), 256 KB | `services/web/nexaflow/soap/` |
| SOAP request policy (RatingService) | raw body refused when it contains `__`, `import` or `open(` (case-insensitive) | `services/web/nexaflow/soap/services.py` |
| SOAP limits | WS-Security Username 500 characters; 20 transform steps per request; template elements 20,000 characters | `services/web/nexaflow/soap/` |
| GraphQL endpoints | 2: `/graphql` (introspection on, queries and one mutation) and `/graphql/partner` (introspection off, suggestions on); graphql-core 3.3.2 | `services/web/nexaflow/gql/` |
| GraphQL limits | one operation per request; 20,000 characters, 4,000 tokens, 8 levels of nesting, 250 fields (fragments expanded); mutations only with POST | `services/web/nexaflow/gql/__init__.py` |
| Published accounts | 7, password `NexaFlow!2026` (`LAB_ACCOUNT_PASSWORD`) | `services/db/init/02-seed.sql`, `.env.example` |
| Seed data | 1 organisation, 16 users, 40 customers, 98 contacts, 24 products, 180 invoices (619 lines, 147 payments), 12 e-mail templates, 4 campaigns, 6 document layouts, 30 documents, 37 exports, 3 report layouts, 8 report definitions, 6 workflows (22 steps), 8 notification templates, 140 deliveries, 10 approval rules, 60 purchase requests, 3 intake forms (24 fields), 8 pricing rules, 5 automations (40 runs), 70 tickets (259 messages), 12 macros, 600 audit entries | `tools/generate_seed.py`, `services/db/init/02-seed.sql` |

## Tests (all passing in this build)

| Suite | Count | Source |
|---|---|---|
| Launcher (address switch, missing secrets, test summary counting) | 33 | `tests/launcher` |
| Python worker (SSTI-01, 03, 04, 08, CI-01, REST-01, 04, 05, 07, SOAP-01, 04, 05, 06, GQL-01, 03, 04, REST-VH-02, REST-INS-01, 02) | 95 | `services/worker-python/tests` |
| PHP worker (SSTI-02, 07, CI-03, REST-02, 06, SOAP-02, GQL-02, 05, REST-VH-01, REST-INS-03) | 86 | `services/worker-php/tests` |
| Java worker (SSTI-05, 06, CI-04, REST-03, 08, SOAP-03, 07, GQL-06, 07, REST-VH-03) | 88 | `services/worker-java/src/test` |
| Node worker (CI-02, CI-05, REST-09, SOAP-08, GQL-08, REST-VH-04, REST-INS-04) | 56 | `services/worker-node/test` |
| Validator | 30 | `services/validator/tests` |
| Academy (incl. solve notification) | 52 | `services/academy/tests` |
| NexaFlow application (incl. REST API, SOAP services and GraphQL API) | 160 | `services/web/tests` |
| End-to-end (46 labs on both builds, Very Hard and Insane solution scripts and chain steps, REST API, SOAP and GraphQL surface, isolation, business, branding, Academy, solve notification, headless Chromium) | 299 | `tests/e2e` |
| Host-side isolation inspection | 821 checks across 52 containers | `tools/verify_isolation.py` |
| **Total in `./nexaflow test`** | **1720 passed, 0 failed, 0 skipped** | `tools/test_counts.py` summary |
| Self-test (`main.py --self-test`) | 6 steps | `main.py` |
