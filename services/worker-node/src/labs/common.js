'use strict';
/** Helpers shared by the lab modules (input handling and result shaping). */

const MAX_TEXT = 8192;

function messageOf(err) {
  try {
    if (err && typeof err === 'object' && 'message' in err) return String(err.message);
    return String(err);
  } catch (_) {
    return 'Unknown error';
  }
}

/** Copy of a record with own primitive fields only (what the forms and events carry). */
function plainRecord(record) {
  const out = {};
  if (!record || typeof record !== 'object' || Array.isArray(record)) return out;
  for (const [key, value] of Object.entries(record)) {
    if (key.startsWith('__') || key === 'constructor' || key === 'prototype') continue;
    if (value === null || ['string', 'number', 'boolean'].includes(typeof value)) out[key] = value;
  }
  return out;
}

/** Turn whatever a rule returned into a JSON value NexaFlow can display. */
function toJson(value) {
  if (value === undefined) return null;
  if (value === null || typeof value === 'boolean') return value;
  if (typeof value === 'number') return Number.isFinite(value) ? value : String(value);
  if (typeof value === 'string') return value.length > MAX_TEXT ? value.slice(0, MAX_TEXT) : value;
  if (typeof value === 'bigint' || typeof value === 'function' || typeof value === 'symbol') {
    return String(value).slice(0, MAX_TEXT);
  }
  try {
    const text = JSON.stringify(value);
    if (text === undefined) return String(value).slice(0, MAX_TEXT);
    return text.length > MAX_TEXT ? text.slice(0, MAX_TEXT) : JSON.parse(text);
  } catch (_) {
    return messageOf(value).slice(0, MAX_TEXT);
  }
}

/** Collects what an automation run logged and which actions it requested. */
function collector() {
  const log = [];
  const actions = [];
  const text = (v) => {
    try {
      return String(v);
    } catch (_) {
      return '';
    }
  };
  const push = (action) => {
    if (actions.length < 100) actions.push(action);
  };
  return {
    log,
    actions,
    api: {
      log: (...parts) => {
        if (log.length < 200) log.push(parts.map(text).join(' ').slice(0, 2000));
      },
      tag: (tag) => push({ type: 'tag', tag: text(tag) }),
      notify: (role, template) => push({ type: 'notify', role: text(role), template: text(template) }),
      set: (field, value) => push({
        type: 'set',
        field: text(field),
        value: value === null || ['string', 'number', 'boolean'].includes(typeof value) ? value : text(value),
      }),
    },
  };
}

module.exports = { messageOf, plainRecord, toJson, collector, MAX_TEXT };
