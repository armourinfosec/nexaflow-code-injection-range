'use strict';
/**
 * Webhook test deliveries (api-webhook-transform).
 *
 * Partners subscribe webhooks to NexaFlow events (invoice.paid, purchase_request.approved, ...). A webhook
 * can reshape the event before it is sent: with a named transform ("standard", "flat", "minimal", "slack")
 * or with a transform object ({"type": "pick", "fields": [...]}, {"type": "rename", "fields": {...}}).
 * "Test" builds the delivery request exactly as it would be sent, without sending it.
 */
const vm = require('node:vm');
const { UserError } = require('../errors');
const { messageOf, plainRecord, toJson } = require('./common');

const LAB_ID = 'api-rest-webhook-transform';
const OPERATIONS = {
  'webhook.test': { vulnerable: 'vulnerableTest', secure: 'secureTest', budgetMs: 3000 },
};
const MAX_SOURCE = 8000;
const MAX_FIELDS = 50;
const FIELD = /^[A-Za-z_][A-Za-z0-9_]{0,63}$/;

function inputs(params) {
  const webhook = params.webhook && typeof params.webhook === 'object' ? params.webhook : {};
  const name = typeof webhook.name === 'string' ? webhook.name.slice(0, 64) : 'webhook';
  const url = typeof webhook.url === 'string' ? webhook.url.slice(0, 300) : '';
  const event = typeof params.event === 'string' ? params.event.slice(0, 64) : '';
  const payload = plainRecord(params.payload);
  const { transform } = params;
  if (transform === undefined || transform === null || transform === '') {
    return { name, url, event, payload, transform: 'standard' };
  }
  if (typeof transform !== 'string' && (typeof transform !== 'object' || Array.isArray(transform))) {
    throw new UserError('transform must be the name of a transform.');
  }
  return { name, url, event, payload, transform };
}

const NAMED = {
  standard: (event, data) => ({ event, data }),
  flat: (event, data) => ({ event, ...data }),
  minimal: (event, data) => ({ event, id: data.invoice_number || data.request_number || data.id || null }),
  slack: (event, data) => ({
    text: `${event}: ${Object.entries(data).slice(0, 4).map(([k, v]) => `${k}=${v}`).join(', ')}`,
  }),
};

function fieldList(value) {
  if (!Array.isArray(value) || value.length === 0 || value.length > MAX_FIELDS
      || !value.every((f) => typeof f === 'string' && FIELD.test(f))) {
    throw new UserError('fields must be a list of field names.');
  }
  return value;
}

/** The declarative transforms: data in, data out, nothing is executed. */
const DECLARATIVE = {
  pick(spec, event, data) {
    const out = {};
    for (const f of fieldList(spec.fields)) if (Object.prototype.hasOwnProperty.call(data, f)) out[f] = data[f];
    return { event, data: out };
  },
  rename(spec, event, data) {
    const map = spec.fields;
    if (!map || typeof map !== 'object' || Array.isArray(map)) throw new UserError('fields must map old names to new names.');
    const pairs = Object.entries(map);
    if (pairs.length > MAX_FIELDS || !pairs.every(([a, b]) => FIELD.test(a) && typeof b === 'string' && FIELD.test(b))) {
      throw new UserError('fields must map old names to new names.');
    }
    const out = {};
    for (const [key, value] of Object.entries(data)) out[Object.prototype.hasOwnProperty.call(map, key) ? map[key] : key] = value;
    return { event, data: out };
  },
};

function named(name, event, data) {
  const fn = Object.prototype.hasOwnProperty.call(NAMED, name) ? NAMED[name] : null;
  if (!fn) throw new UserError(`Unknown transform '${String(name).slice(0, 40)}'. Use standard, flat, minimal or slack.`);
  return fn(event, data);
}

function declarative(spec, event, data) {
  const type = typeof spec.type === 'string' ? spec.type : '';
  if (!Object.prototype.hasOwnProperty.call(DECLARATIVE, type)) {
    throw new UserError('The transform type is not supported. Use pick or rename.');
  }
  return DECLARATIVE[type](spec, event, data);
}

function delivery(name, url, event, body) {
  return {
    request: {
      method: 'POST',
      url,
      headers: { 'Content-Type': 'application/json', 'X-NexaFlow-Event': event, 'X-NexaFlow-Webhook': name },
      body: toJson(body),
    },
    delivered: false,
  };
}

// @region vulnerable
function vulnerableTest(params) {
  const { name, url, event, payload, transform } = inputs(params);
  if (typeof transform === 'string') return delivery(name, url, event, named(transform, event, payload));
  if (transform.type !== 'script') return delivery(name, url, event, declarative(transform, event, payload));
  // Script transforms (kept for the partners who set them up before the declarative transforms existed): the
  // source runs in a fresh vm context with the event and its data, and its last value becomes the body.
  const source = typeof transform.source === 'string' ? transform.source : '';
  if (!source.trim()) throw new UserError('The script transform has no source.');
  if (source.length > MAX_SOURCE) throw new UserError(`The script is too long (${MAX_SOURCE} characters at most).`);
  let body;
  try {
    body = vm.runInNewContext(source, { event, data: { ...payload } }, { timeout: 1000, filename: 'transform.js' }); // SINK
  } catch (err) {
    throw new UserError(`Transform error: ${messageOf(err)}`);
  }
  return delivery(name, url, event, body === undefined ? null : body);
}
// @endregion

// @region secure
function secureTest(params) {
  const { name, url, event, payload, transform } = inputs(params);
  if (typeof transform === 'string') return delivery(name, url, event, named(transform, event, payload));
  // Only the declarative transforms exist: a transform object is data that picks or renames fields, and
  // nothing in it is ever run as JavaScript ("script" is an unknown type).
  return delivery(name, url, event, declarative(transform, event, payload));
}
// @endregion

module.exports = { LAB_ID, OPERATIONS, vulnerableTest, secureTest };
