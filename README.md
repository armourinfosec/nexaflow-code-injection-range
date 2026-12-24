<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset=".github/brand/armour-infosec-on-dark-1200.png">
    <img src=".github/brand/armour-infosec-on-light-1200.png" alt="Armour Infosec" width="360">
  </picture>
</p>

<p align="center">
  <img src=".github/banner.png" alt="NexaFlow Code Injection Training Range by Armour Infosec: a realistic business automation platform with 62 SSTI and code injection labs, Beginner to Insane, each in its own isolated worker container. Jinja2, Django, Twig and FreeMarker; eval, vm and SpEL; REST, SOAP and GraphQL. Intentionally vulnerable: binds to 127.0.0.1 by default; never expose it to a shared or public network" width="100%">
</p>

# NexaFlow Code Injection Range

> ⚠️ **Intentionally vulnerable security training environment.** NexaFlow contains deliberate server-side
> template injection and code injection flaws. Run it only on your own machine. It binds to `127.0.0.1` by
> default and must never be exposed on a shared or public network. Injected templates and code run only inside
> isolated, unprivileged lab containers, never on the host and never inside the NexaFlow application itself.

This range teaches you to find, exploit, understand and fix **server-side template injection** (CWE-1336) in
Jinja2, Django Templates, Twig and FreeMarker, and **server-side code injection** (CWE-94, CWE-95, CWE-917)
through Python `eval`, JavaScript `new Function` and `vm`, PHP `eval` and Spring Expression Language, all
inside the normal workflows of a realistic enterprise product: 13 labs in its web pages, 17 in its REST API, 16 in
its SOAP integration services and 16 in its GraphQL API, on five levels from Beginner to Insane.

| Interface | URL | Purpose |
|---|---|---|
| **Code Injection Range** (NexaFlow Security Academy) | http://127.0.0.1:8590 | Training dashboard: lab catalogue, objectives, hints, walkthroughs, vulnerable vs secure source, launch, patched-build switch, reset, progress |
| **NexaFlow** | http://127.0.0.1:8580 | The business application under test: process automation and document management for Kestrel Ridge Distribution Ltd (customers, invoices, documents, templates, reports, workflows, approvals, pricing, support, analytics, administration), its partner and mobile REST API under `/api`, its SOAP integration services under `/soap` and its report builder GraphQL API under `/graphql` |

NexaFlow looks and behaves like a real product and contains no training wording or hints. Everything about
the labs lives in the Academy.

## Quick start

Requirements: Docker Engine **28+** with the Compose plugin, about 5 GB of free RAM (the 68 containers use
about 3.3 GiB when idle) and 3 GB of disk, and internet access while the images build.

```bash
./nexaflow up        # build and start (the first build takes several minutes)
# open http://127.0.0.1:8590, pick a lab and press "Launch lab"
./nexaflow down      # stop and remove containers, networks, volumes and images
```

Other commands: `./nexaflow stop | status | logs [service] | reset [lab-id|all] | test`.
`python3 main.py` does the same as `up` and opens the Academy.

### Reaching it from another machine (trusted lab network only)

The range runs on `127.0.0.1` by default. To use it from another machine on a **trusted, isolated lab
network**, give `up` one of this machine's own IPv4 addresses:

```bash
./nexaflow up 192.168.1.7    # NexaFlow on http://192.168.1.7:8580, the Academy on http://192.168.1.7:8590
./nexaflow up                # back to 127.0.0.1
```

> ⚠️ On that address the intentionally vulnerable range is reachable by **every machine that can reach it**,
> and anyone who can open it can run code inside its lab containers. Use it only on a trusted, isolated lab
> network, never on a shared or public one. The address applies to that run only and is never written to
> `.env`. `0.0.0.0`, host names and addresses that are not on this machine are refused.

Accounts (synthetic; password `NexaFlow!2026`, set as `LAB_ACCOUNT_PASSWORD` in `.env`):

