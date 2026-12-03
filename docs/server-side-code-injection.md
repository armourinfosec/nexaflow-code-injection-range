# Server-side code injection (beyond templates)

## Three different bugs

| Class | What the attacker controls | Interpreter | CWE | Labs |
|---|---|---|---|---|
| **Server-side template injection** | Part of a template | A template engine (Jinja2, Django, Twig, FreeMarker) | CWE-1336 | SSTI-01 to SSTI-08, REST-01 to REST-05, REST-07, SOAP-01 to SOAP-05, SOAP-07, GQL-01 to GQL-04, GQL-06, REST-VH-01, REST-VH-02, REST-INS-02 (and the first steps of REST-INS-01 and REST-INS-03) |
| **Code / eval injection** | Part of an expression or program in the application's own language | The language runtime (`eval`, `new Function`, `vm`, SpEL) | CWE-94, CWE-95 (CWE-917 for expression languages) | CI-01 to CI-05, REST-06, REST-08, REST-09, SOAP-06, SOAP-08, GQL-05, GQL-07, GQL-08, REST-VH-03, REST-VH-04, REST-INS-01, REST-INS-03, REST-INS-04 |
| **OS command injection** | Part of a shell command line | `/bin/sh`, `cmd.exe` | CWE-78 | Not in this range; see NexaOps OS Command Injection Range |

The distinction is **which interpreter parses the attacker's text**. In this range no objective needs an
operating-system command. Every lab is solved inside the template language or the host language (reading a
file through Python's `open`, PHP's `file_get_contents`, Java's `Files.readString`, Node's `fs`). A
template or code injection *can* lead to running OS commands, but that is an impact, not the bug, so
CWE-78 is not used here.

* **CWE-94: Improper Control of Generation of Code ('Code Injection').** The application builds or runs code
  that includes untrusted input. CI-05 (an automation scripting interface run in Node's `vm`) is the
  clearest example.
* **CWE-95: Improper Neutralization of Directives in Dynamically Evaluated Code ('Eval Injection').** The
  specific case where input reaches an `eval`-like function. CI-01 (Python `eval`), CI-02 (JavaScript
  `new Function`), CI-03 (PHP `eval`) and CI-04 (SpEL, also CWE-917 Expression Language Injection).

## Why products evaluate user expressions

Business software is full of user-configurable logic: discount formulas, validation rules, calculated report
columns, approval routing conditions and automation scripts. The tempting implementation is to hand the text
to the language's evaluator:

```python
discount = eval(formula, {"__builtins__": {}}, {"subtotal": subtotal})      # CI-01
```
```javascript
const ok = new Function('value', 'return (' + rule + ');')(value);         // CI-02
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
  builtins). Removing names does not remove reachability.
* **JavaScript `new Function`.** The function body runs in the same realm as the application, with
  `process`, `require` through `process.mainModule`, and every global.
* **Node `vm`.** Node's documentation states that `vm` "is not a security mechanism". Any object passed into
  the context (a function such as `log`) carries its own realm's `constructor.constructor` (the host
  `Function`), which compiles code outside the context. vm2 was discontinued in 2023 after repeated escapes.
* **SpEL `StandardEvaluationContext`.** Supports type references (`T(java.lang.Runtime)`), constructors and
  bean references by design. It is meant for trusted expressions.
* **PHP `eval`.** There is no restricted mode at all.

## What to do instead

1. **Do not evaluate code to implement configuration.** Prefer a fixed rule model: a form that produces
   structured data (field, operator, value), stored and interpreted by your code.
2. **If you need expressions, use a real expression language with no access to the runtime:**
   * Python: parse with `ast.parse(mode="eval")` and interpret an allowlisted subset yourself (CI-01 secure).
   * JavaScript: a small tokenizer and parser for the grammar you support (CI-02 and CI-05 secure).
   * PHP: Symfony ExpressionLanguage with scalar variables only (it can call methods on objects you pass in).
   * Java: SpEL with `SimpleEvaluationContext.forReadOnlyDataBinding()` (no types, constructors or bean
     references), or a dedicated rules engine.
3. **Bound the evaluation:** length caps, node-count caps, time budgets, no unbounded exponentiation, and
   no user-supplied regular expressions (ReDoS).
4. **If real user scripting is a requirement,** isolate it outside the application process: a separate
   container, microVM or WebAssembly runtime with no credentials, no network and strict resource limits,
   which is how this range runs its vulnerable workers.

See [remediation.md](remediation.md) for each lab's secure implementation and
[execution-isolation.md](execution-isolation.md) for the containment used here.
