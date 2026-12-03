# Server-side template injection: fundamentals

## What a template engine does

A template engine turns a **template** (text with placeholders and logic) plus a **context** (data) into
output. The template is code in a small language: `{{ invoice.total }}` reads a value, `{% if %}` and
`<#if>` branch, filters and built-ins transform values, and most engines can call methods on the objects in
the context.

```
template (code, developer-owned)  +  context (data, may be user-controlled)  →  output
```

That split is the whole security model. Data in the context is safe to come from users, as long as output
encoding is right. The template is code: whoever writes it controls what the engine executes.

## The vulnerability (CWE-1336)

**Server-side template injection (SSTI)** happens when user-controlled input becomes part of the
*template*, not the *context*. The engine then parses the input as template code and evaluates it on the
server.

```python
# vulnerable: the note becomes template source
source = LAYOUT.replace("<!--customer-note-->", note)
html = env.from_string(source).render(invoice=invoice)

# safe: the note is data
html = env.get_template("invoice.html").render(invoice=invoice, note=note)
```

Common ways it happens in real products:

* splicing user text into a template before rendering it (SSTI-01, SSTI-05);
* home-grown "merge tag" features built on top of a full template engine (SSTI-02);
* letting users author templates without restricting the engine or the context (SSTI-03, 04, 06, 07, 08);
* the same mistakes behind an API, where the way in is an API feature: a nested JSON array, another content
  type, a retired version, an optional field, a batch endpoint or a method override (REST-01 to REST-05,
  REST-07), or a SOAP feature: an operation only the WSDL lists, a SOAPAction, another SOAP version, a fault, an
  imported schema's namespace or a WS-Security header (SOAP-01 to SOAP-05, SOAP-07), or a GraphQL feature: a
  deprecated argument, a field behind an interface, aliases, an endpoint without introspection or an argument on
  a nested field (GQL-01 to GQL-04, GQL-06);
* the same mistakes behind layered defences: a request firewall that a second template dialect, an MTOM
  attachment, another character encoding, another tag syntax or escaped string literals get past (REST-VH-01,
  SOAP-VH-01, SOAP-VH-02, GQL-VH-01, GQL-VH-03), an answer cut down to a status code, a constant reply or a
  true/false value (REST-VH-02, SOAP-VH-03, GQL-VH-02), or a sandboxed layout whose snippet helper renders
  without the sandbox (GQL-VH-04);
* one step of a chain, where a template reads a credential that the next step needs (REST-INS-01 to
  REST-INS-03, SOAP-INS-02, SOAP-INS-03, GQL-INS-01, GQL-INS-02, GQL-INS-04), or where a template that a leaked
  credential makes trusted renders without restrictions (REST-INS-02, SOAP-INS-01, GQL-INS-02).

Output autoescaping does **not** help. It encodes the *results* of expressions, but injected template code
is evaluated before any output is produced.

## Impact ladder

1. **Evaluation**: the engine computes attacker expressions (`{{7*7}}` → `49`). This proves the bug
   (SSTI-01, SSTI-02, REST-01 to REST-03, SOAP-01 to SOAP-03, GQL-01, GQL-02, REST-VH-01, SOAP-VH-01,
   GQL-VH-01).
2. **Context disclosure**: the attacker reads objects in the context, including secrets the page never
   shows (SSTI-03, SSTI-04, REST-04, REST-05, SOAP-04, SOAP-05, GQL-03, GQL-04, REST-VH-02, SOAP-VH-02,
   SOAP-VH-03, GQL-VH-02, GQL-VH-03, and the template steps of REST-INS-01 to REST-INS-03, SOAP-INS-02,
   SOAP-INS-03, GQL-INS-01, GQL-INS-02 and GQL-INS-04).
3. **Object access**: the attacker walks from context objects or literals to the host language's runtime:
   Python's `__class__`/`__subclasses__()`, Java classes via FreeMarker's `?new`, PHP functions via
   permissive helpers (SSTI-06, 07, 08, REST-07, SOAP-07, GQL-06, GQL-VH-04, and the last steps of
   REST-INS-02, SOAP-INS-01 and GQL-INS-02).