| Username | Role |
|---|---|
| `marcus.lindqvist` | Finance |
| `tom.becker` | Document designer |
| `leo.martins` | Reporting analyst |
| `priya.raman` | Operations (workflows and automation) |
| `aisha.khan` | Customer support |
| `elena.rossi` | Marketing |
| `dana.okafor` | Administrator |

## Labs

| # | Code | Lab | Category | Level | Engine / runtime | CWE |
|---|---|---|---|---|---|---|
| 1 | SSTI-01 | Invoice notes: basic template injection | Basic SSTI | Beginner | Jinja2 (Python) | CWE-1336 |
| 2 | SSTI-02 | Email template preview: identify the engine | Basic SSTI | Beginner | Twig (PHP) | CWE-1336 |
| 3 | SSTI-03 | Report layouts: exploring the Django template context | Template context | Intermediate | Django Templates | CWE-1336 |
| 4 | SSTI-04 | Approval notifications: blind boolean extraction | Blind SSTI | Intermediate | Jinja2 | CWE-1336 |
| 5 | SSTI-05 | Customer document export: blind timing | Blind SSTI | Intermediate | FreeMarker (Java) | CWE-1336 |
| 6 | SSTI-06 | Contract layouts: FreeMarker object instantiation | Advanced SSTI | Advanced | FreeMarker | CWE-1336 |
| 7 | SSTI-07 | Campaign emails: escaping a Twig sandbox through a helper | Advanced SSTI | Advanced | Twig sandbox | CWE-1336 |
| 8 | SSTI-08 | Support macros: bypassing a template denylist | Advanced SSTI | Advanced | Jinja2 | CWE-1336 |
| 9 | CI-01 | Discount rules: escaping a Python `eval` | Expression evaluation | Advanced | Python `eval` | CWE-95 |
| 10 | CI-02 | Intake form validation: the `Function` constructor | Expression evaluation | Intermediate | Node.js `new Function` | CWE-95 |
| 11 | CI-03 | Calculated report columns: PHP `eval` | Expression evaluation | Intermediate | PHP `eval` | CWE-95 |
| 12 | CI-04 | Approval routing: Spring Expression Language | Expression evaluation | Advanced | SpEL (Java) | CWE-917 |
| 13 | CI-05 | Automation scripts: `vm` is not a sandbox (multi-stage) | Scripting interfaces | Advanced | Node.js `vm` | CWE-94 |

### REST API

Each REST lab also names the technique it teaches, one of the six categories above (an Insane lab names every
technique its chain uses).

| # | Code | Lab | Technique | Level | Engine / runtime | CWE |
|---|---|---|---|---|---|---|
| 14 | REST-01 | Quote API: template code in a nested notes array | Basic SSTI | Beginner | Jinja2 | CWE-1336 |
| 15 | REST-02 | Partner messages: the XML body that becomes a template | Basic SSTI | Beginner | Twig | CWE-1336 |
| 16 | REST-03 | Statement API v1: a retired version that still renders | Basic SSTI | Beginner | FreeMarker | CWE-1336 |
| 17 | REST-04 | Report API: a rendered header you only get by asking | Template context | Intermediate | Django Templates | CWE-1336 |
| 18 | REST-05 | Batch API: blind extraction, many checks per request | Blind SSTI | Intermediate | Jinja2 | CWE-1336 |
| 19 | REST-06 | Ledger API: an expression inside the pagination cursor | Expression evaluation | Intermediate | PHP `eval` | CWE-95 |
| 20 | REST-07 | Receipt templates: a PATCH behind method override | Advanced SSTI | Advanced | Jinja2 | CWE-1336 |
| 21 | REST-08 | Approval rules: an endpoint the OpenAPI document leaves out | Expression evaluation | Advanced | SpEL (Java) | CWE-917 |
| 22 | REST-09 | Webhook transforms: when a string becomes an object | Scripting interfaces | Advanced | Node.js `vm` | CWE-94 |
| 39 | REST-VH-01 | Partner messages v3: a dialect header behind the firewall | Basic SSTI | Very Hard | Twig | CWE-1336 |
| 40 | REST-VH-02 | Notification dry-run: a status code is the only answer | Blind SSTI | Very Hard | Jinja2 | CWE-1336 |
| 41 | REST-VH-03 | Routing rules v3: a type allowlist that forgets getClass() | Expression evaluation | Very Hard | SpEL (Java) | CWE-917 |
| 42 | REST-VH-04 | Automation import: a hardened sandbox and a host-realm helper | Scripting interfaces | Very Hard | Node.js `vm` | CWE-94 |
| 43 | REST-INS-01 | Partner pricing: portal branding to quote simulation | Template context, Expression evaluation | Insane | Django Templates, Python `eval` | CWE-95 |
| 44 | REST-INS-02 | Signed exports: a pattern oracle to a trusted template | Blind SSTI, Advanced SSTI | Insane | Jinja2 sandbox, Jinja2 | CWE-1336 |
| 45 | REST-INS-03 | Ledger columns: a dunning letter to a stored formula | Template context, Expression evaluation | Insane | Twig sandbox, PHP `eval` | CWE-95 |
| 46 | REST-INS-04 | Signed automations: a rule oracle to a trusted dry run | Blind SSTI, Scripting interfaces | Insane | Node.js `vm` | CWE-94 |

