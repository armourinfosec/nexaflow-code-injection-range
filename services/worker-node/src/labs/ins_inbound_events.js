'use strict';
/**
 * Automation guards and signed inbound events (api-gql-ins-inbound-events).
 *
 * * Automation guards (kept for automations created before conditions): a guard is a short expression
 *   (`record.amount >= 1000 && event === 'invoice.paid'`) that decides whether an automation fires for an
 *   event. Guards see `event`, `record` and `inbound`, the settings of the inbound source the event came
 *   through, so a guard can tell a synced event from one raised inside NexaFlow.
 * * Inbound events: the ERP sync posts events to /api/v2/webhooks/inbound/erp-sync, signed with the source's
 *   signing secret (`X-NexaFlow-Signature: sha256=<HMAC-SHA256 of the raw body, hex>`). A verified event
 *   carries its record and the ERP's transform, which runs with the automation helpers when the event is
 *   replayed:
 *
 *     log(`Payment of ${record.amount} ${record.currency} for ${record.invoice_number}`);
 *     actions.tag('erp-synced');
 *     if (record.amount >= 10000) actions.notify('finance', 'large-payment');
 *
 * The signing secret is this service's own, issued for the current reset.
 */
const vm = require('node:vm');
const { UserError } = require('../errors');
const { collector, messageOf, plainRecord, toJson } = require('./common');
const { RecordStore, derive, same, sign } = require('./chain');
const { parseRule, evaluate } = require('../safe/rule_language');
const { parseScript, runScript } = require('../safe/automation_language');

const LAB_ID = 'api-gql-ins-inbound-events';
const OPERATIONS = {
  'automation.guard': { vulnerable: 'vulnerableGuard', secure: 'secureGuard', budgetMs: 1000 },
  'inbound_event.receive': { vulnerable: 'receiveEvent', secure: 'receiveEvent', budgetMs: 3000 },
  'inbound_event.list': { vulnerable: 'listEvents', secure: 'listEvents', budgetMs: 3000 },
  'inbound_event.replay': { vulnerable: 'vulnerableReplay', secure: 'secureReplay', budgetMs: 5000 },
};
const EVENTS = ['invoice.paid', 'invoice.overdue', 'purchase_request.approved'];
const SOURCE = 'erp-sync';
const MAX_GUARD = 500;
const MAX_BODY = 16384;
const MAX_TRANSFORM = 8000;
const ID = /^evt_[0-9a-f]{8}$/;
const INBOUND = {
  source: SOURCE,
  name: 'ERP sync',
  endpoint: `/api/v2/webhooks/inbound/${SOURCE}`,
  signatureHeader: 'X-NexaFlow-Signature',
  algorithm: 'HMAC-SHA256',
  events: EVENTS,
};

const signingSecret = (worker) => derive(worker.stateDir, `inbound-signing-secret:${SOURCE}`, 20);
const store = (worker) => new RecordStore(worker.stateDir, 'inbound-events', 'evt_');
const text = (v, max = 500) => (v === undefined || v === null ? '' : String(v)).slice(0, max);
const now = () => new Date().toISOString().replace(/\.\d+Z$/, 'Z');

function guardInputs(params) {
  const expression = typeof params.expression === 'string' ? params.expression.trim() : '';
  if (!expression) throw new UserError('Enter a guard expression.');
  if (expression.length > MAX_GUARD) throw new UserError(`The guard is too long (${MAX_GUARD} characters at most).`);
  const event = text(params.event, 64) || 'invoice.paid';
  if (!EVENTS.includes(event)) throw new UserError('Unknown event.');
  return { expression, event, record: plainRecord(params.record) };
}

// ------------------------------------------------------------------ inbound events (both builds)
function receiveEvent(params, context, worker) {
  if (text(params.source, 64) !== SOURCE) throw new UserError('Unknown inbound source.');
  const body = typeof params.body === 'string' ? params.body : '';
  if (!body || Buffer.byteLength(body, 'utf8') > MAX_BODY) {
    throw new UserError(`The request body is empty or too large (${MAX_BODY} bytes at most).`);
  }
  const signature = text(params.signature, 80).trim().toLowerCase();
  if (!same(signature, `sha256=${sign(signingSecret(worker), body)}`)) {
    throw new UserError('The signature does not match the request body.');
  }
  let payload;
  try {
    payload = JSON.parse(body);
  } catch (_) {
    throw new UserError('The event is not valid: the body is not JSON.');
  }
  if (!payload || typeof payload !== 'object' || Array.isArray(payload) || !EVENTS.includes(payload.event)) {
    throw new UserError('The event is not valid: unknown event type.');
  }
  const transform = payload.transform === undefined || payload.transform === null ? '' : payload.transform;
  if (typeof transform !== 'string' || transform.length > MAX_TRANSFORM) {
    throw new UserError(`The event is not valid: the transform must be text (${MAX_TRANSFORM} characters at most).`);
  }
  const saved = store(worker).add({
    source: SOURCE,
    event: payload.event,
    reference: text(payload.reference, 64),
    record: plainRecord(payload.record),
    transform: transform.replace(/\r\n/g, '\n'),
    received_at: now(),
  });
  return { id: saved.id, event: saved.event, verified: true, status: 'accepted' };
}

