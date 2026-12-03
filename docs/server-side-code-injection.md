# Server-side code injection (beyond templates)

## Three different bugs

| Class | What the attacker controls | Interpreter | CWE | Labs |
|---|---|---|---|---|
| **Server-side template injection** | Part of a template | A template engine (Jinja2, Django, Twig, FreeMarker) | CWE-1336 | SSTI-01 to SSTI-08, REST-01 to REST-05, REST-07, SOAP-01 to SOAP-05, SOAP-07, GQL-01 to GQL-04, GQL-06, REST-VH-01, REST-VH-02, REST-INS-02, SOAP-VH-01 to SOAP-VH-03, SOAP-INS-01, GQL-VH-01 to GQL-VH-04, GQL-INS-02 (and the template steps of REST-INS-01, REST-INS-03, SOAP-INS-02, SOAP-INS-03, GQL-INS-01 and GQL-INS-04) |
| **Code / eval injection** | Part of an expression or program in the application's own language | The language runtime (`eval`, `new Function`, `vm`, SpEL) | CWE-94, CWE-95 (CWE-917 for expression languages) | CI-01 to CI-05, REST-06, REST-08, REST-09, SOAP-06, SOAP-08, GQL-05, GQL-07, GQL-08, REST-VH-03, REST-VH-04, REST-INS-01, REST-INS-03, REST-INS-04, SOAP-VH-04, SOAP-INS-02 to SOAP-INS-04, GQL-INS-01, GQL-INS-03, GQL-INS-04 (and the SpEL step of SOAP-INS-01) |
| **OS command injection** | Part of a shell command line | `/bin/sh`, `cmd.exe` | CWE-78 | Not in this range; see NexaOps OS Command Injection Range |

The distinction is **which interpreter parses the attacker's text**. In this range no objective needs an
operating-system command. Every lab is solved inside the template language or the host language (reading a
file through Python's `open`, PHP's `file_get_contents`, Java's `Files.readString`, Node's `fs`). A
template or code injection *can* lead to running OS commands, but that is an impact, not the bug, so
CWE-78 is not used here.

