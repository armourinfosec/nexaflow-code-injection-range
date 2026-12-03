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
| REST-01 Quote notes (Jinja2) | Customer `notes[].text` spliced into the quote layout, then `from_string()` | Static `quote.html` from a `FileSystemLoader`; notes are a list the template loops over, autoescaped | A JSON schema checks types, not template safety: pass input as data |
| REST-02 Partner messages (Twig) | The legacy XML format compiles the body with `createTemplate()`; JSON and form use the merge-tag renderer | `MergeTagRenderer` for every format | One safe code path after parsing, whatever the content type |
| REST-03 Statement API v1 (FreeMarker) | The v1 `footer` spliced into the statement layout source | Layout parsed unchanged; footer is the variable `${footer}`, escaped; `ALLOWS_NOTHING_RESOLVER`, `SimpleObjectWrapper` | Retired API versions are attack surface: switch them off or keep them reviewed |
| REST-04 Report fields (Django) | Header rendered with the organisation object, whose connectors hold credentials; only `?fields=header_html` returns it | Flat view model of display strings | Optional response fields are part of the API; minimal view models |
| REST-05 Batch checks, blind (Jinja2) | Unsandboxed `Environment` with the relay credentials; the batch endpoint bypasses the per-request limit | `ImmutableSandboxedEnvironment`, plain-dict context without relay settings | Keep secrets out of templates; rate-limit operations inside batches |
| REST-06 Ledger cursor (PHP) | Unsigned base64url cursor carries column formulas, run with `eval()` | Symfony ExpressionLanguage over scalars (fields and `round`/`min`/`max`/`abs`) | Keep or sign client-held state; never `eval()` formulas |
| REST-07 Receipt drafts (Jinja2) | `X-HTTP-Method-Override: PATCH` reaches a draft preview rendered by an unsandboxed `Environment` (globals cleared) | `ImmutableSandboxedEnvironment` over plain data | Review overridden methods like direct ones; sandbox user-authored templates |
| REST-08 Internal rules (SpEL) | Undocumented endpoint evaluates with `StandardEvaluationContext` | `SimpleEvaluationContext.forReadOnlyDataBinding()`, `Boolean` result, length cap | Undocumented is not unreachable; restricted evaluation context |
| REST-09 Webhook transforms (Node `vm`) | A `transform` object of type `script` runs in `vm.runInNewContext` | Named transforms and declarative `pick`/`rename` objects only; no JavaScript runs | Validate against the documented schema; declarative transforms instead of code |
| SOAP-01 Letter closing (Jinja2) | The `closing` element of the WSDL-only `RenderLetter` spliced into the letterhead layout, then `from_string()` | Fixed `letter.html` from a `FileSystemLoader` (`StrictUndefined`); the closing is context data, autoescaped | Template source only from files; document or remove every operation a WSDL exposes |
| SOAP-02 Email preview action (Twig) | `SOAPAction` `PreviewEmail` (compatibility operation) compiles the message with `createTemplate()`; `PreviewTemplate` uses the merge-tag renderer | `MergeTagRenderer` for both operations | Dispatch on the operation explicitly; retire or reroute compatibility operations |
| SOAP-03 Statement remark, SOAP 1.2 (FreeMarker) | `remark` of the 1.2-only `RenderStatement` spliced into the statement layout source | Layout parsed unchanged; remark is `${remark}`, escaped; `ALLOWS_NOTHING_RESOLVER`, `SimpleObjectWrapper` | Every binding of a service is attack surface; pass input as data |
| SOAP-04 Template validation faults, blind (Jinja2) | Unsandboxed `Environment` with the tenant settings, which hold the relay credentials; a fault or `valid` is the only output | `ImmutableSandboxedEnvironment`, plain-dict tenant without relay settings | Keep secrets out of templates; any observable difference is an output channel |
| SOAP-05 Report header namespace (Django) | `lay:headerTemplate` (imported 2019 layout schema) rendered with the organisation object, whose connectors hold credentials | Flat view model of display strings | Imported schemas are request surface; minimal view models |
| SOAP-06 Rating formula, character references (Python `eval`) | A raw-body keyword policy, then `eval()` with empty builtins on the parsed formula (`&#95;` is `_` after parsing) | `ast` interpreter over numbers, the quote's names, arithmetic, comparisons and `min`/`max`/`round`/`abs` | Filter the decoded value, not the raw bytes; never `eval()` formulas |
| SOAP-07 Clause signatory, WS-Security (FreeMarker) | The UsernameToken `Username` spliced into the clause layout source; `UNRESTRICTED_RESOLVER`, `?api` on | Fixed layout, signatory as data; `ALLOWS_NOTHING_RESOLVER`, `?api` off, `SimpleObjectWrapper` | Security-header fields are user input; take display names from the account |
| SOAP-08 Transform script steps (Node `vm`) | A legacy `<step kind="script">` runs its `source` in `vm.runInNewContext` | Declarative `map`/`set`/`pick` steps only; no JavaScript runs | Remove legacy schema values; declarative transforms instead of code |
| GQL-01 Deprecated title argument (Jinja2) | `reportPreview(titleTemplate:)`, deprecated and hidden from default introspection, spliced into the report layout, then `from_string()` | Fixed `report_preview.html` from a `FileSystemLoader` (`StrictUndefined`); the title is context data, autoescaped | An argument the server accepts must be safe, or removed; deprecation is not removal |
| GQL-02 Template preview behind an interface (Twig) | `EmailTemplate.preview(body:)`, reached with an inline fragment on `Node`; merge tags rewritten to Twig and compiled with `createTemplate()` | `MergeTagRenderer`: documented tags replaced, everything else literal text | Interfaces and fragments hide fields from a quick look, not from clients |
| GQL-03 Deliverability checks with aliases, blind (Jinja2) | Unsandboxed `Environment` with the tenant settings, which hold the relay credentials; the per-request limit does not count aliased fields | `ImmutableSandboxedEnvironment`, plain-dict tenant without relay settings | Keep secrets out of templates; limit GraphQL by the work a request asks for (fields, aliases, cost) |
| GQL-04 Partner header, introspection off (Django) | `reportHeader(headerTemplate:)` on `/graphql/partner`, found through validation suggestions, rendered with the organisation object, whose connectors hold credentials | Flat view model of display strings | Every field of a schema is public; disabling introspection is not access control; minimal view models |
| GQL-05 Column formulas in an input object (PHP) | `ColumnInput.formula` with `{field}` replaced by `var_export()` values, then `eval('return …;')` | Symfony ExpressionLanguage over scalars (fields and `round`/`min`/`max`/`abs`) | Never `eval()` formulas, however they are delivered |
| GQL-06 Nested document layout (FreeMarker) | `CustomerDocument.preview(layout:)`, three levels down the query; `UNRESTRICTED_RESOLVER`, `?api` on, `DefaultObjectWrapper` | `ALLOWS_NOTHING_RESOLVER`, `?api` off, `SimpleObjectWrapper` | Arguments on nested fields are entry points like root arguments; restricted template environment |
| GQL-07 Route simulation mutation (SpEL) | `simulateRoute(input: {condition})` evaluated with `StandardEvaluationContext`; the raw value is returned | `SimpleEvaluationContext.forReadOnlyDataBinding()`, `Boolean` result, length cap | Review mutations like queries; restricted evaluation context |
| GQL-08 Transform scalar (Node `vm`) | The custom scalar `Transform` accepts any object; a `{script}` object runs in `vm.runInNewContext` | Names and declarative `pick`/`rename` objects only; script objects refused | Give custom scalars a strict shape; declarative transforms instead of code |
| REST-VH-01 Partner messages v3, dialect header (Twig) | Behind the API firewall, the `legacy` dialect (`X-Template-Dialect` or the v1 route) rewrites `[[ … ]]` to Twig and compiles it with `createTemplate()` | Both dialects replace the documented merge tags by value; everything else stays literal text | A firewall is not a fix; never compile partner text, in any dialect |
| REST-VH-02 Notification dry-run, status only (Jinja2) | A merge patch rendered with `jinja2.Environment()` and a tenant object holding the mail relay credentials; 204 or 422 is the only answer | `ImmutableSandboxedEnvironment`, the tenant as a plain dictionary without relay settings | Hiding the output hides nothing; keep credentials out of template contexts |
| REST-VH-03 Routing rules v3, type allowlist (SpEL) | `StandardEvaluationContext` behind a firewall, with a type locator that allows only `Math` and `java.time`; methods on values are unrestricted, so `getClass()` reaches reflection with names built at run time | `SimpleEvaluationContext.forReadOnlyDataBinding()`, `Boolean` results | Restrict the evaluation context, not the spellings of the input |
| REST-VH-04 Automation import (Node `vm`) | Script steps of an imported export run in a hardened `vm` context, which still holds a host-realm helper | Script steps refused on import and on dry run; declarative steps only | Do not run JavaScript from import files; `vm` is not a boundary, however hardened |
| REST-INS-01 Partner pricing, chain (Django, Python `eval`) | The portal's welcome message gets the live OAuth client (secret included); the partner quote simulation runs `eval()` with empty builtins | Plain values in the welcome message; formulas interpreted by an AST allowlist | Plain view models; never `eval()` partner formulas |
| REST-INS-02 Signed exports, chain (Jinja2) | File name patterns render in a sandbox that is given the export signing key (200/422 oracle); signed templates render in a plain `Environment` | Patterns get the export format only; every template renders in `ImmutableSandboxedEnvironment` | Keep secrets out of every context, sandboxed or not; a signature proves origin, not safety |
| REST-INS-03 Ledger columns, chain (Twig, PHP `eval`) | A Twig sandbox policy built from every getter of the tenant classes (the service password included); saved column formulas run with `eval()` when the view is read | No methods in the letter policy, plain arrays; Symfony ExpressionLanguage when a formula is saved and evaluated | Write sandbox policies as explicit allowlists; never `eval()` stored formulas |
| REST-INS-04 Signed automations, chain (Node `vm`) | Field rules run in a data-only `vm` context that also holds the integration's signing key (true/false oracle); signed scripts run in `vm.runInNewContext` with host helpers | Rules parsed into allow-listed operations over the value and record; signed scripts parsed as automation statements, no JavaScript runs | Give evaluations only the data they are about; a signature proves origin, not safety |

The exact source of both implementations, the source-to-sink flow and the root cause are on each lab's page
in the Academy (**Vulnerable and secure implementation (source)**) and in `labs/<lab-id>/lab-manifest.yaml`.
