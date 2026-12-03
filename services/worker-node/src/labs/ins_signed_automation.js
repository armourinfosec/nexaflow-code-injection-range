'use strict';
/**
 * Intake form integrations and signed partner automations (api-rest-ins-signed-automation).
 *
 * * Field rules: a form field's validation rule (`value.length === 22 && value.startsWith('GB')`) can be
 *   tested against a sample value before it is saved; the answer is whether the value would be accepted.
 *   Rules see `value`, `record` (the other fields) and `form`, the form with its integration settings.
 * * Signed automations: the intake form integration publishes automations for its events; each is signed with
 *   the integration's automation signing key (HMAC-SHA256 of the script, hex). Signed automations are trusted
 *   and run with the automation helpers:
 *
 *     log(`Payment of ${record.amount} ${record.currency} received for ${record.invoice_number}`);
 *     actions.tag('partner-paid');
 *     if (record.amount >= 10000) actions.notify('cfo', 'large-payment');
 *
 * The signing key is this service's own, issued for the current reset.
 */
const vm = require('node:vm');
const { UserError } = require('../errors');
const { collector, messageOf, plainRecord, toJson } = require('./common');
const { RecordStore, derive, same, sign } = require('./chain');
const { parseRule, evaluate } = require('../safe/rule_language');
const { parseScript, runScript } = require('../safe/automation_language');

const LAB_ID = 'api-rest-ins-signed-automation';
const OPERATIONS = {
  'form.rule_test': { vulnerable: 'vulnerableRuleTest', secure: 'secureRuleTest', budgetMs: 3000 },
  'signed_automation.import': { vulnerable: 'importSigned', secure: 'importSigned', budgetMs: 3000 },
  'signed_automation.list': { vulnerable: 'listSigned', secure: 'listSigned', budgetMs: 3000 },
  'signed_automation.dry_run': { vulnerable: 'vulnerableDryRun', secure: 'secureDryRun', budgetMs: 5000 },
};
const EVENTS = ['invoice.paid', 'invoice.overdue', 'purchase_request.approved'];
const MAX_RULE = 500;
const MAX_SCRIPT = 8000;
const ID = /^sig_[0-9a-f]{8}$/;
const SIGNATURE = /^[0-9a-f]{64}$/;
const INTEGRATION = { name: 'Intake forms', automations: 'signed', events: ['form.submitted'] };
const PATTERNS = {
  IBAN: '^[A-Z]{2}\\d{2}[A-Z0-9]{11,30}$',
  EMAIL: '^[^\\s@]+@[^\\s@]+\\.[^\\s@]+$',
  POSTCODE_UK: '^[A-Z]{1,2}\\d[A-Z\\d]? ?\\d[A-Z]{2}$',
  PHONE_E164: '^\\+[1-9]\\d{6,14}$',
  PO_NUMBER: '^PO-\\d{4}-\\d{4,6}$',
};

const signingKey = (worker) => derive(worker.stateDir, 'automation-signing-key:intake-forms', 20);
const store = (worker) => new RecordStore(worker.stateDir, 'signed-automations', 'sig_');
const text = (v, max = 500) => (v === undefined || v === null ? '' : String(v)).slice(0, max);

function ruleInputs(params) {
  const rule = typeof params.rule === 'string' ? params.rule.trim() : '';
  if (!rule) throw new UserError('Enter a validation rule.');
  if (rule.length > MAX_RULE) throw new UserError(`The rule is too long (${MAX_RULE} characters at most).`);
  const form = params.form && typeof params.form === 'object' ? params.form : {};
  return {
    rule,
    value: text(params.value, 2000),
    record: plainRecord(params.record),
    form: { id: Number(form.id) || 0, key: text(form.key, 64), name: text(form.name, 120) },
  };
}

// ------------------------------------------------------------------ signed automations (both builds)
function importSigned(params, context, worker) {
  const name = text(params.name, 120).trim();
  const event = text(params.event, 64);
  const script = typeof params.script === 'string' ? params.script.replace(/\r\n/g, '\n') : '';
  const signature = text(params.signature, 64).trim().toLowerCase();
  if (!name || !EVENTS.includes(event) || !script.trim() || script.length > MAX_SCRIPT) {
    throw new UserError('A partner automation needs a name, an event and its script.');
  }
  if (!SIGNATURE.test(signature) || !same(signature, sign(signingKey(worker), script))) {
    throw new UserError('The signature does not match this automation: it was not published by a connected integration.');
  }
  const record = store(worker).add({
    name, event, script, imported_by: text(params.imported_by, 120),
    imported_at: new Date().toISOString().replace(/\.\d+Z$/, 'Z'),
  });
  return { id: record.id, name, event, signed: true };
}

function listSigned(params, context, worker) {
  return {
    automations: store(worker).all().map((a) => ({
      id: a.id, name: a.name, event: a.event, imported_by: a.imported_by, imported_at: a.imported_at,
    })),
  };
}

