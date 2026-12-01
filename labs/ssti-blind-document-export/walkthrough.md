# SSTI-05 · Customer document export: blind timing

**Account:** `aisha.khan` (support / customer success) · **Feature:** Customer documents → a customer letter →
Save and export PDF · **Request:** `POST /documents/<documentId>/export` (the saved `body` is the
injection point) · **Environment:** FreeMarker 2.3.34 on Java 21, the `render-docs` service

Every payload and timing below was run against the vulnerable and the secure build of `render-docs`, in a
container limited to half a CPU exactly as the range runs it, with the sample letter below (customer
Holmfirth Building Supplies, Huddersfield). Seeded documents differ slightly in size, and your timings will
differ a little with your machine.

## 1. The feature

Open **Customer documents**, pick a cover letter (for example document 1) and edit its body. The editor documents merge fields:

```text
Dear ${customer.contact_name},

Thank you for renewing your supply agreement with ${sender.company}. Your account team in ${customer.city}
will contact you this week to confirm delivery windows for the coming quarter.

Kind regards,
${sender.full_name}
${sender.title}
```

**Save and export PDF** saves the body and queues the export. A background job renders it into the company letter
layout and delivers it to the portal. NexaFlow never shows the rendered letter. The export history (the document's *Exports* table, or **Customer documents → Export queue** at
`/documents/exports`) only lists when the export was *queued*, *started* and *completed*, and the size and page count of the delivered
document. A normal export of the letter above takes **3–4 ms** at the document service (1 929 bytes, 1 page).

## 2. Is the body template code?

`${customer.city}` is FreeMarker's own interpolation syntax. If the service builds the template by pasting
the body into the layout, anything else FreeMarker understands runs too. You cannot see the output, so you
need an observable side effect.

A FreeMarker loop prints nothing when its body is empty, but it still costs time. Append this line to the
letter, save, and export:

```ftl
<#list 1..13000 as a><#list 1..13000 as b></#list></#list>
```

| Build | Body | Render time measured by the export job |
|---|---|---|
| vulnerable | letter only | 3–4 ms |
| vulnerable | letter + `<#list 1..13000 …>` | **≈ 6.3–6.4 s** (6 293, 6 313 and 6 403 ms in three runs) |
| secure | letter + `<#list 1..13000 …>` | 3 ms |

The difference between *Started* and *Completed* jumps by about six seconds. Only a template engine
executing your directive explains that: the body is evaluated server-side, even though you never see the
result.

Calibration (vulnerable build, half a CPU): `3000 × 3000` ≈ 0.4 s, `10000 × 10000` ≈ 3.9 s,
`12000 × 12000` ≈ 5.5 s, `13000 × 13000` ≈ 6.3 s. If your host is faster and the delay stays under
4 seconds, raise both bounds. Keep it under the 12-second export limit: an export that runs longer is
stopped and marked failed, and a stopped export does not count.

## 3. Lab complete

The validator receives the export job's timing for every export. A vulnerable-build export that rendered
for 4 seconds or more and completed normally solves the lab. Nothing needs to be submitted.

Other side effects leak too. The size of the delivered document depends on what the template printed:

| Build | Appended to the letter | Reported size |
|---|---|---|
| vulnerable | *(nothing)* | 1 929 bytes, 1 page |
| vulnerable | `${7*7}` | 1 932 bytes (`49` was printed, not the 6 characters you typed) |
| vulnerable | `<#if customer.city == "Huddersfield">${"x"?left_pad(5000, "x")}</#if>` | **6 930 bytes, 2 pages** |
| vulnerable | `<#if customer.city == "Leeds">${"x"?left_pad(5000, "x")}</#if>` | 1 930 bytes, 1 page |
| secure | `<#if customer.city == "Huddersfield">${"x"?left_pad(5000, "x")}</#if>` | 2 011 bytes, 1 page (printed literally) |

That gives a boolean oracle with no delay at all: a condition that is true adds 5 000 bytes and a page.

## 4. Why it works

`DocumentExport.renderVulnerable()` does:

```java
String source = LAYOUT.replace("${body_html?no_esc}", body);           // the letter becomes template code
new Template("cover-letter.ftlh", source, cfg).process(model, out);
```

The engine parses and executes every directive in the letter. Throwing the output away (delivering it to
the portal) hides the result but not the evaluation, so time and size still leak.

## 5. The secure build

`renderSecure()` renders a fixed, version-controlled `cover-letter.ftlh`. The letter is **data**:
`MergeTags.renderHtml()` replaces only the allow-listed fields (`${customer.name}`,
`${customer.contact_name}`, `${customer.city}`, …, `${sender.full_name}`, `${today}`) with HTML-encoded
values, and keeps every other character as encoded text. The loop above reaches the portal literally as
`&lt;#list 1..13000 as a&gt;…` and renders in about a millisecond. The configuration also refuses `?new` and
`?api` and wraps only plain data. There is no input filter: the body is simply never parsed as a template.

Switch the lab to the patched build on the dashboard, export the same document again, and compare the
timestamps.
