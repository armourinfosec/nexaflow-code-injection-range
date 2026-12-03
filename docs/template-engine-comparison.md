# Template engine comparison

The four engines in this range, as pinned in the workers: **Jinja2 3.1.6** (Python 3.12), **Django 5.2**
templates (Python 3.12), **Twig 3.31.1** (PHP 8.3) and **FreeMarker 2.3.34** (Java 21). Every probe result
below was produced by the range's own workers and is covered by their regression tests.

## Syntax at a glance

| | Jinja2 | Django Templates | Twig | FreeMarker |
|---|---|---|---|---|
| Output | `{{ expr }}` | `{{ var\|filter }}` | `{{ expr }}` | `${expr}` |
| Statements | `{% if %}`, `{% for %}`, `{% set %}` | `{% if %}`, `{% for %}`, `{% with %}` | `{% if %}`, `{% for %}`, `{% set %}` | `<#if>`, `<#list>`, `<#assign>` |
| Comments | `{# #}` | `{# #}`, `{% comment %}` | `{# #}` | `<#-- -->` |
| Arithmetic in expressions | yes | **no** | yes | yes |
| Method calls with arguments | yes | **no** (zero-argument calls only) | yes (objects), plus functions and filters | yes (with the default object wrapper) |
| String concatenation | `~` or `+` | `\|add:` filter | `~` | `+` |
| Access to the host language | through Python object attributes | none by design | through registered functions, filters and objects | through Java objects, `?new`, `?api` |

## Probe results

| Probe | Jinja2 | Django | Twig | FreeMarker |
|---|---|---|---|---|
| `{{7*7}}` | `49` | Error: *Could not parse the remainder: '\*7' from '7\*7'* | `49` | printed literally (not FreeMarker syntax) |
| `{{7*'7'}}` | `7777777` (Python string repetition) | parse error | `49` (numeric string coerced) | literal |
| `${7*7}` | literal | literal | literal | `49` |
| `${7*'7'}` | literal | literal | literal | Error: *Expecting: number* |
| `{{ 7\|add:7 }}` | Error: *expected token 'end of print statement', got ':'* | `14` | Error: *Unknown "add" filter* | literal |
| Version disclosure | – | – | `{{ constant('Twig\\Environment::VERSION') }}` → `3.31.1` | `${.version}` → `2.3.34` |

A practical decision tree:

1. `${7*7}` → `49`: FreeMarker (or another `${}` engine such as Velocity or Thymeleaf inline; confirm with
   `${.version}` or `<#if 1==1>x</#if>`).
2. `{{7*7}}` → `49`: Jinja2 or Twig. Then `{{7*'7'}}`: `7777777` means Jinja2, `49` means Twig.
3. `{{7*7}}` raises a parse error but `{{ 7|add:7 }}` → `14`: Django Templates.
4. Error messages often settle it: *"Unknown "add" filter"* is Twig's wording, *"Could not parse the
   remainder"* is Django's, *"Expecting: number"* is FreeMarker's.

## What templates can reach

### Jinja2

* **Context and globals.** Variables passed to `render()` plus globals (`range`, `dict`, `lipsum`, `cycler`,
  `joiner`, `namespace`). `env.globals.clear()` removes the globals but not the objects reachable from any
  literal.
* **Attribute lookup.** `a.b` tries `getattr` then `getitem`; `a['b']` the reverse; `|attr('b')` is
  `getattr` only. String literals process Python escapes, so `'\x5f\x5fclass\x5f\x5f'` *is*
  `'__class__'`. That is why a text denylist cannot stop SSTI-08.
* **From literal to builtins.**
  `()|attr('__class__')|attr('__base__')|attr('__subclasses__')()` lists every class, including
  `warnings.catch_warnings`, whose `__init__.__globals__['__builtins__']` holds `open`.
* **Sandbox.** `SandboxedEnvironment` refuses attributes that start with `_`, unsafe internals and unsafe
  callables, intercepts `str.format`, and caps `range`. `ImmutableSandboxedEnvironment` also forbids
  modifying lists and dicts. In SSTI-08's secure build the traversal ends with
  *"'jinja2.runtime.Undefined object' has no attribute '\_\_subclasses\_\_'"*. Keep Jinja2 at 3.1.6 or later
  for the 2024–2025 sandbox fixes.
* **A sandbox limits calls, not reads.** A sandboxed template can still read and compare whatever it is given.
  REST-INS-02's file name patterns render in a `SandboxedEnvironment` with export settings that hold the signing
  key, and a pattern that is valid only when a comparison holds reads it one bit at a time.

### Django Templates

* **Deliberately limited.** No arithmetic, no arbitrary Python, no method arguments. Names that start with an
  underscore raise *"Variables and attributes may not begin with underscores"*. Methods marked
  `alters_data = True` are not called, nor are callables marked `do_not_call_in_templates`.