### SOAP API

Like the REST labs, each SOAP lab names the technique it teaches (an Insane lab names every technique its chain
uses).

| # | Code | Lab | Technique | Level | Engine / runtime | CWE |
|---|---|---|---|---|---|---|
| 23 | SOAP-01 | SOAP letters: the closing line that is part of the letterhead | Basic SSTI | Beginner | Jinja2 | CWE-1336 |
| 24 | SOAP-02 | SOAP e-mail previews: the SOAPAction that picks the old mail engine | Basic SSTI | Beginner | Twig | CWE-1336 |
| 25 | SOAP-03 | SOAP 1.2 statements: an operation only one binding offers | Basic SSTI | Beginner | FreeMarker | CWE-1336 |
| 26 | SOAP-04 | SOAP template validation: a fault is an answer | Blind SSTI | Intermediate | Jinja2 | CWE-1336 |
| 27 | SOAP-05 | SOAP report headers: the element that only counts in its own namespace | Template context | Intermediate | Django Templates | CWE-1336 |
| 28 | SOAP-06 | SOAP discount formulas: a request policy that reads the bytes, not the XML | Expression evaluation | Intermediate | Python `eval` | CWE-95 |
| 29 | SOAP-07 | SOAP contract clauses: the WS-Security username on the signature line | Advanced SSTI | Advanced | FreeMarker | CWE-1336 |
| 30 | SOAP-08 | SOAP transform pipelines: the step kind kept for old pipelines | Scripting interfaces | Advanced | Node.js `vm` | CWE-94 |
| 47 | SOAP-VH-01 | Cover notes: an attachment the XML firewall never reads | Basic SSTI | Very Hard | Jinja2 | CWE-1336 |
| 48 | SOAP-VH-02 | Report footers: an envelope in another encoding | Template context | Very Hard | Django Templates | CWE-1336 |
| 49 | SOAP-VH-03 | Digest queue: the same answer, a different time | Blind SSTI | Very Hard | Twig | CWE-1336 |
| 50 | SOAP-VH-04 | Rating v2: identifiers the firewall cannot read | Expression evaluation | Very Hard | Python `eval` | CWE-95 |
| 51 | SOAP-INS-01 | Countersigned contracts: a yes/no condition to a trusted layout | Blind SSTI, Advanced SSTI | Insane | SpEL, FreeMarker (Java) | CWE-1336 |
| 52 | SOAP-INS-02 | Approval bridge: a notice template to a service account | Template context, Expression evaluation | Insane | FreeMarker, SpEL (Java) | CWE-917 |
| 53 | SOAP-INS-03 | Partner rate cards: a fault oracle to a stored formula | Blind SSTI, Expression evaluation | Insane | Jinja2 sandbox, Python `eval` | CWE-95 |
| 54 | SOAP-INS-04 | Partner triggers: a trigger description to a trusted script | Template context, Scripting interfaces | Insane | Node.js `vm` | CWE-94 |

