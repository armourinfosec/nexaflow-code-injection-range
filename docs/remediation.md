# Remediation

Every lab ships a **secure implementation** next to the vulnerable one. The Academy's *Run against the
patched build* switches the lab's worker to it, so you can replay your payload and watch it fail while the
feature keeps working. None of the secure implementations rely on input filtering as their main defence.

## General rules

1. **Templates are code. Keep user input out of template source.** Render static, version-controlled
   templates and pass user input as context **data**. Autoescaping protects output; it does nothing against
   input that is parsed as template code.
2. **Do not build merge-tag features on a full template engine.** Substitute a fixed set of placeholders
   yourself, then encode each value for its output context (HTML body, plain-text subject, attribute).
3. **If users must author templates, restrict the engine *and* the data:**
   * use the engine's sandbox or restricted configuration (Jinja2 `ImmutableSandboxedEnvironment`, Twig
     `SandboxExtension` with a minimal `SecurityPolicy`, FreeMarker `ALLOWS_NOTHING_RESOLVER` with `?api`
     disabled and a data-only object wrapper);
   * give templates a **view model**: plain dictionaries, lists and strings with only the fields the template
     should display, never service objects, ORM entities, configuration or secrets;
   * expose only narrow, fixed-purpose helpers (`money()`, `format_date()`), never generic dispatch
     (`fn(name, ...)`, `call_user_func`, reflection);
   * bound rendering: time, output size and input size.
4. **Do not evaluate user expressions with the language's own evaluator.** Use a fixed rule model, or a real
   expression language with no access to the runtime: an AST allowlist interpreter, a hand-written parser,
   Symfony ExpressionLanguage over scalars, or SpEL with `SimpleEvaluationContext`.
5. **Treat "sandboxes" with suspicion.** Python `eval` with empty builtins, `new Function`, Node `vm` and
   `vm2` are not security boundaries. If arbitrary user code is a genuine requirement, run it out of process
   in a dedicated, credential-less, network-less, resource-limited container or VM. This range does exactly
   that for its vulnerable workers.
6. **Denylists are not a fix.** Expression languages offer many spellings for the same thing (`|attr()`,
   `\x5f` escapes, string concatenation, subclasses). SSTI-08 shows a denylist failing.
7. **Least privilege and isolation as defence in depth:** an unprivileged user, a read-only filesystem, no
   egress, no secrets in the rendering process, resource limits.

## Per lab

| Lab | Vulnerable | Secure | Principle |
|---|---|---|---|
| SSTI-01 Invoice notes (Jinja2) | Note spliced into the layout source, then `Environment.from_string()` | Static `invoice.html` from a `FileSystemLoader`; the note is a variable; `select_autoescape`, `StrictUndefined` | Static templates, safe variable substitution |
| SSTI-02 Email preview (Twig) | Merge tags rewritten to Twig syntax; whole body passed to `createTemplate()` | `MergeTagRenderer`: allowlisted `{path}` tokens only, values encoded per context; a fixed layout renders the result | No template compilation of user input; context-aware encoding |
| SSTI-03 Report layouts (Django) | Context holds the organisation object, whose ERP integration carries an API key | Same authoring feature; the context is a dictionary of display strings only | Minimal view model; secrets never reachable from templates |
| SSTI-04 Notifications, blind (Jinja2) | Unsandboxed `Environment`; the tenant object includes mail-relay credentials | `ImmutableSandboxedEnvironment`; plain-dict context without relay settings | Sandboxed authoring; secrets owned by the mailer, not the template |
| SSTI-05 Document export, blind (FreeMarker) | Document body spliced into the layout source | Fixed `.ftlh` layout; the body is data after strict merge-field substitution and encoding | Static templates; output suppression is not a mitigation |
| SSTI-06 Contract layouts (FreeMarker) | `UNRESTRICTED_RESOLVER`, `?api` enabled, `DefaultObjectWrapper` | `ALLOWS_NOTHING_RESOLVER`, `?api` disabled, `SimpleObjectWrapper` over maps, lists and scalars, HTML output format | Restricted template environment |
| SSTI-07 Campaign emails (Twig sandbox) | Global sandbox, but the allowed `fn()` helper calls any PHP function | Same sandbox without `fn`; fixed helpers `money()` and `format_date()`; array context | A sandbox is only as strong as what it exposes |
| SSTI-08 Support macros (Jinja2) | Input denylist plus cleared globals on an unsandboxed `Environment` | `ImmutableSandboxedEnvironment`, plain-dict context, time and size limits, no denylist | Appropriate sandboxing instead of filtering |
| CI-01 Discount rules (Python) | `eval(formula, {"__builtins__": {}, ...})` | `SafeFormula`: `ast.parse(mode="eval")` interpreted by an allowlist walker (names, arithmetic, comparisons, boolean logic, conditional, `min`/`max`/`round`/`abs`), length and node caps, no `**` | Safe expression parser; no dynamic evaluation |
| CI-02 Form validation (JavaScript) | `new Function('value', 'record', 'matches', 'return (' + rule + ')')` | Tokenizer + Pratt parser + interpreter for an allowlisted grammar; named regex catalogue only | Safe expression parser |
| CI-03 Calculated columns (PHP) | `{field}` replaced with `var_export()` values, then `eval('return …;')` | Symfony ExpressionLanguage: `lint()` with allowed names, scalar variables only, `round`/`min`/`max`/`abs` only | Purpose-built expression language over scalars |
| CI-04 Approval routing (SpEL) | `StandardEvaluationContext` over the request | `SimpleEvaluationContext.forReadOnlyDataBinding()`, `Boolean` result type, length cap | Restricted evaluation context |
| CI-05 Automation scripts (Node `vm`) | `vm.runInNewContext(script, {record, log, actions})` | Statement interpreter for an allowlisted subset (`log`, `actions.tag/notify/set`, `if` over record fields and literals); no JavaScript is executed | Allowlisted business actions; isolate real scripting out of process |

The exact source of both implementations, the source-to-sink flow and the root cause are on each lab's page
in the Academy (**Vulnerable and secure implementation (source)**) and in `labs/<lab-id>/lab-manifest.yaml`.
