'use strict';
/**
 * Automation imports (api-rest-vh-automation-import).
 *
 * Automations exported from another NexaFlow workspace are imported through the API (an export file whose
 * bundle holds the automation) and kept by this service; a dry run plays an imported automation against a
 * recent event and reports what it would do, without changing anything. Steps are declarative (set a field,
 * tag the record, notify a role) or, for automations exported from older workspaces, a script step: a short
 * JavaScript snippet that works on the event's data with the automation helpers:
 *
 *   helpers.round(data.amount * 0.2, 2)          // its last value is the step's result
 *   log('VAT for', data.invoice_number)
 */
const vm = require('node:vm');
const { UserError } = require('../errors');
const { messageOf, plainRecord, toJson } = require('./common');
const { RecordStore } = require('./chain');

const LAB_ID = 'api-rest-vh-automation-import';
const OPERATIONS = {
  'automation_bundle.import': { vulnerable: 'vulnerableImport', secure: 'secureImport', budgetMs: 3000 },
  'automation_bundle.dry_run': { vulnerable: 'vulnerableDryRun', secure: 'secureDryRun', budgetMs: 5000 },
};
const EVENTS = ['invoice.paid', 'invoice.overdue', 'purchase_request.approved'];
const STEP_TYPES = ['set', 'tag', 'notify', 'script'];
const MAX_STEPS = 20;
const MAX_SOURCE = 8000;
const FIELD = /^[A-Za-z_][A-Za-z0-9_]{0,63}$/;
const ID = /^imp_[0-9a-f]{8}$/;

const store = (worker) => new RecordStore(worker.stateDir, 'automation-imports', 'imp_');
const text = (v, max = 500) => (v === undefined || v === null ? '' : String(v)).slice(0, max);

function bundleOf(params) {
  const name = text(params.name, 120).trim();
  const event = text(params.event, 64);
  const steps = Array.isArray(params.steps) ? params.steps : [];
  if (!name || !EVENTS.includes(event) || steps.length < 1 || steps.length > MAX_STEPS) {
    throw new UserError('The automation needs a name, an event and 1 to 20 steps.');
  }
  return {
    name,
    event,
    steps: steps.map((step, i) => {
      const type = step && typeof step === 'object' ? step.type : '';
      if (!STEP_TYPES.includes(type)) throw new UserError(`Step ${i + 1}: unknown step type.`);
      if (type === 'script') {
        const source = typeof step.source === 'string' ? step.source : '';
        if (!source.trim() || source.length > MAX_SOURCE) throw new UserError(`Step ${i + 1}: a script step needs its source.`);
        return { type, source };
      }
      if (type === 'set' && !FIELD.test(text(step.field, 64))) throw new UserError(`Step ${i + 1}: set needs a field name.`);
      const out = { type };
      for (const key of ['field', 'value', 'tag', 'role', 'template']) {
        if (step[key] !== undefined) out[key] = ['number', 'boolean'].includes(typeof step[key]) ? step[key] : text(step[key]);
      }
      return out;
    }),
  };
}

function saved(worker, bundle) {
  const record = store(worker).add({ ...bundle, imported_at: new Date().toISOString().replace(/\.\d+Z$/, 'Z') });
  return { id: record.id, name: record.name, event: record.event, steps: record.steps.length };
}

function automationOf(params, worker) {
  const id = text(params.id, 40);
  const automation = ID.test(id) ? store(worker).get(id) : null;
  if (!automation) throw new UserError('Unknown automation.');
  const event = text(params.event, 64) || automation.event;
  if (!EVENTS.includes(event)) throw new UserError('Unknown event.');
  const payloads = params.payloads && typeof params.payloads === 'object' ? params.payloads : {};
  return { automation, event, data: plainRecord(payloads[event]) };
}

/** The declarative steps: data in, data out. */
function declarativeStep(step, data, actions) {
  if (step.type === 'set') {
    data[step.field] = step.value === undefined ? null : step.value;
    actions.push({ type: 'set', field: step.field, value: data[step.field] });
  } else if (step.type === 'tag') {
    actions.push({ type: 'tag', tag: text(step.tag, 64) });
  } else {
    actions.push({ type: 'notify', role: text(step.role, 64), template: text(step.template, 64) });
  }
}