* **CWE-94: Improper Control of Generation of Code ('Code Injection').** The application builds or runs code
  that includes untrusted input. CI-05 (an automation scripting interface run in Node's `vm`) is the
  clearest example, and it is the primary CWE of every Node `vm` lab: CI-05, REST-09, SOAP-08, GQL-08, REST-VH-04,
  REST-INS-04, SOAP-INS-04 and GQL-INS-03. It is listed as related wherever the exploit goes on to run code in the
  host runtime (reading the node token): the `eval` and SpEL labs, the advanced template labs (SSTI-06 to
  SSTI-08, REST-07, SOAP-07, GQL-06, GQL-VH-04) and the Insane chains whose last step runs code. The basic and
  context template labs stop at evaluation or disclosure and do not list it.
* **CWE-95: Improper Neutralization of Directives in Dynamically Evaluated Code ('Eval Injection').** The
  specific case where input reaches an `eval`-like function: CI-01 (Python `eval`), CI-02 (JavaScript
  `new Function`) and CI-03 (PHP `eval`). The API labs follow the same split: Python `eval` in SOAP-06,
  SOAP-VH-04, REST-INS-01 and SOAP-INS-03; PHP `eval` in REST-06, GQL-05, REST-INS-03 and GQL-INS-01. The `vm`
  labs list it as related, because their scripts, guards and descriptions are strings handed to `vm` to compile.
* **CWE-917: Improper Neutralization of Special Elements used in an Expression Language Statement.** Every SpEL
  sink: CI-04, REST-08, GQL-07, REST-VH-03, SOAP-INS-02 and GQL-INS-04 have it as their primary CWE (with CWE-94,
  because `T(...)` and reflection reach Java's file API); SOAP-INS-01, whose first step is a SpEL condition,
  lists it as related.
* **CWE-200: Exposure of Sensitive Information.** Listed as related where a lab leaks data the page never shows:
  the context labs (the ERP integration key), the blind labs that extract the mail relay password (every blind
  lab except SSTI-05, which only measures time) and the Insane chains whose early steps disclose a secret.

## Why products evaluate user expressions

Business software is full of user-configurable logic: discount formulas, validation rules, calculated report
columns, approval routing conditions and automation scripts. The tempting implementation is to hand the text
to the language's evaluator:

```python
SAFE_GLOBALS = {"__builtins__": {}, "min": min, "max": max, "round": round, "abs": abs}
value = eval(formula, SAFE_GLOBALS, names)                                  # CI-01
```
```javascript
const check = new Function('value', 'record', 'matches', `"use strict"; return (${rule});`);  // CI-02
```
```php
$cell = eval('return ' . $expr . ';');                                     // CI-03
```
```java
parser.parseExpression(condition).getValue(new StandardEvaluationContext(request));   // CI-04
```
```javascript
vm.runInNewContext(script, { record, log, actions }, { timeout: 1000 });   // CI-05
```

Each of these gives the rule author the full power of the language.

## Sandboxes that are not sandboxes

* **Python `eval` with empty `__builtins__`.** Every object still knows its class, and every class can walk
  to `object.__subclasses__()`, which includes classes whose functions carry module globals (and so the real
  builtins). Removing names does not remove reachability. A keyword filter in front does not help either: the
  parser normalises identifiers with NFKC, so `_＿class_＿` is `__class__` (SOAP-VH-04).
* **JavaScript `new Function`.** The function body runs in the same realm as the application, with
  `process`, `require` through `process.mainModule`, and every global.
* **Node `vm`.** Node's documentation states that `vm` "is not a security mechanism". Any object passed into
  the context (a function such as `log`) carries its own realm's `constructor.constructor` (the host
  `Function`), which compiles code outside the context. vm2 was discontinued in 2023 after repeated escapes.
  Hardening the context (REST-VH-04: no prototype, no code generation from strings, a keyword denylist, host
  helpers behind proxies that hide their constructors) narrows the way out without closing it.
* **Read-only contexts still read.** A data-only `vm` context or a `SimpleEvaluationContext` evaluates only
  what it is given, and gives it away: the Insane labs' oracles read the integration's signing key (REST-INS-04),
  the webhook secret (SOAP-INS-04), the inbound signing secret (GQL-INS-03) and the office's countersign key
  (SOAP-INS-01) one comparison at a time.
* **SpEL `StandardEvaluationContext`.** Supports type references (`T(java.lang.Runtime)`), constructors and
  bean references by design. It is meant for trusted expressions.
* **PHP `eval`.** There is no restricted mode at all.

## What to do instead

1. **Do not evaluate code to implement configuration.** Prefer a fixed rule model: a form that produces
   structured data (field, operator, value), stored and interpreted by your code. The secure transforms of
   REST-09, SOAP-08 and GQL-08 are named and declarative (`pick`, `rename`, `map`, `set`), and REST-VH-04's
   secure import refuses script steps.
2. **If you need expressions, use a real expression language with no access to the runtime:**
   * Python: parse with `ast.parse(mode="eval")` and interpret an allowlisted subset yourself (CI-01, SOAP-06,
     SOAP-VH-04, REST-INS-01 and SOAP-INS-03 secure).
   * JavaScript: a small tokenizer and parser for the grammar you support (CI-02 and CI-05 secure; REST-INS-04,
     SOAP-INS-04 and GQL-INS-03 secure use the same rule and automation languages).
   * PHP: Symfony ExpressionLanguage with scalar variables only (it can call methods on objects you pass in)
     (CI-03, REST-06, GQL-05, REST-INS-03 and GQL-INS-01 secure).
   * Java: SpEL with `SimpleEvaluationContext.forReadOnlyDataBinding()` (no types, constructors or bean
     references), or a dedicated rules engine (CI-04, REST-08, GQL-07, REST-VH-03, SOAP-INS-02 and GQL-INS-04
     secure; SOAP-INS-01 keeps it and takes the key out of the object it evaluates against).
3. **Bound the evaluation:** length caps, node-count caps, time budgets, no unbounded exponentiation, and
   no user-supplied regular expressions (ReDoS).
4. **If real user scripting is a requirement,** isolate it outside the application process: a separate
   container, microVM or WebAssembly runtime with no credentials, no network and strict resource limits,
   which is how this range runs its vulnerable workers.

See [remediation.md](remediation.md) for each lab's secure implementation and
[execution-isolation.md](execution-isolation.md) for the containment used here.