### GraphQL API

Each GraphQL lab names its technique too (an Insane lab names every technique its chain uses).

| # | Code | Lab | Technique | Level | Engine / runtime | CWE |
|---|---|---|---|---|---|---|
| 31 | GQL-01 | Report builder: an argument only introspection shows | Basic SSTI | Beginner | Jinja2 | CWE-1336 |
| 32 | GQL-02 | Report builder: a field behind an interface | Basic SSTI | Beginner | Twig | CWE-1336 |
| 33 | GQL-03 | Notifications: many guesses in one query with aliases | Blind SSTI | Intermediate | Jinja2 | CWE-1336 |
| 34 | GQL-04 | Partner GraphQL: introspection is off, suggestions are not | Template context | Intermediate | Django Templates | CWE-1336 |
| 35 | GQL-05 | Report builder: formulas inside an input object | Expression evaluation | Intermediate | PHP `eval` | CWE-95 |
| 36 | GQL-06 | Customer documents: an argument three levels down | Advanced SSTI | Advanced | FreeMarker | CWE-1336 |
| 37 | GQL-07 | Approval routing: a SpEL condition through a mutation | Expression evaluation | Advanced | SpEL (Java) | CWE-917 |
| 38 | GQL-08 | Automation preview: a custom scalar that takes more than a name | Scripting interfaces | Advanced | Node.js `vm` | CWE-94 |
| 55 | GQL-VH-01 | Layout preview: an enum that changes the syntax | Basic SSTI | Very Hard | FreeMarker | CWE-1336 |
| 56 | GQL-VH-02 | Deliverability: aliases capped, batches not | Blind SSTI | Very Hard | Django Templates | CWE-1336 |
| 57 | GQL-VH-03 | Email blocks: escapes the firewall does not decode | Template context | Very Hard | Twig sandbox | CWE-1336 |
| 58 | GQL-VH-04 | Theme preview: snippets that skip the sandbox | Advanced SSTI | Very Hard | Jinja2 sandbox, Jinja2 | CWE-1336 |
| 59 | GQL-INS-01 | Shared dashboards: a lint oracle to widget formulas | Blind SSTI, Expression evaluation | Insane | Twig sandbox, PHP `eval` | CWE-95 |
| 60 | GQL-INS-02 | Helpdesk integration: a signature preview to a trusted template | Template context, Advanced SSTI | Insane | Django Templates, Jinja2 | CWE-1336 |
| 61 | GQL-INS-03 | Inbound events: a guard oracle to a replayed transform | Blind SSTI, Scripting interfaces | Insane | Node.js `vm` | CWE-94 |
| 62 | GQL-INS-04 | Delegated routing: a layout check to a legacy route | Blind SSTI, Expression evaluation | Insane | FreeMarker, SpEL (Java) | CWE-917 |

62 labs: 13 in NexaFlow's pages, 17 in its REST API, 16 in its SOAP services, 16 in its GraphQL API.

- Levels: 10 Beginner · 14 Intermediate · 14 Advanced · 12 Very Hard · 12 Insane.
- Categories (a page lab's category, an API lab's technique): 13 Basic SSTI · 6 Template context · 8 Blind SSTI ·
  10 Advanced SSTI · 17 Expression evaluation · 8 Scripting interfaces.
- Engines (a lab that uses two counts for both): Jinja2 16 · Twig 10 · FreeMarker 10 · Django Templates 8 ·
  Node.js `vm` 8 · SpEL 7 · Python `eval` 5 · PHP `eval` 5 · Node.js `new Function` 1.