function automationOf(params, worker) {
  const id = text(params.id, 40);
  const automation = ID.test(id) ? store(worker).get(id) : null;
  if (!automation) throw new UserError('Unknown automation.');
  const event = text(params.event, 64) || automation.event;
  if (!EVENTS.includes(event)) throw new UserError('Unknown event.');
  const payloads = params.payloads && typeof params.payloads === 'object' ? params.payloads : {};
  return { automation, event, record: plainRecord(payloads[event]) };
}

function dryRunResult(automation, event, run, value) {
  return {
    id: automation.id, name: automation.name, event, dry_run: true, signed: true,
    log: run.log, actions: run.actions, result: toJson(value),
  };
}

// @region vulnerable
function vulnerableRuleTest(params, context, worker) {
  const { rule, value, record, form } = ruleInputs(params);
  // A data-only context: no prototype, no code generation, every value cloned inside it. Rules can read the
  // form, including its integration settings, and nothing else.
  const sandbox = vm.createContext(Object.create(null), { codeGeneration: { strings: false, wasm: false } });
  const setup = vm.runInContext(`(json, patterns) => {
    const data = JSON.parse(json);
    const compiled = {};
    for (const [name, source] of Object.entries(JSON.parse(patterns))) compiled[name] = new RegExp(source, 'i');
    data.matches = (v, name) => Object.prototype.hasOwnProperty.call(compiled, name) && compiled[name].test(String(v));
    return data;
  }`, sandbox);
  const scope = setup(JSON.stringify({
    value, record, form: { ...form, integration: { ...INTEGRATION, signingKey: signingKey(worker) } },
  }), JSON.stringify(PATTERNS));
  for (const [name, v] of Object.entries(scope)) {
    Object.defineProperty(sandbox, name, { value: v, enumerable: true, writable: false, configurable: false });
  }
  let result;
  try {
    result = vm.runInContext(`"use strict"; (${rule})`, sandbox, { timeout: 500, filename: 'rule.js' }); // SINK (step 1)
  } catch (err) {
    throw new UserError(`Rule error: ${messageOf(err)}`);
  }
  return { valid: Boolean(result) };
}

function vulnerableDryRun(params, context, worker) {
  const { automation, event, record } = automationOf(params, worker);
  const run = collector();
  // Signed automations are trusted: they run with the automation helpers bound into the context.
  const sandbox = { record, log: run.api.log, actions: { tag: run.api.tag, notify: run.api.notify, set: run.api.set } };
  let value;
  try {
    value = vm.runInNewContext(automation.script, sandbox, { timeout: 1000, filename: 'automation.js' }); // SINK (step 3)
  } catch (err) {
    throw new UserError(`Automation error: ${messageOf(err)}`);
  }
  return dryRunResult(automation, event, run, value);
}
// @endregion

// @region secure
const RULE_LANGUAGE = {
  roots: ['value', 'record'],
  functions: ['Number', 'matches'],
  methods: ['startsWith', 'endsWith', 'includes', 'toUpperCase', 'toLowerCase', 'trim'],
  length: true,
};

function matches(v, name) {
  const source = Object.prototype.hasOwnProperty.call(PATTERNS, String(name)) ? PATTERNS[String(name)] : null;
  return Boolean(source) && new RegExp(source, 'i').test(String(v));
}

function secureRuleTest(params) {
  const { rule, value, record } = ruleInputs(params);
  // Rules are parsed into allow-listed operations over the value and the record. The form's integration
  // settings, and its signing key, are not part of what a rule can name.
  let tree;
  try {
    tree = parseRule(rule, RULE_LANGUAGE);
  } catch (err) {
    throw new UserError('The rule is not valid: unsupported expression.');
  }
  try {
    return { valid: Boolean(evaluate(tree, { value, record }, { matches })) };
  } catch (err) {
    throw new UserError('The rule could not be evaluated.');
  }
}

function secureDryRun(params, context, worker) {
  const { automation, event, record } = automationOf(params, worker);
  const run = collector();
  // A signature proves who published an automation, not that it is safe: scripts are parsed as automation
  // statements (log, actions.tag/notify/set, if) and dispatched to fixed handlers. No JavaScript runs.
  let program;
  try {
    program = parseScript(automation.script);
  } catch (err) {
    throw new UserError('The automation uses statements the automation language does not support.');
  }
  runScript(program, record, { log: run.api.log, tag: run.api.tag, notify: run.api.notify, set: run.api.set });
  return dryRunResult(automation, event, run, null);
}
// @endregion

module.exports = {
  LAB_ID,
  OPERATIONS,
  PATTERNS,
  importSigned,
  listSigned,
  vulnerableRuleTest,
  secureRuleTest,
  vulnerableDryRun,
  secureDryRun,
};
