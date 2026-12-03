'use strict';
/**
 * Automation previews in the report builder's GraphQL API (api-gql-transform).
 *
 * An automation forwards the latest record of an event (invoice.paid, purchase_request.approved, ...) to another
 * system. automationPreview(event, transform) builds the body it would forward, shaped by a transform, without
 * sending anything. The GraphQL custom scalar Transform accepts the name of a built-in transform ("standard",
 * "flat", "minimal", "slack") or a transform object exported by the automation designer: {"pick": [...]} keeps
 * some fields, {"rename": {...}} renames fields, and {"script": "..."} computes the body with a JavaScript
 * expression (designer exports from before 3.0).
 */
const vm = require('node:vm');
const { UserError } = require('../errors');
const { messageOf, plainRecord, toJson } = require('./common');

const LAB_ID = 'api-gql-transform-scalar';
const OPERATIONS = {
  'api.gql.transform': { vulnerable: 'vulnerablePreview', secure: 'securePreview', budgetMs: 3000 },
};
const MAX_SOURCE = 8000;
const MAX_FIELDS = 50;
const FIELD = /^(?!__)[A-Za-z_][A-Za-z0-9_]{0,63}$/;

function inputs(params) {
  const event = typeof params.event === 'string' ? params.event.slice(0, 64) : '';
  const record = plainRecord(params.record);
  const { transform } = params;
  if (transform === undefined || transform === null || transform === '') return { event, record, transform: 'standard' };
  if (typeof transform !== 'string' && (typeof transform !== 'object' || Array.isArray(transform))) {
    throw new UserError('transform must be a transform name or a transform object.');
  }
  return { event, record, transform };
}

const NAMED = {
  standard: (event, data) => ({ event, data }),
  flat: (event, data) => ({ event, ...data }),
  minimal: (event, data) => ({ event, id: data.invoice_number || data.request_number || data.id || null }),
  slack: (event, data) => ({
    text: `${event}: ${Object.entries(data).slice(0, 4).map(([k, v]) => `${k}=${v}`).join(', ')}`,
  }),
};

const isField = (value) => typeof value === 'string' && FIELD.test(value);

/** The declarative transforms: data in, data out, nothing is executed. */
const DECLARATIVE = {
  pick(fields, event, record) {
    if (!Array.isArray(fields) || fields.length === 0 || fields.length > MAX_FIELDS || !fields.every(isField)) {
      throw new UserError('pick must be a list of field names.');
    }
    const data = {};
    for (const f of fields) if (Object.prototype.hasOwnProperty.call(record, f)) data[f] = record[f];
    return { event, data };
  },
  rename(map, event, record) {
    const pairs = map && typeof map === 'object' && !Array.isArray(map) ? Object.entries(map) : null;
    if (!pairs || pairs.length > MAX_FIELDS || !pairs.every(([from, to]) => isField(from) && isField(to))) {
      throw new UserError('rename must map field names to new names.');
    }
    const data = {};
    for (const [key, value] of Object.entries(record)) data[Object.prototype.hasOwnProperty.call(map, key) ? map[key] : key] = value;
    return { event, data };
  },
};

function named(name, event, record) {
  const fn = Object.prototype.hasOwnProperty.call(NAMED, name) ? NAMED[name] : null;
  if (!fn) throw new UserError(`Unknown transform '${String(name).slice(0, 40)}'. Use standard, flat, minimal or slack.`);
  return fn(event, record);
}

/** The single key of a transform object, if it is one of `allowed`. */
function onlyKey(transform, allowed, message) {
  const keys = Object.keys(transform);
  if (keys.length !== 1 || !allowed.includes(keys[0])) throw new UserError(message);
  return keys[0];
}

function preview(transform, body) {
  return { transform, body: toJson(body) };
}

// @region vulnerable
function vulnerablePreview(params) {
  const { event, record, transform } = inputs(params);
  if (typeof transform === 'string') return preview(transform, named(transform, event, record));
  const key = onlyKey(transform, ['pick', 'rename', 'script'], 'A transform object has exactly one key: pick, rename or script.');
  if (key !== 'script') return preview(key, DECLARATIVE[key](transform[key], event, record));
  // Script transforms (designer exports from before 3.0): the source runs in a fresh vm context with the event
  // name and a copy of the record, and its value becomes the body.
  const source = typeof transform.script === 'string' ? transform.script : '';
  if (!source.trim()) throw new UserError('The script transform has no source.');
  if (source.length > MAX_SOURCE) throw new UserError(`The script is too long (${MAX_SOURCE} characters at most).`);
  let body;
  try {
    body = vm.runInNewContext(source, { event, record: { ...record } }, { timeout: 1000, filename: 'transform.js' }); // SINK
  } catch (err) {
    throw new UserError(`Transform error: ${messageOf(err)}`);
  }
  return preview('script', body);
}
// @endregion

// @region secure
function securePreview(params) {
  const { event, record, transform } = inputs(params);
  if (typeof transform === 'string') return preview(transform, named(transform, event, record));
  // Only the declarative transforms exist: a transform object is data that picks or renames fields, and nothing
  // in it is ever run as JavaScript.
  if (Object.prototype.hasOwnProperty.call(transform, 'script')) {
    throw new UserError('Script transforms are no longer supported. Use a built-in transform or a pick or rename object.');
  }
  const key = onlyKey(transform, ['pick', 'rename'], 'A transform object has exactly one key: pick or rename.');
  return preview(key, DECLARATIVE[key](transform[key], event, record));
}
// @endregion

module.exports = { LAB_ID, OPERATIONS, vulnerablePreview, securePreview };
