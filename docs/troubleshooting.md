# Troubleshooting

## `Docker Engine 28 or newer is required`

The lab network uses the `isolated` gateway mode added in Docker Engine 28. Upgrade Docker
(`docker version --format '{{.Server.Version}}'`). Do not remove the option: without it the workers could
reach services on the host.

## `Port 8580 is already in use`

Another program (or another range) uses the port. Free it, or set `APP_PORT` / `DASHBOARD_PORT` in `.env`
and run `./nexaflow up` again. The other ranges use 8280/8290 (XSS), 8380/8390 (SQLi), 8480/8490 (OS
command injection), 8680/8690 (NoSQL injection) and 8780/8790 (XPath injection), so they can run side by side.

## `all predefined address pools have been fully subnetted` or `Pool overlaps with other one`

Docker could not create a network. The range pins its subnets (`172.30.50–53.0/24`; tests `172.30.56–59.0/24`;
self-test `172.30.70–73.0/24`) for hosts whose VPN routes cover all of IPv4. If they collide with a network on
your machine, change `EDGE_SUBNET`, `FRONT_SUBNET`, `CORE_SUBNET` and `LABNET_SUBNET` in `.env`, then
`./nexaflow down && ./nexaflow up`.

## The build fails while downloading packages

Images download pinned packages (pip, Composer, Maven) during the build. On VPN hosts with MTU problems the
default `BUILD_NETWORK=host` usually helps. If your Docker forbids host networking for builds, set
`BUILD_NETWORK=default`. The running range never needs the internet.

## `Services did not become ready`

Run `./nexaflow status` and `./nexaflow logs <service>`. The first start of `db` takes a few seconds to load
the seed. The 14 Java workers (`render-docs`, `render-contracts`, `rules-approvals` and the Java API lab workers)
take up to 20 s.

## NexaFlow says "This service is temporarily unavailable"

The lab worker behind that feature is not running or is restarting. Check `./nexaflow status`, then
`./nexaflow reset <lab-id>` to recreate it.

## NexaFlow says "The request took too long to process"

The evaluation exceeded its time budget and was stopped: 5 s for most previews and renders, 3 s for most
formulas, rules and conditions, 12 s for exports (`MECHANICS.md` in the project folder lists every budget). This
is the isolation working. In SSTI-05 a delay must finish **within** the budget to count.

## A lab does not turn *Solved*

* Check the lab page's side card: it must say *running vulnerable*. Observations made against the patched
  build never solve a lab. Use **Launch lab** to switch back.
* The value must come from the server. Typing the expected number or token into the form does not count:
  values that appear in your input are ignored.
* SSTI-02 also needs the engine named in **Check your solution**. SSTI-04 needs the extracted password
  submitted there.
* CI-05 counts only runs triggered by a payment (an event), not by anything else.
* REST-05, SOAP-04, GQL-03, REST-VH-02, SOAP-VH-03 and GQL-VH-02 need the extracted password submitted in **Check
  your solution**, like SSTI-04.
* After `./nexaflow reset <lab-id>` the operands, secrets and node token change, and so do the credentials and
  keys the Insane labs' services derive from the node token: start the chain again from its first step.

## The REST API answers 401, 403, 405, 415 or 429

* `401`: send your key (NexaFlow → My account → *API access*) in the `X-API-Key` header, or as
  `Authorization: Bearer <key>`. Keys are per account and carry that account's role, so use the lab's account.
* `405`: the API accepts GET and POST only; PATCH, PUT and DELETE go as POST with `X-HTTP-Method-Override`.
* `429`: notification checks and batches allow 10 requests a minute per key, v3 notification dry runs 120; wait
  for `Retry-After` seconds.
* `403 request_blocked`: a v3 route's API firewall refused a value; `X-Firewall-Rule` names the rule.
* `415`: send JSON as `application/json`; v3 notification dry runs take `application/merge-patch+json` only.
* `400 invalid_xml`: XML bodies may not contain a `<!DOCTYPE>` or entities.

## A SOAP service answers with a fault

* `401` *Send your API key in the X-API-Key HTTP header*: the SOAP services take the same key as the REST API.
  ContractService takes it in the envelope instead: a `wsse:Security` header with a `UsernameToken` whose
  `Password` (Type `…#PasswordText`) is the key (`wsse:InvalidSecurity` without one).
* `415`: send SOAP 1.1 as `Content-Type: text/xml` and SOAP 1.2 as `application/soap+xml`; only DocumentService
  has a SOAP 1.2 binding. `VersionMismatch`: the envelope namespace does not match the content type.
* *Server did not recognize the value of HTTP Header SOAPAction*: the action is `"<namespace>#<Operation>"`, as in
  the WSDL's `soapAction`; with SOAP 1.2 it goes in the content type's `action` parameter.
* *Document type declarations and entities are not allowed*: remove the `<!DOCTYPE>`. Character references
  (`&#95;`) and CDATA sections are fine. Markup inside an element must be escaped or in CDATA.
* *Your role does not include access to this operation*: use the lab's account and that account's key.

## The GraphQL API answers with an error

GraphQL errors are in `errors`, with a code in `extensions.code`:

* `401 UNAUTHENTICATED` *Send your API key in the X-API-Key header or as an Authorization: Bearer token.*: the
  GraphQL API takes the same key as the REST API.
* `415` *Send the request as application/json*: POST a JSON body (`{"query": "...", "variables": {...}}`) or use
  GET with `query` and `variables` parameters. Mutations need POST (`405` *Mutations are sent with POST.*).
* `GRAPHQL_PARSE_FAILED` or `GRAPHQL_VALIDATION_FAILED`: the message gives the line and column; validation
  errors name the type and often suggest the field or argument you meant. `/graphql/partner` does not answer
  introspection queries.
* `OPERATION_RESOLUTION_FAILURE`: a document with several operations needs `operationName`.
* `QUERY_TOO_COMPLEX`: a request may be 20,000 characters, 4,000 tokens, 8 levels of nesting and 250 fields at
  most, and a query may check at most 20 captions with `templateLint`. On
  `/graphql/notifications` an operation may also use at most 5 aliases and cost at most 50, and a batch carries at
  most 20 operations.
* `403 REQUEST_BLOCKED`: a request rule refused a value; `extensions.rule` and the `X-Firewall-Rule` header name
  the rule.
* A field that introspection showed earlier is missing: some fields exist only for a request with the right
  header, or while the account holds what they need. Introspect again with the same headers and account.
* `FORBIDDEN` *Your role does not include access to this field.*: use the lab's account and that account's key.
* `429 RATE_LIMITED`: requests that select `notificationDeliverable`, and requests to `/graphql/notifications`
  that select `deliverabilityCheck`, are limited to 10 a minute per key; wait for `Retry-After` seconds.

## The Academy shows a worker as offline

`./nexaflow logs <worker>` shows why. Recreate it with `./nexaflow reset <lab-id>`. The validator reseeds a
restarted worker with the same values within 5 s.

## Start again from scratch

```bash
./nexaflow down      # removes containers, networks, volumes and images
rm .env              # optional: new random secrets
./nexaflow up
```
