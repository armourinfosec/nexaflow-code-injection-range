# Template engine comparison

The four engines in this range, as pinned in the workers: **Jinja2 3.1.6** (Python 3.12), **Django 5.2.19**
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
  modifying lists and dicts. In SSTI-08's secure build the sandbox refuses the first underscore attribute of
  the traversal, and the user sees only *The template could not be rendered.* Keep Jinja2 at 3.1.6 or later
  for the 2024–2025 sandbox fixes.
* **A sandbox limits calls, not reads.** A sandboxed template can still read and compare whatever it is given.
  REST-INS-02's file name patterns render in a `SandboxedEnvironment` with export settings that hold the signing
  key, and a pattern that is valid only when a comparison holds reads it one bit at a time. SOAP-INS-03's rate
  card descriptions do the same with the partner's key (a fault or `valid`).
* **A sandbox covers only what renders through it.** GQL-VH-04 renders the theme layout in a
  `SandboxedEnvironment`, but the layout's `snippet()` helper renders snippet bodies in a plain
  `Environment(autoescape=True)`, so a snippet reaches `__globals__` and `open`. GQL-INS-02 renders stored reply
  templates in a plain `Environment(autoescape=False)`.

### Django Templates

* **Deliberately limited.** No arithmetic, no arbitrary Python, no method arguments. Names that start with an
  underscore raise *"Variables and attributes may not begin with underscores"*. Methods marked
  `alters_data = True` are not called, nor are callables marked `do_not_call_in_templates`.
* **Still dangerous through the context.** Variables resolve through dictionary keys, attributes, list
  indexes and zero-argument methods, so anything reachable from a context object can be printed. SSTI-03
  reads `{{ org.integrations.erp.api_key }}`. Printing an object (`{{ org }}`, `{{ org.integrations }}`)
  shows its `str()`/`repr()`, which helps map the context. REST-04, SOAP-05 and GQL-04 read an ERP key
  through `org.settings.connectors`, SOAP-VH-02 through `org.connectors`, GQL-VH-02 compares a relay object's
  password, and REST-INS-01 and GQL-INS-02 read an OAuth client secret and an integration token from a portal
  and a helpdesk object.