- Worker images: 26 Python · 14 Java · 13 PHP · 9 Node.js.

Full catalogue: [docs/lab-catalog.md](docs/lab-catalog.md).

### Very Hard and Insane

The two levels above Advanced, all of them API labs: 4 Very Hard and 4 Insane labs for each API, 24 in all
(REST 39–46, SOAP 47–54, GraphQL 55–62).

- **Very Hard**: one technique with at least two of these in the way: layered defences, each of which has to be
  beaten (an API firewall or an XML gateway that normalises values and limits their length, a type allowlist, a
  partial sandbox or a hardened `vm` context); a weak oracle (only a status code, a delay or a Boolean, so
  extraction needs a script); a quirk to identify first (a second template dialect, another encoding, a syntax
  switch); an unusual way in (a header, a retired version, a merge patch, an MTOM attachment, an enum value, a
  batch of GraphQL operations, a string escape).
- **Insane**: a chain of three or four steps, each needing what the one before it gave, across at least two
  techniques. The lab's own API carries the key step, and at least one step goes through NexaFlow's pages or
  another of its APIs. Finding the way in is part of it (a page only one role sees, a WSDL-only operation, a field
  only introspection shows, a schema that changes with a token or a delegation), and only the last step reveals
  the objective.

Both are hard, not unfair: solvable the same way every time, without guessing a secret or brute force. Each one's
walkthrough ends with a reference solution script (`labs/<id>/solution.py`, Python 3 standard library) that
solves it against a local range and stops with `BLOCKED` on the patched build; the end-to-end tests run every
script on both builds, each within five minutes.

Each lab has:
- a manifest (`labs/<id>/lab-manifest.yaml`) with its objective, prerequisites, completion condition, reset
  procedure, CWE and secure-implementation reference;
- hints and a solution walkthrough written from payloads that were actually run;
- a vulnerable and a secure implementation side by side, with the source-to-sink flow, root cause and
  remediation;
- a regression test proving the exploit works on the vulnerable build and fails on the secure build.

## API labs

### REST

The REST labs use NexaFlow's partner and mobile API, served by NexaFlow itself on the same port, through the
same gateway:

| What | Where |
|---|---|
| Base URL (current) | `http://127.0.0.1:8580/api/v2` |
| Base URL (retired, still answering) | `http://127.0.0.1:8580/api/v1` |
| Base URL (preview, behind the API firewall) | `http://127.0.0.1:8580/api/v3` |
| OpenAPI documents | `http://127.0.0.1:8580/api/openapi.json` (v2) · `http://127.0.0.1:8580/api/v1/openapi.json` · `http://127.0.0.1:8580/api/v3/openapi.json` |
| JavaScript client | `http://127.0.0.1:8580/static/js/api-client.js` |
| Your API key | NexaFlow → **My account** → *API access*, or **Developers** in the user menu |

Every account has its own key (`nfk_…`). Send it in the `X-API-Key` header (or as `Authorization: Bearer
<key>`); the key carries that account's role and permissions:

```bash
curl -s http://127.0.0.1:8580/api/v2/me -H "X-API-Key: <your key from /account>"
```

The API uses the same data and accounts as the web pages, and like them it never evaluates anything itself:
every request that renders or evaluates is handed to the lab's own worker. XML request bodies are parsed with
defusedxml (no DTDs, no entities). The v3 routes sit behind an API firewall, which screens every decoded value of
a request and answers `403` with the rule's id in `X-Firewall-Rule`.

### SOAP

The SOAP labs use NexaFlow's integration services for ERP, CRM and contract-assembly systems, also served by
NexaFlow on the same port. Each service publishes a WSDL; the Developers page lists them:

