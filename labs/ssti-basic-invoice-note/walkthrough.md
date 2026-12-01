# Walkthrough: Invoice notes (SSTI-01)

**Engine:** Jinja2 3.1.6 on Python 3.12 (worker `render-invoice`) · **Account:** `marcus.lindqvist`

## 1. Find the feature

Sign in to NexaFlow as `marcus.lindqvist` and open **Invoices → INV-2026-0142**. The invoice has a
**Notes to customer** field and a **Preview** button that shows the customer-facing invoice.

Type an ordinary note, for example:

```
Thank you for your order. Deliveries for December ship from the Bristol hub.
```

Preview it: the note appears in a green box under the totals.

## 2. Probe for server-side evaluation

Replace the note with a harmless calculation in the most common template syntax:

```
{{7*7}}
```

The preview shows **49** in the notes box. The server computed the expression, so the note is being
evaluated as template code rather than printed as text.

## 3. Compute the designated value

The lab page on the dashboard shows two operands for this reset, for example 4817 and 2903. Ask the
server to multiply them:

```
{{4817*2903}}
```

The preview shows `13983751`. Use your own operands: the validator only accepts the product of the
operands shown on the lab page, and only when it was computed by NexaFlow (the number must not appear in
what you typed). The lab is marked as solved within a few seconds.

## 4. Why it works

`vulnerable_preview()` reads the invoice layout and replaces the `{{ customer_note }}` placeholder with
the text of the note before calling `env.from_string(source)`. The note becomes part of the template
source, so Jinja2 compiles and evaluates anything in it. The environment has `autoescape=True`, which
escapes the *output* of expressions, but the expression itself still runs.

## 5. The fix

Click **Run against the patched build** on the dashboard and repeat step 3. The preview now shows the
text `{{4817*2903}}` literally. `secure_preview()` loads the static `invoice.html` file through a
`FileSystemLoader` and passes the note as the variable `customer_note`; Jinja2 prints the variable's
value and never parses it.