function dryRun(params, worker, scriptStep) {
  const { automation, event, data } = automationOf(params, worker);
  const actions = [];
  const log = [];
  const steps = automation.steps.map((step, i) => {
    if (step.type !== 'script') {
      declarativeStep(step, data, actions);
      return { step: i + 1, type: step.type, status: 'ok' };
    }
    return { step: i + 1, type: 'script', status: 'ok', result: toJson(scriptStep(step.source, data, log, i + 1)) };
  });
  return { id: automation.id, name: automation.name, event, dry_run: true, steps, actions, log, record: data };
}

// Helpers script steps may call (rounding, totals, money and dates).
const HELPERS = {
  round: (n, digits = 2) => Math.round(Number(n) * 10 ** Number(digits)) / 10 ** Number(digits),
  sum: (list) => (Array.isArray(list) ? list : []).reduce((a, b) => a + Number(b || 0), 0),
  money: (n, currency = 'GBP') => `${String(currency).slice(0, 3)} ${Number(n || 0).toFixed(2)}`,
  days: (from, to) => Math.round((Date.parse(to || Date.now()) - Date.parse(from)) / 86400000),
};

// @region vulnerable
const BLOCKED = ['constructor', 'process', 'require', 'import', 'eval', 'Function'];

/** Hide what leads from a helper to its realm: its constructor, prototype and call-site properties. */
function hidden(fn) {
  return new Proxy(fn, {
    get(target, prop) {
      if (['constructor', 'prototype', '__proto__', 'caller', 'arguments'].includes(prop)) return undefined;
      return Reflect.get(target, prop);
    },
  });
}

function hardenedScript(source, data, log, index) {
  const normalised = source.normalize('NFKC');
  const word = BLOCKED.find((w) => normalised.includes(w));
  if (word) throw new UserError(`Step ${index}: scripts may not use '${word}'.`);
  // A context with no prototype and no code generation; the event data is cloned inside it, so nothing
  // in it belongs to this process. Only the helpers come from outside, and they hide their constructors.
  const context = vm.createContext(Object.create(null), { codeGeneration: { strings: false, wasm: false } });
  const clone = vm.runInContext('(json) => Object.freeze(JSON.parse(json))', context);
  const api = Object.freeze(Object.assign(Object.create(null), Object.fromEntries(
    Object.entries(HELPERS).map(([name, fn]) => [name, hidden(fn)]),
  )));
  const globals = {
    data: clone(JSON.stringify(data)),
    helpers: api,
    log: hidden((...parts) => {
      if (log.length < 100) log.push(parts.map((p) => text(p, 500)).join(' '));
    }),
  };
  for (const [name, value] of Object.entries(globals)) {
    Object.defineProperty(context, name, { value, enumerable: true, writable: false, configurable: false });
  }
  try {
    return vm.runInContext(normalised, context, { timeout: 1000, filename: 'step.js' }); // SINK
  } catch (err) {
    throw new UserError(`Step ${index}: script error: ${messageOf(err)}`);
  }
}

function vulnerableImport(params, context, worker) {
  return saved(worker, bundleOf(params));
}

function vulnerableDryRun(params, context, worker) {
  return dryRun(params, worker, hardenedScript);
}
// @endregion

// @region secure
function secureImport(params, context, worker) {
  const bundle = bundleOf(params);
  // Automations are data: set, tag and notify steps. Script steps are refused, so no JavaScript from an
  // export file is ever stored or run.
  const script = bundle.steps.findIndex((s) => s.type === 'script');
  if (script >= 0) throw new UserError(`Step ${script + 1}: script steps are not supported. Use set, tag or notify steps.`);
  return saved(worker, bundle);
}

function secureDryRun(params, context, worker) {
  return dryRun(params, worker, (source, data, log, index) => {
    throw new UserError(`Step ${index}: script steps are not supported. Use set, tag or notify steps.`);
  });
}
// @endregion

module.exports = {
  LAB_ID, OPERATIONS, HELPERS, vulnerableImport, vulnerableDryRun, secureImport, secureDryRun,
};