| Service | Address | Protocols | WSDL |
|---|---|---|---|
| DocumentService | `/soap/DocumentService` | SOAP 1.1 and SOAP 1.2 | `http://127.0.0.1:8580/soap/DocumentService?wsdl` |
| TemplateService | `/soap/TemplateService` | SOAP 1.1 | `http://127.0.0.1:8580/soap/TemplateService?wsdl` |
| ReportService | `/soap/ReportService` | SOAP 1.1 | `http://127.0.0.1:8580/soap/ReportService?wsdl` |
| RatingService | `/soap/RatingService` | SOAP 1.1 | `http://127.0.0.1:8580/soap/RatingService?wsdl` |
| ContractService | `/soap/ContractService` | SOAP 1.1, WS-Security UsernameToken | `http://127.0.0.1:8580/soap/ContractService?wsdl` |
| AutomationService | `/soap/AutomationService` | SOAP 1.1 | `http://127.0.0.1:8580/soap/AutomationService?wsdl` |
| ApprovalService | `/soap/ApprovalService` | SOAP 1.1, WS-Security UsernameToken (service-account operations) | `http://127.0.0.1:8580/soap/ApprovalService?wsdl` |
| DocumentService 4.0 | `/soap/v2/DocumentService` | SOAP 1.1 | `http://127.0.0.1:8580/soap/v2/DocumentService?wsdl` |
| TemplateService 3.0 | `/soap/v2/TemplateService` | SOAP 1.1 | `http://127.0.0.1:8580/soap/v2/TemplateService?wsdl` |
| ReportService 3.0 | `/soap/v2/ReportService` | SOAP 1.1 | `http://127.0.0.1:8580/soap/v2/ReportService?wsdl` |
| RatingService 2.0 | `/soap/v2/RatingService` | SOAP 1.1 | `http://127.0.0.1:8580/soap/v2/RatingService?wsdl` |

The services are document/literal. A SOAP 1.1 request is sent as `text/xml` with a `SOAPAction` header, a
SOAP 1.2 request as `application/soap+xml` with an `action` parameter; errors are SOAP faults. The same API key
goes in the `X-API-Key` header, except on ContractService, which takes a WS-Security UsernameToken whose
PasswordText is the key, and on the ApprovalService operations its WSDL binds to a service account, which take that
account's UsernameToken:

```bash
curl -s http://127.0.0.1:8580/soap/DocumentService \
  -H 'Content-Type: text/xml; charset=utf-8' \
  -H 'SOAPAction: "urn:nexaflow:documents#ListDocuments"' \
  -H 'X-API-Key: <your key from /account>' \
  --data-binary @- <<'EOF'
<soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/" xmlns:d="urn:nexaflow:documents">
  <soap:Body><d:ListDocuments><customerAccount>KRD-10053</customerAccount></d:ListDocuments></soap:Body>
</soap:Envelope>
EOF
```

Envelopes are parsed with defusedxml: a document type declaration or an entity is answered with a fault. The
SOAP handlers only read the request elements and hand the values to the lab's worker, like the REST API. The
version 2 services (under `/soap/v2/`) sit behind an XML firewall, which answers a `Client` fault naming the rule
(also in the `X-Firewall-Rule` header) and passes nothing on.

### GraphQL

The GraphQL labs use the report builder's GraphQL API, also served by NexaFlow on the same port:

| Endpoint | What | Introspection |
|---|---|---|
| `http://127.0.0.1:8580/graphql` | Customers, invoices, products, reports and datasets, search, notification checks, automation previews, document layouts, themes, e-mail blocks, dashboards, approvals and automations, and a few mutations (approval route simulation, inbound event replay). The schema a request sees can depend on the account and on headers | On |
| `http://127.0.0.1:8580/graphql/partner` | Report headers for partner portals; its schema ships with the partner onboarding pack | Off |
| `http://127.0.0.1:8580/graphql/notifications` | Notification templates and delivery checks for bulk tools; also takes a JSON array of operations in one request | On |

Queries are sent as JSON with `POST` (`{"query": …, "variables": …, "operationName": …}`) or as `GET` query
parameters; mutations need `POST`. The same API key goes in the `X-API-Key` header (or `Authorization: Bearer`):