* **Configuration used here.** Django is used without a project: `settings.configure(DEBUG=False,
  USE_I18N=False, USE_TZ=False, INSTALLED_APPS=[], DEFAULT_CHARSET="utf-8", TEMPLATES=[])` and a standalone
  `Engine(autoescape=True)` (the secure builds pass `libraries={}`, which is the default, so only their context
  differs). `string_if_invalid` stays `""`: a missing name prints nothing, which is what makes GQL-VH-02's
  empty-or-not answer a true/false oracle. The Django labs are SSTI-03, REST-04, SOAP-05, GQL-04, SOAP-VH-02,
  GQL-VH-02, REST-INS-01 and GQL-INS-02.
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
  which defeats the policy (SSTI-07's policy also lists the allowed tests and is strict, `setStrict(true)`). Nor
  does a policy generated from code stay narrow: REST-INS-03's letters allow every getter of the tenant classes,
  so the ledger connection's `getPassword()` is allowed with the rest, and GQL-INS-01's lint policy allows every
  `get*` and `is*` method of the dashboard tenant, `getShareSecret()` included; with `strict_variables` on, an
  undefined name in a branch that runs is an error, which makes `ok` a true/false oracle.
* **A sandbox restricts calls, not reads.** GQL-VH-03's sandbox allows no methods, properties or functions, but
  its tenant is an array, and array keys are not checked: `tenant.connectors.erp.credentials.api_key` prints.
* **Unsandboxed environments.** SSTI-02, REST-02, SOAP-02 and GQL-02 compile with `createTemplate()` on a plain
  `Environment`; SOAP-VH-03 does too, but swallows every error and answers the same way, so only the time a
  digest takes leaks.
* **Custom lexer delimiters.** REST-VH-01's `legacy` dialect replaces Twig's delimiters with `[[ ]]`, `[% %]` and
  `[# #]` (`setLexer(new Lexer(...))`) and rewrites `{a.b}` merge tags to `[[ a.b ]]`, so `{{` never has to
  appear in the request. It is the only lab with a custom Twig lexer.

### FreeMarker

* **Data model through an object wrapper.** The `DefaultObjectWrapper` exposes Java objects' public methods;
  the `SimpleObjectWrapper` exposes only maps, lists and scalars.
* **`?new`** instantiates any class implementing `TemplateModel`, subject to `new_builtin_class_resolver`.
  With `UNRESTRICTED_RESOLVER`, `freemarker.template.utility.ObjectConstructor` constructs arbitrary Java
  objects, and `freemarker.template.utility.Execute` runs programs. `SAFER_RESOLVER` blocks those utility
  classes; `ALLOWS_NOTHING_RESOLVER` blocks `?new` entirely.
* **`?api`** (`api_builtin_enabled`, off by default) exposes the underlying Java object's API, for example
  `${customer?api.getClass().getName()}`.
* **Output formats.** Every configuration in this range (`FreeMarkerSupport.baseConfiguration()`, both builds)
  sets the HTML output format, so interpolations are auto-escaped whatever the template's name.
* SSTI-06's vulnerable build sets `UNRESTRICTED_RESOLVER` and enables `?api` explicitly. The secure build uses
  `ALLOWS_NOTHING_RESOLVER`, disables `?api` and uses the `SimpleObjectWrapper`. The vulnerable builds of SSTI-05,
  REST-03 and SOAP-03 set no resolver at all and so run on FreeMarker 2.3's default, `UNRESTRICTED_RESOLVER`.
* **Per-template configurations.** SOAP-INS-01 prints countersigned layouts with `UNRESTRICTED_RESOLVER` and the
  `DefaultObjectWrapper`, and drafts with `SAFER_RESOLVER` and the `SimpleObjectWrapper` (`?api` off for both).
* **Square-bracket syntax.** GQL-VH-01's `SQUARE_BRACKET` layouts call
  `setInterpolationSyntax(SQUARE_BRACKET_INTERPOLATION_SYNTAX)` and `setTagSyntax(SQUARE_BRACKET_TAG_SYNTAX)`:
  `[= expr ]` and `[#if]` replace `${expr}` and `<#if>`, which the request rules were written for. The rest of its
  configuration is restricted (`SAFER_RESOLVER`, `?api` off, `SimpleObjectWrapper`).
* **A restricted configuration still reads its data.** SOAP-INS-02 and GQL-INS-04 render with `SAFER_RESOLVER`,
  `?api` off and the `SimpleObjectWrapper`, but their data holds a password and a delegate code, which
  `${notice.bridge.password}` prints and `?starts_with` tests.

## Expression environments (general code injection)

The Java labs use **spring-expression 6.2.1** and the PHP labs **symfony/expression-language 7.4.25**; the Node
labs use Node 22's own `vm` and `Function`, with no npm dependencies.

| Environment | Lab | What an expression can reach | Restricted alternative used in the secure build |
|---|---|---|---|
| Python `eval` with `{"__builtins__": {}}` | CI-01, SOAP-06 | Every class through `().__class__.__base__.__subclasses__()`, and from there real builtins | `ast.parse(mode="eval")` + allowlist interpreter |
| JavaScript `new Function` (Node 22, CommonJS) | CI-02 | The executor's globals: `process`, `process.mainModule.require`, `process.getBuiltinModule` | Tokenizer + Pratt parser + interpreter |
| PHP `eval` | CI-03, REST-06, GQL-05 | The whole language (`file_get_contents`, `phpversion()`, …) | Symfony ExpressionLanguage with scalar variables |
| Spring Expression Language, `StandardEvaluationContext` | CI-04, REST-08, GQL-07 | Type references `T(java.nio.file.Files)`, constructors `new java.util.Scanner(...)`, method calls on any reachable object | `SimpleEvaluationContext.forReadOnlyDataBinding()` |
| Node `vm.runInNewContext` | CI-05, REST-09, SOAP-08, GQL-08 | `process` is absent inside the context, but `log.constructor.constructor('return process')()` returns the host realm's `process` | Allowlisted statement interpreter (REST-09, SOAP-08, GQL-08: named and declarative transforms) |
| SpEL `StandardEvaluationContext` with a `TypeLocator` that allows only `Math`, `java.lang.Math` and `java.time.*` | REST-VH-03 | No other `T(...)` types, but methods on every value: `getClass()` leads to `java.lang.Class` and `java.lang.reflect.Method`, with names built from string literals | `SimpleEvaluationContext.forReadOnlyDataBinding()` |
| Node `vm.runInContext` in a null-prototype context without code generation, behind an NFKC keyword denylist (`constructor`, `process`, `require`, `import`, `eval`, `Function`), with host helpers behind Proxies that hide `constructor` and `prototype` | REST-VH-04 | `Object.getPrototypeOf(helpers.round)` is still the host's `Function.prototype`, and `['con'+'structor']` on it compiles code in the host realm, then reaches `process` | Script steps refused; declarative steps only |
| Python `eval` with empty builtins, behind a partner API | REST-INS-01 | As CI-01: every class, then a module that still has `open` | AST allowlist interpreter |
| PHP `eval` of stored formulas, run when a view is read | REST-INS-03 | As CI-03, from a column saved earlier (second order) | Symfony ExpressionLanguage, checked when saved and when evaluated |
| Node `vm` data-only context holding a secret, then `vm.runInNewContext` for signed scripts | REST-INS-04 | The rule cannot escape, but it can compare the signing key it was given (a true/false oracle); the signed script then reaches `process` as in CI-05 | Rules over value and record only; signed scripts parsed as automation statements |
| Python `eval` with empty builtins plus `min`/`max`/`round`/`abs`, behind keyword rules that do not normalise | SOAP-VH-04 | As CI-01: the parser normalises identifiers with NFKC, so `_＿class_＿` is `__class__` and the rules never see `__` | `DiscountFormula` AST allowlist interpreter |
| SpEL `SimpleEvaluationContext.forReadOnlyDataBinding()` over an object that exposes a secret, then FreeMarker with `UNRESTRICTED_RESOLVER` | SOAP-INS-01 | Only properties of the root object, but `office.countersignKey` is one of them: a true/false oracle | The office without the key; every layout `ALLOWS_NOTHING_RESOLVER` |
| FreeMarker notice data holding a password, then SpEL `StandardEvaluationContext` | SOAP-INS-02 | As CI-04, once the service account's password is known | Bridge data without the password; `SimpleEvaluationContext.forReadOnlyDataBinding()` and a `Boolean` result |
| Jinja2 `SandboxedEnvironment` holding a key, then Python `eval` of stored formulas | SOAP-INS-03 | As CI-01, from a rate card imported earlier (second order); the request policy never sees the formula | `ImmutableSandboxedEnvironment` without the key; `DiscountFormula` |
| Node `vm` template literal in a data-only context holding a secret, then `vm.runInNewContext` for verified triggers | SOAP-INS-04 | The description reads the webhook secret; the verified trigger reaches `process` as in CI-05 | Placeholders filled by lookup; triggers parsed as automation statements |
| Twig sandbox with getter methods allowed, then PHP `eval` of signed dashboards' formulas | GQL-INS-01 | As CI-03, from a dashboard imported with a valid signature (second order) | No methods and plain arrays; report expression language (Symfony ExpressionLanguage) |
| Node `vm` data-only guard holding a secret, then `vm.runInNewContext` for replayed signed events | GQL-INS-03 | The guard compares the inbound signing secret (a true/false oracle); the replayed transform reaches `process` | Guards in the rule language over event and record; transforms as automation statements |
| FreeMarker check holding a code, then SpEL `StandardEvaluationContext` for delegated accounts | GQL-INS-04 | As CI-04, once a delegation is granted with the leaked code | Delegation data without the code; `SimpleEvaluationContext.forReadOnlyDataBinding()` and a `Boolean` result |
