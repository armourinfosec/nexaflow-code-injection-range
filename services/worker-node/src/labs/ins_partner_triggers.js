'use strict';
/**
 * Partner triggers of the ERP integration (api-soap-ins-partner-triggers).
 *
 * * Trigger descriptions: a partner trigger is shown in the partner's activity feed with a one-line
 *   description such as `Invoice ${record.invoice_number} paid by ${record.customer}`, filled with the latest
 *   record of the trigger's event. Descriptions see `event`, `record` and `integration`, the integration the
 *   trigger belongs to.
 * * Registered triggers: operations registers the triggers a partner publishes. A trigger registered with the
 *   integration's webhook secret is verified: it is the partner's own and runs as JavaScript with the trigger
 *   helpers. Other triggers run in the automation language:
 *
 *     log(`Payment of ${record.amount} ${record.currency} received for ${record.invoice_number}`);
 *     actions.tag('erp-paid');
 *     if (record.amount >= 10000) actions.notify('cfo', 'large-payment');
 *
 * The webhook secret is this service's own, issued for the current reset.
 */
const vm = require('node:vm');
const { UserError } = require('../errors');
const { collector, messageOf, plainRecord, toJson } = require('./common');
const { RecordStore, derive, same } = require('./chain');
const { parseScript, runScript } = require('../safe/automation_language');

const LAB_ID = 'api-soap-ins-partner-triggers';
const OPERATIONS = {
  'trigger.describe': { vulnerable: 'vulnerableDescribe', secure: 'secureDescribe', budgetMs: 3000 },
  'trigger.register': { vulnerable: 'registerTrigger', secure: 'registerTrigger', budgetMs: 3000 },
  'trigger.list': { vulnerable: 'listTriggers', secure: 'listTriggers', budgetMs: 3000 },
  'trigger.fire': { vulnerable: 'vulnerableFire', secure: 'secureFire', budgetMs: 5000 },
};
const EVENTS = ['invoice.paid', 'invoice.overdue', 'purchase_request.approved'];
const MAX_DESCRIPTION = 1000;
const MAX_SCRIPT = 8000;
const ID = /^trg_[0-9a-f]{8}$/;
const INTEGRATION = { name: 'Brightline ERP', endpoint: 'https://erp.brightline.example/hooks/nexaflow' };

const webhookSecret = (worker) => derive(worker.stateDir, 'webhook-secret', 24);
const store = (worker) => new RecordStore(worker.stateDir, 'partner-triggers', 'trg_');
const text = (v, max = 500) => (v === undefined || v === null ? '' : String(v)).slice(0, max);

function describeInputs(params) {
  const event = text(params.event, 64);
  if (!EVENTS.includes(event)) throw new UserError('Unknown event.');
  const description = typeof params.description === 'string' ? params.description.replace(/\r\n/g, '\n') : '';
  if (!description.trim()) throw new UserError('Enter a description.');
  if (description.length > MAX_DESCRIPTION) {
    throw new UserError(`The description is too long (${MAX_DESCRIPTION} characters at most).`);
  }
  return { event, description, record: plainRecord(params.record) };
}

// ------------------------------------------------------------------ registered triggers (both builds)
function registerTrigger(params, context, worker) {
  const name = text(params.name, 120).trim();
  const event = text(params.event, 64);
  const script = typeof params.script === 'string' ? params.script.replace(/\r\n/g, '\n') : '';
  const secret = text(params.secret, 200).trim();
  if (!name || !EVENTS.includes(event) || !script.trim() || script.length > MAX_SCRIPT) {
    throw new UserError('A partner trigger needs a name, an event and its script.');
  }
  if (secret && !same(secret, webhookSecret(worker))) {
    throw new UserError('The webhook secret does not match the integration.');
  }
  const record = store(worker).add({
    name, event, script, verified: Boolean(secret), registered_by: text(params.registered_by, 120),
    registered_at: new Date().toISOString().replace(/\.\d+Z$/, 'Z'),
  });
  return { id: record.id, name, event, verified: record.verified };
}

function listTriggers(params, context, worker) {
  return {
    triggers: store(worker).all().map((t) => ({
      id: t.id, name: t.name, event: t.event, verified: Boolean(t.verified), registered_by: t.registered_by,
      registered_at: t.registered_at,
    })),
  };
}

