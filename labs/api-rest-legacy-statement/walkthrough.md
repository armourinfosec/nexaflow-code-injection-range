# Walkthrough: Statement API v1 (REST-03)

**Engine:** FreeMarker 2.3.34 on Java 21 (worker `api-legacy-statement`) · **Account:** `aisha.khan` ·
**API:** REST, `http://127.0.0.1:8580/api/v2` (and the retired `/api/v1`)

## 1. The current version

Sign in as `aisha.khan` and copy the key from **My account → API access**. The v2 statement takes no options:

```bash
curl -s http://127.0.0.1:8580/api/v2/customers/KRD-10053/statement -H "X-API-Key: <your key from /account>"
```

```json
{"currency":"GBP","customer":{"account_number":"KRD-10053","name":"Alder & Finch Engineering"},"html":"<div class=\"nf-statement\" ...","invoices":[...],"period":{...},"totals":{"balance":13411.26,"invoiced":30407.36,"paid":16996.1}}
```

Adding `?footer=...` to the v2 call changes nothing.

## 2. Find the old version

The **Developers** page lists two base URLs: `/api/v2` (current) and `/api/v1`, *retired* and *switched off on
31 March 2027*. It still answers:

```bash
curl -s http://127.0.0.1:8580/api/v1
```

```json
{"documentation":"/api/v1/openapi.json","name":"NexaFlow API","status":"retired","successor":"/api/v2","version":"1.9"}
```

`/api/v1/openapi.json` documents `GET /customers/{account}/statement` with a `footer` query parameter: *text
printed at the bottom of the statement*.

## 3. Probe the footer

```bash
curl -s -G http://127.0.0.1:8580/api/v1/customers/KRD-10053/statement -H "X-API-Key: <your key from /account>" \
  --data-urlencode 'footer=${7*7}'
```

The response carries `Deprecation: true` and a `Link` to the v2 successor, and the footer box at the end of
`statement_html` reads `<div class="statement-footer" ...>49</div>`. `${...}` is FreeMarker's interpolation.

## 4. Compute the designated value

With this reset's operands, for example 9205 and 8945:

```bash
curl -s -G http://127.0.0.1:8580/api/v1/customers/KRD-10053/statement -H "X-API-Key: <your key from /account>" \
  --data-urlencode 'footer=${9205*8945}'
```

The footer shows `82338725` and the lab page reports *The server computed 9205 × 8945 = 82338725 in the
statement.render response*.

## 5. Why it works

v1 and v2 call the same statement service; v2 always sends an empty footer. `renderVulnerable()` replaces the
`${footer}` placeholder of `customer_statement.ftlh` with the footer text before `new Template(...)` parses it,
so the footer is FreeMarker source. (Numbers print without grouping separators because the statement layout
uses the `computer` number format.)

## 6. The fix

Switch to the patched build and repeat step 4: the footer shows `${9205*8945}` as text. `renderSecure()`
parses the layout unchanged and passes the footer as the variable `footer`, which the HTML output format
escapes; the configuration also allows no class instantiation, no `?api` and only plain data.