```bash
curl -s http://127.0.0.1:8580/graphql -H 'X-API-Key: <your key from /account>' -H 'Content-Type: application/json' \
  -d '{"query":"{ viewer { username role } products { sku name unitPrice } }"}'
```

Errors follow the GraphQL format with a code in `extensions.code` (`UNAUTHENTICATED`, `FORBIDDEN`,
`BAD_USER_INPUT`, `NOT_FOUND`, `GRAPHQL_VALIDATION_FAILED`, `RATE_LIMITED`, …). A request carries one operation
(on `/graphql/notifications`, a JSON array of up to 20) of at most 20,000 characters, 4,000 tokens, 8 levels of
nesting and 250 fields, and requests that select the notification check are limited to 10 a minute per key. On
`/graphql/notifications` an operation can use at most 5 aliases and cost at most 50, and requests with delivery
checks are limited to 10 a minute per key (a batch counts once). Some fields of `/graphql` are screened by
request rules first, which answer `403` with the rule in `extensions.rule` and the `X-Firewall-Rule` header. Objects have global IDs (`node(id:)`). The resolvers only read NexaFlow's records and
hand the arguments to the lab's worker, like the REST and SOAP handlers.

**Completion is validated from observed behaviour, never by matching payload strings.** NexaFlow reports
every worker call to a validator, which checks for:
- a value only the server could have computed (per-reset random operands);
- a per-reset secret or node token that appears in the output but in none of the inputs;
- a render time measured by NexaFlow;
- a secret the learner extracted blind and submitted.

When a lab is solved, the Academy shows a toast and a banner at once, and so does NexaFlow behind an
**On | Off** switch (starts On). On NexaFlow's **first launch** in your browser (every page of the tab that
first opens it), a small "✓ Solve messages On | Off" pill bottom left lets you choose right away; once you pick
On or Off in it, the switch is set and the pill goes (it stays gone on that tab's other pages and reloads).
After that NexaFlow shows no pill and the switch is in the Academy (each lab page and the Progress page).
Solves reach both even when no Academy page is open.

## How it is built

```
Browser ─127.0.0.1:8580─┐                ┌─► web (NexaFlow, Flask) ──┐      ┌─► render-invoice  render-reports  render-notify
Browser ─127.0.0.1:8590─┴─► gateway ─────┤   jobs (queue runner) ────┤labnet├─► render-support  rules-pricing           (Python)
                          (nginx, only    └─► academy ─► validator ───┘intern├─► render-mail  render-campaigns  calc-reports (PHP)
                           published       db (PostgreSQL, core net only)    ├─► render-docs  render-contracts  rules-approvals (Java)
                           service)                                          ├─► rules-forms  automation-runner      (Node.js)
                                                                             └─► api-* (the 17 REST, 16 SOAP and 16 GraphQL API labs, same four images)
```

- **NexaFlow never evaluates user templates or code itself.** Every preview, rule test, export, automation
  run and API request (REST, SOAP or GraphQL) that renders or evaluates is a call to the worker that owns the
  lab.
- **Each lab is its own worker container**, with a vulnerable and a secure implementation. The Academy's
  *Run against the patched build* switch selects which one runs.
- **Workers are locked down:**
  - they run as uid 10001 with no capabilities, `no-new-privileges` and a read-only root;
  - CPU, memory and process counts are limited, and the workspace is a tmpfs;
  - they have no volumes, no bind mounts and no Docker socket;
  - they sit only on an internal network with an isolated gateway, so they cannot reach the internet, cloud
    metadata, outside DNS, the host or the database.
- **Every evaluation runs in a child process** with a hard time budget and memory limits. A runaway template
  is killed and the worker keeps serving.

More: [architecture](docs/architecture.md) · [execution isolation](docs/execution-isolation.md) ·
[security model](docs/security-model.md).

## Tests

```bash
./nexaflow test
```

This runs every suite against a separate, throwaway copy of the range and removes it afterwards:
- the launcher's own tests (40): `up` without an address binds 127.0.0.1, bad addresses are refused before
  anything starts, `.env` never receives the address and only gains internal secrets it lacks, the validator is
  given only the secrets it uses, git tracks every file the range needs (so a fresh clone has every template),
  and the summary below counts every runner's results correctly;
- the regression suites of the four worker images: 129 Python, 98 PHP, 137 Java and 62 Node.js tests. They
  prove each exploit works on the vulnerable implementation and fails on the secure one, and that runaway
  evaluations are killed;
- the validator (30), Academy (72, including the solve notification and cleared progress) and NexaFlow (286, including the REST API,
  the SOAP services and the GraphQL API) suites;
- a host-side isolation inspection (1093 checks across 68 containers);
- 423 end-to-end tests, including four in a headless Chromium for what the learner's browser shows. They exploit
  every lab through the real NexaFlow routes, REST API, SOAP services and GraphQL API and confirm the validator
  marks it solved. They replay the same payload against the patched build (blocked, lab unsolved, feature still
  working), run each Very Hard and Insane lab's solution script against both builds (and check that the patched
  build stops an Insane chain at each injection step, even with the secret an earlier step would give), probe
  isolation from inside the Python, Node.js, PHP and Java runtimes, check the API's keys, documents, XML parsing,
  method override, rate limits, batches and firewall, the SOAP services' WSDLs, versions, actions, faults,
  WS-Security, XML firewall, MTOM attachments and encodings, the GraphQL API's keys, introspection,
  suggestions, limits, rate limits, batches, request rules and schema variants, and check that NexaFlow shows no
  training wording.