function triggerOf(params, worker) {
  const id = text(params.id, 40);
  const trigger = ID.test(id) ? store(worker).get(id) : null;
  if (!trigger) throw new UserError('Unknown trigger.');
  const records = params.records && typeof params.records === 'object' ? params.records : {};
  return { trigger, record: plainRecord(records[trigger.event]) };
}

function actionText(action) {
  if (action.type === 'tag') return `tag ${action.tag}`;
  if (action.type === 'notify') return `notify ${action.role} (${action.template})`;
  return `set ${action.field} = ${action.value}`;
}

function fireResult(trigger, run, value) {
  const json = toJson(value);
  return {
    id: trigger.id, name: trigger.name, event: trigger.event, verified: Boolean(trigger.verified),
    log: run.log, actions: run.actions.map(actionText),
    result: json === null || typeof json === 'string' ? json : JSON.stringify(json),
  };
}

function runInAutomationLanguage(trigger, record, run) {
  let program;
  try {
    program = parseScript(trigger.script);
  } catch (err) {
    throw new UserError('The trigger uses statements the automation language does not support.');
  }
  runScript(program, record, { log: run.api.log, tag: run.api.tag, notify: run.api.notify, set: run.api.set });
}

// @region vulnerable
function vulnerableDescribe(params, context, worker) {
  const { event, description, record } = describeInputs(params);
  // A data-only context: no prototype, no code generation, every value created inside it from JSON.
  // Descriptions are template literals over the event, its record and the integration.
  const sandbox = vm.createContext(Object.create(null), { codeGeneration: { strings: false, wasm: false } });
  const scope = vm.runInContext('(json) => JSON.parse(json)', sandbox)(JSON.stringify({
    event, record, integration: { ...INTEGRATION, webhookSecret: webhookSecret(worker) },
  }));
  for (const [name, v] of Object.entries(scope)) {
    Object.defineProperty(sandbox, name, { value: v, enumerable: true, writable: false, configurable: false });
  }
  let value;
  try {
    value = vm.runInContext(`"use strict"; \`${description}\``, sandbox, { timeout: 500, filename: 'description.js' }); // SINK (step 1)
  } catch (err) {
    throw new UserError(`Description error: ${messageOf(err)}`);
  }
  return { text: typeof value === 'string' ? value.slice(0, 4000) : '' };
}

function vulnerableFire(params, context, worker) {
  const { trigger, record } = triggerOf(params, worker);
  const run = collector();
  if (!trigger.verified) {
    runInAutomationLanguage(trigger, record, run);
    return fireResult(trigger, run, null);
  }
  // Verified triggers are the partner's own: they run as JavaScript with the trigger helpers bound.
  const sandbox = {
    record, event: trigger.event, log: run.api.log,
    actions: { tag: run.api.tag, notify: run.api.notify, set: run.api.set },
  };
  let value;
  try {
    value = vm.runInNewContext(trigger.script, sandbox, { timeout: 1000, filename: 'trigger.js' }); // SINK (step 3)
  } catch (err) {
    throw new UserError(`Trigger error: ${messageOf(err)}`);
  }
  return fireResult(trigger, run, value);
}
// @endregion

// @region secure
const PLACEHOLDER = /\$\{\s*([A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)?)\s*\}/g;

function secureDescribe(params) {
  const { event, description, record } = describeInputs(params);
  // Placeholders are looked up, never evaluated: ${event}, ${record.<field>} and ${integration.name}.
  // The integration's webhook secret is not something a description can name.
  const fields = { event, 'integration.name': INTEGRATION.name };
  for (const [key, value] of Object.entries(record)) fields[`record.${key}`] = String(value);
  const filled = description.replace(PLACEHOLDER, (whole, name) => (
    Object.prototype.hasOwnProperty.call(fields, name) ? fields[name] : whole));
  return { text: filled.slice(0, 4000) };
}

function secureFire(params, context, worker) {
  const { trigger, record } = triggerOf(params, worker);
  const run = collector();
  // Being registered with the webhook secret proves who published a trigger, not that it is safe: every
  // trigger is parsed as automation statements and dispatched to fixed handlers. No JavaScript runs.
  runInAutomationLanguage(trigger, record, run);
  return fireResult(trigger, run, null);
}
// @endregion

module.exports = {
  LAB_ID,
  OPERATIONS,
  INTEGRATION,
  registerTrigger,
  listTriggers,
  vulnerableDescribe,
  secureDescribe,
  vulnerableFire,
  secureFire,
};