4. **Code execution**: arbitrary code runs with the privileges of the rendering process: file reads, network
   access, process creation.

In this range every lab stops at a training objective (a computed value, a context secret or the worker's
node token) and runs in an isolated container, so step 4 is contained. In a real product step 4 usually
means full compromise of the server.

## Methodology

1. **Find template features.** Look for anything that "personalises", "merges", "previews" or "formats":
   e-mail and document templates, notes printed on documents, report headers, notifications, macros.
2. **Probe for evaluation.** Submit a mathematical expression in several syntaxes and look for its *result*:
   `{{7*7}}`, `${7*7}`, `<%= 7*7 %>`, `#{7*7}`, `{{7|add:7}}`, and the alternative delimiters some products
   configure (`[=7*7]`, `[[7*7]]`). A changed value (49, 14) proves server-side evaluation. A parser error is
   also a strong signal.
3. **Identify the engine.** Use behaviour, not guesses. See
   [template-engine-comparison.md](template-engine-comparison.md) for a decision tree. Error messages often
   name the engine.
4. **Explore the context.** Print objects (`{{ org }}`), list what they expose, and read documentation for
   the engine's built-ins and the framework's objects.
5. **Escalate carefully.** Use the engine's documented object model to reach the runtime, then prove impact
   with a harmless action. In this range that action is reading the worker's node token.

## Blind SSTI

The output may never come back: notifications are e-mailed, documents are delivered elsewhere. Evaluation
still leaks through side channels:

* **Boolean**: a conditional changes something observable (*sent* or *skipped*, error or no error, a status
  code, the size of the output). SSTI-04, REST-05, SOAP-04, GQL-03, REST-VH-02 and GQL-VH-02 extract a secret
  one comparison at a time this way, and so do the template steps of REST-INS-02, SOAP-INS-03, GQL-INS-01 and
  GQL-INS-04.
* **Timing**: a bounded loop makes rendering measurably slower. SSTI-05 shows an export finishing seconds
  later; SOAP-VH-03 extracts a secret from the time a digest takes when every answer is the same.
* **Side effects**: sizes, page counts or files written.

Blind does not mean safe. Suppressing output changes how you detect the bug, not whether it exists.

## Fixing it

The fix depends on whether users should be writing templates at all.

* **Input was never meant to be template code** (notes, document bodies, merge-tag e-mails): keep templates
  static and developer-owned, pass input as context **data**, and implement merge tags with a dedicated
  placeholder substitution, not the template engine (SSTI-01, 02, 05, REST-01 to REST-03, SOAP-01 to SOAP-03,
  SOAP-07, GQL-01, GQL-02, REST-VH-01, SOAP-VH-01, SOAP-VH-03, GQL-VH-01).
* **Template authoring is a product feature** (designers, analysts, support agents): use the engine's sandbox
  or a restricted configuration, give templates a **minimal context of plain data** (no service objects, no
  secrets), keep helpers narrow, and treat template authors as code authors (SSTI-03, 04, 06, 07, 08,
  REST-04, REST-05, REST-07, SOAP-04, SOAP-05, GQL-03, GQL-04, GQL-06, REST-VH-02, SOAP-VH-02, GQL-VH-02 to
  GQL-VH-04, and the template steps of REST-INS-01 to REST-INS-03, SOAP-INS-01 to SOAP-INS-03, GQL-INS-01,
  GQL-INS-02 and GQL-INS-04).

Input filtering (denylists of `__`, `import`, `class`) is **not** a fix. Expression languages have too many
equivalent spellings; SSTI-08 shows a denylist failing, and the firewalls and scanners of REST-VH-01,
REST-VH-02, SOAP-VH-01 to SOAP-VH-03, GQL-VH-01, GQL-VH-03 and GQL-VH-04 are got past by spellings, encodings
or parts of the request they do not read. Details per lab are in [remediation.md](remediation.md).