The run ends with a table of each suite's passed, failed and skipped tests and one line such as
`TOTAL: 2370 passed, 0 failed, 0 skipped`. It reports `ALL TEST SUITES PASSED` (exit code 0) only when nothing
failed or was skipped. A suite that crashed, did not run or whose counts cannot be read counts as a failure.

`python3 main.py --self-test out.json` runs a shorter end-to-end check, and
`python3 main.py --screenshot out.png` saves a picture of the Academy's Labs page.

## Documentation

| Document | Content |
|---|---|
| [installation](docs/installation.md) | Requirements, commands, settings, tests, uninstall |
| [architecture](docs/architecture.md) | Services, networks, the worker contract, observations, validator API, manifests |
| [lab catalogue](docs/lab-catalog.md) | All labs with routes, parameters, objectives and completion conditions |
| [SSTI fundamentals](docs/ssti-fundamentals.md) | How template injection happens, the impact ladder, methodology, blind SSTI |
| [template engine comparison](docs/template-engine-comparison.md) | Jinja2, Django, Twig and FreeMarker: syntax, probes, objects, sandboxes |
| [server-side code injection](docs/server-side-code-injection.md) | eval-style injection vs SSTI vs OS command injection; false sandboxes |
| [execution isolation](docs/execution-isolation.md) | Containers, per-evaluation limits, networks, secrets |
| [remediation](docs/remediation.md) | The secure implementation of every lab and the general rules |
| [security model](docs/security-model.md) | Threat model, controls, validation, known limits |
| [troubleshooting](docs/troubleshooting.md) | Docker version, ports, subnets, builds, labs that do not solve, REST, SOAP and GraphQL errors |

## Known limits

- Containers share the host kernel. For classroom or shared use, run the range inside a dedicated VM.
- A learner with code execution in a worker can read that worker's own keys and can print its node token on
  purpose. This affects training integrity only, not the host or other labs. See the
  [security model](docs/security-model.md).

Use this range only for authorised training on systems you own.

## License

[MIT](LICENSE) © 2026 Armour Infosec.

The Armour Infosec name and logo are trademarks of Armour Infosec and are not licensed under the MIT
licence. The fictional companies, people and data in this lab are invented for training.