function listEvents(params, context, worker) {
  return {
    events: store(worker).all().map((e) => ({
      id: e.id, source: e.source, event: e.event, reference: e.reference, received_at: e.received_at, verified: true,
    })),
  };
}

function eventOf(params, worker) {
  const id = text(params.id, 40);
  const saved = ID.test(id) ? store(worker).get(id) : null;
  if (!saved) throw new UserError('Unknown inbound event.');
  return saved;
}

function replayResult(saved, run, value) {
  return {
    id: saved.id, source: saved.source, event: saved.event, verified: true,
    log: run.log, actions: run.actions, result: toJson(value),
  };
}

// @region vulnerable
function vulnerableGuard(params, context, worker) {
  const { expression, event, record } = guardInputs(params);
  // A data-only context: no prototype, no code generation, every value cloned inside it. Guards can read the
  // event, the record and the inbound source settings, and nothing else.
  const sandbox = vm.createContext(Object.create(null), { codeGeneration: { strings: false, wasm: false } });
  const setup = vm.runInContext('(json) => JSON.parse(json)', sandbox);
  const scope = setup(JSON.stringify({
    event, record, inbound: { ...INBOUND, signingSecret: signingSecret(worker) },
  }));
  for (const [name, v] of Object.entries(scope)) {
    Object.defineProperty(sandbox, name, { value: v, enumerable: true, writable: false, configurable: false });
  }
  let result;
  try {
    result = vm.runInContext(`"use strict"; (${expression})`, sandbox, { timeout: 500, filename: 'guard.js' }); // SINK (step 1)
  } catch (err) {
    throw new UserError(`Guard error: ${messageOf(err)}`);
  }
  return { value: Boolean(result) };
}

function vulnerableReplay(params, context, worker) {
  const saved = eventOf(params, worker);
  const run = collector();
  if (!saved.transform.trim()) return replayResult(saved, run, null);
  // Verified events come from a connected system: their transforms are trusted and run with the automation
  // helpers bound into the context.
  const sandbox = {
    record: saved.record, event: saved.event, log: run.api.log,
    actions: { tag: run.api.tag, notify: run.api.notify, set: run.api.set },
  };
  let value;
  try {
    value = vm.runInNewContext(saved.transform, sandbox, { timeout: 1000, filename: 'transform.js' }); // SINK (step 3)
  } catch (err) {
    throw new UserError(`Transform error: ${messageOf(err)}`);
  }
  return replayResult(saved, run, value);
}
// @endregion

// @region secure
const GUARD_LANGUAGE = {
  roots: ['event', 'record'],
  functions: ['Number'],
  methods: ['startsWith', 'endsWith', 'includes', 'toUpperCase', 'toLowerCase', 'trim'],
  length: true,
};

function secureGuard(params) {
  const { expression, event, record } = guardInputs(params);
  // Guards are parsed into allow-listed operations over the event name and the record. The inbound source
  // settings, and the signing secret, are not part of what a guard can name.
  let tree;
  try {
    tree = parseRule(expression, GUARD_LANGUAGE);
  } catch (err) {
    throw new UserError('The guard is not valid: unsupported expression.');
  }
  try {
    return { value: Boolean(evaluate(tree, { event, record })) };
  } catch (err) {
    throw new UserError('The guard could not be evaluated.');
  }
}

function secureReplay(params, context, worker) {
  const saved = eventOf(params, worker);
  const run = collector();
  if (!saved.transform.trim()) return replayResult(saved, run, null);
  // A valid signature proves which system sent an event, not that its transform is safe: transforms are parsed
  // as automation statements (log, actions.tag/notify/set, if) and dispatched to fixed handlers.
  let program;
  try {
    program = parseScript(saved.transform);
  } catch (err) {
    throw new UserError('The transform uses statements the automation language does not support.');
  }
  runScript(program, saved.record, { log: run.api.log, tag: run.api.tag, notify: run.api.notify, set: run.api.set });
  return replayResult(saved, run, null);
}
// @endregion

module.exports = {
  LAB_ID,
  OPERATIONS,
  EVENTS,
  receiveEvent,
  listEvents,
  vulnerableGuard,
  secureGuard,
  vulnerableReplay,
  secureReplay,
};
