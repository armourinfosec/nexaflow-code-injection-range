'use strict';
/**
 * Transform pipelines for the SOAP AutomationService (api-soap-transform).
 *
 * Integrations reshape a NexaFlow event record before they forward it to their own systems: RunTransforms takes
 * the event and an ordered list of steps and returns the record the last step produced. Declarative steps rename
 * fields (map), add constant values (set) or keep a subset of fields (pick). Script steps compute the record
 * with a JavaScript expression; they predate the declarative steps and are kept for the integrations that still
 * send them.
 */
const vm = require('node:vm');
const { UserError } = require('../errors');
const { messageOf, plainRecord } = require('./common');

const LAB_ID = 'api-soap-transform-steps';
const OPERATIONS = {
  'api.soap.transform': { vulnerable: 'vulnerableRun', secure: 'secureRun', budgetMs: 3000 },
};
const KINDS = ['map', 'set', 'pick', 'script'];
const MAX_STEPS = 20;
const MAX_FIELDS = 50;
const MAX_SOURCE = 8000;
const MAX_VALUE = 500;
const FIELD = /^(?!__)[A-Za-z_][A-Za-z0-9_]{0,63}$/;

function inputs(params) {
  const event = typeof params.event === 'string' ? params.event.slice(0, 64) : '';
  const record = plainRecord(params.record);
  const { steps } = params;
  if (!Array.isArray(steps) || steps.length === 0 || steps.length > MAX_STEPS) {
    throw new UserError(`steps must hold between 1 and ${MAX_STEPS} step elements.`);
  }
  steps.forEach((step, i) => {
    if (!step || typeof step !== 'object' || Array.isArray(step) || !KINDS.includes(step.kind)) {
      throw new UserError(`Step ${i + 1}: the kind must be map, set, pick or script.`);
    }
  });
  return { event, record, steps };
}

function fieldName(value, n) {
  if (typeof value !== 'string' || !FIELD.test(value)) throw new UserError(`Step ${n}: '${String(value).slice(0, 40)}' is not a field name.`);
  return value;
}

function fieldList(step, n) {
  const { fields } = step;
  if (!Array.isArray(fields) || fields.length === 0 || fields.length > MAX_FIELDS
      || !fields.every((f) => f && typeof f === 'object' && !Array.isArray(f))) {
    throw new UserError(`Step ${n}: a ${step.kind} step needs between 1 and ${MAX_FIELDS} field elements.`);
  }
  return fields;
}

/** The declarative steps: data in, data out, nothing is executed. */
const DECLARATIVE = {
  map(step, record, n) {
    const renames = new Map(fieldList(step, n).map((f) => [fieldName(f.from, n), fieldName(f.to, n)]));
    const out = {};
    for (const [key, value] of Object.entries(record)) out[renames.has(key) ? renames.get(key) : key] = value;
    return out;
  },
  set(step, record, n) {
    const out = { ...record };
    for (const f of fieldList(step, n)) {
      const value = f.value === undefined || f.value === null ? '' : String(f.value);
      if (value.length > MAX_VALUE) throw new UserError(`Step ${n}: a value is longer than ${MAX_VALUE} characters.`);
      out[fieldName(f.name, n)] = value;
    }
    return out;
  },
  pick(step, record, n) {
    const out = {};
    for (const f of fieldList(step, n)) {
      const name = fieldName(f.name, n);
      if (Object.prototype.hasOwnProperty.call(record, name)) out[name] = record[name];
    }
    return out;
  },
};

function result(event, record, applied) {
  return { event, record, steps_applied: applied };
}

// @region vulnerable
function runScript(step, event, record, n) {
  const source = typeof step.source === 'string' ? step.source : '';
  if (!source.trim()) throw new UserError(`Step ${n}: the script step has no source.`);
  if (source.length > MAX_SOURCE) throw new UserError(`Step ${n}: the script is too long (${MAX_SOURCE} characters at most).`);
  let value;
  try {
    // The script sees the event name and a copy of the record; its value becomes the new record.
    value = vm.runInNewContext(source, { event, record: { ...record } }, { timeout: 1000, filename: `step-${n}.js` }); // SINK
  } catch (err) {
    throw new UserError(`Transform error in step ${n}: ${messageOf(err)}`);
  }
  if (!value || typeof value !== 'object' || Array.isArray(value)) {
    throw new UserError(`Step ${n}: a script step must return the record (an object).`);
  }
  return plainRecord(value);
}

function vulnerableRun(params) {
  const { event, steps, record: initial } = inputs(params);
  let record = initial;
  steps.forEach((step, i) => {
    record = step.kind === 'script' ? runScript(step, event, record, i + 1) : DECLARATIVE[step.kind](step, record, i + 1);
  });
  return result(event, record, steps.length);
}
// @endregion

// @region secure
function secureRun(params) {
  const { event, steps, record: initial } = inputs(params);
  let record = initial;
  steps.forEach((step, i) => {
    // Only the declarative steps exist: each one is data that renames, adds or keeps fields, and nothing in a
    // step is ever run as JavaScript.
    if (!Object.prototype.hasOwnProperty.call(DECLARATIVE, step.kind)) {
      throw new UserError(`Step ${i + 1}: script steps are not supported. Use map, set or pick.`);
    }
    record = DECLARATIVE[step.kind](step, record, i + 1);
  });
  return result(event, record, steps.length);
}
// @endregion

module.exports = { LAB_ID, OPERATIONS, vulnerableRun, secureRun };