* **Still dangerous through the context.** Variables resolve through dictionary keys, attributes, list
  indexes and zero-argument methods, so anything reachable from a context object can be printed. SSTI-03
  reads `{{ org.integrations.erp.api_key }}`. Printing an object (`{{ org }}`, `{{ org.integrations }}`)
  shows its `str()`/`repr()`, which helps map the context.
* **Remediation:** pass a flattened view model of display strings; never ORM entities, settings or service
  objects.

### Twig

* **Context, functions, filters, tests and globals** (`_self`, `_context`, `_charset`). Objects in the
  context expose public methods and properties.
* **Callable strings.** In Twig 3.31.1, `map`, `filter`, `sort` and `reduce` still accept PHP callable strings
  outside the sandbox. This has been deprecated since 3.15 and raises only a silent notice. On SSTI-02's
  vulnerable build `{{ ['/srv/worker/secrets/node-token']|map('file_get_contents')|join }}` reads a file. The
  callable receives `(value, key)`, so one-argument functions such as `strtoupper` fail.
* **Sandbox.** `SandboxExtension` with a `SecurityPolicy` lists the allowed tags, filters, functions, methods
  and properties. Inside it `map` is refused (*Filter "map" is not allowed*). The sandbox does not inspect
  what an allowed function does internally: SSTI-07's `fn(name, ...args)` helper calls any PHP function,
  which defeats the policy. Nor does a policy generated from code stay narrow: REST-INS-03's letters allow every
  getter of the tenant classes, so the ledger connection's `getPassword()` is allowed with the rest.

### FreeMarker

* **Data model through an object wrapper.** The `DefaultObjectWrapper` exposes Java objects' public methods;
  the `SimpleObjectWrapper` exposes only maps, lists and scalars.
* **`?new`** instantiates any class implementing `TemplateModel`, subject to `new_builtin_class_resolver`.
  With `UNRESTRICTED_RESOLVER`, `freemarker.template.utility.ObjectConstructor` constructs arbitrary Java
  objects, and `freemarker.template.utility.Execute` runs programs. `SAFER_RESOLVER` blocks those utility
  classes; `ALLOWS_NOTHING_RESOLVER` blocks `?new` entirely.
* **`?api`** (`api_builtin_enabled`, off by default) exposes the underlying Java object's API, for example
  `${customer?api.getClass().getName()}`.
* **Output formats.** `.ftlh` templates use the HTML output format and auto-escape interpolations.
* SSTI-06's vulnerable build sets `UNRESTRICTED_RESOLVER` and enables `?api` explicitly. The secure build uses
  `ALLOWS_NOTHING_RESOLVER`, disables `?api`, uses the `SimpleObjectWrapper` and the HTML output format.

## Expression environments (general code injection)

| Environment | Lab | What an expression can reach | Restricted alternative used in the secure build |
|---|---|---|---|
| Python `eval` with `{"__builtins__": {}}` | CI-01 | Every class through `().__class__.__base__.__subclasses__()`, and from there real builtins | `ast.parse(mode="eval")` + allowlist interpreter |
| JavaScript `new Function` (Node 22, CommonJS) | CI-02 | The executor's globals: `process`, `process.mainModule.require`, `process.getBuiltinModule` | Tokenizer + Pratt parser + interpreter |
| PHP `eval` | CI-03 | The whole language (`file_get_contents`, `phpversion()`, …) | Symfony ExpressionLanguage with scalar variables |
| Spring Expression Language, `StandardEvaluationContext` | CI-04 | Type references `T(java.nio.file.Files)`, constructors `new java.util.Scanner(...)`, bean references | `SimpleEvaluationContext.forReadOnlyDataBinding()` |
| Node `vm.runInNewContext` | CI-05 | `process` is absent inside the context, but `log.constructor.constructor('return process')()` returns the host realm's `process` | Allowlisted statement interpreter |
| SpEL `StandardEvaluationContext` with a `TypeLocator` that allows only `Math` and `java.time` | REST-VH-03 | No other `T(...)` types, but methods on every value: `getClass()` leads to `java.lang.Class` and `java.lang.reflect.Method`, with names built from string literals | `SimpleEvaluationContext.forReadOnlyDataBinding()` |
| Node `vm.runInContext` in a null-prototype context without code generation, with host helpers bound in | REST-VH-04 | A bound host function's prototype chain leads back to the host realm, and from there to `process` | Script steps refused; declarative steps only |
| Python `eval` with empty builtins, behind a partner API | REST-INS-01 | As CI-01: every class, then a module that still has `open` | AST allowlist interpreter |
| PHP `eval` of stored formulas, run when a view is read | REST-INS-03 | As CI-03, from a column saved earlier (second order) | Symfony ExpressionLanguage, checked when saved and when evaluated |
| Node `vm` data-only context holding a secret, then `vm.runInNewContext` for signed scripts | REST-INS-04 | The rule cannot escape, but it can compare the signing key it was given (a true/false oracle); the signed script then reaches `process` as in CI-05 | Rules over value and record only; signed scripts parsed as automation statements |
