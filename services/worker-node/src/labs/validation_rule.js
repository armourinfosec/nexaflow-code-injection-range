'use strict';
/**
 * Intake form field validation (rules-forms).
 *
 * NexaFlow intake forms let operations staff attach a validation rule to each field, written as a
 * JavaScript-style expression over `value` (the submitted text) and `record` (the other fields):
 *
 *   value.length === 22 && value.startsWith('GB')
 *   record.country !== 'GB' || matches(value, 'POSTCODE_UK')
 *
 * The form designer has a "Test rule" panel that shows what the rule returned for a sample value.
 */
const { UserError } = require('../errors');
const { messageOf, plainRecord, toJson } = require('./common');
const { parseRule, evaluate } = require('../safe/rule_language');

const LAB_ID = 'ci-js-validation-rule';
const OPERATIONS = {
  'validation.test': { vulnerable: 'vulnerableTest', secure: 'secureTest', budgetMs: 3000 },
};
const MAX_RULE = 500;

/** Named patterns rules can use with matches(value, 'NAME'). */
const PATTERNS = {
  IBAN: /^[A-Z]{2}\d{2}[A-Z0-9]{11,30}$/,
  EMAIL: /^[^\s@]+@[^\s@]+\.[^\s@]+$/,
  VAT_EU: /^(AT|BE|BG|CY|CZ|DE|DK|EE|EL|ES|FI|FR|HR|HU|IE|IT|LT|LU|LV|MT|NL|PL|PT|RO|SE|SI|SK)[A-Z0-9]{8,12}$/,
  POSTCODE_UK: /^[A-Z]{1,2}\d[A-Z\d]? ?\d[A-Z]{2}$/i,
  PHONE_E164: /^\+[1-9]\d{6,14}$/,
  PO_NUMBER: /^PO-\d{4}-\d{4,6}$/,
};

function matches(value, name) {
  const pattern = Object.prototype.hasOwnProperty.call(PATTERNS, String(name)) ? PATTERNS[String(name)] : null;
  if (!pattern) throw new Error(`Unknown pattern '${name}'`);
  return pattern.test(String(value === undefined || value === null ? '' : value));
}

function inputs(params) {
  const rule = typeof params.rule === 'string' ? params.rule.trim() : '';
  if (!rule) throw new UserError('Enter a validation rule.');
  if (rule.length > MAX_RULE) throw new UserError(`The rule is too long (${MAX_RULE} characters at most).`);
  const value = params.value === undefined || params.value === null ? '' : String(params.value).slice(0, 2000);
  return { rule, value, record: plainRecord(params.record) };
}

// @region vulnerable
function vulnerableTest(params) {
  const { rule, value, record } = inputs(params);
  try {
    // The rule text is pasted into the body of a new function and run as JavaScript, with every
    // global of this process (process, require through process.mainModule, ...) in reach.
    const check = new Function('value', 'record', 'matches', `"use strict"; return (${rule});`);
    return { value: toJson(check(value, record, matches)) };
  } catch (err) {
    throw new UserError(`Rule error: ${messageOf(err)}`);
  }
}
// @endregion

// @region secure
const RULE_LANGUAGE = {
  roots: ['value', 'record'],
  functions: ['Number', 'matches'],
  methods: ['startsWith', 'endsWith', 'includes', 'toUpperCase', 'toLowerCase', 'trim'],
  length: true,
};

function secureTest(params) {
  const { rule, value, record } = inputs(params);
  let tree;
  try {
    // The rule is parsed into a syntax tree of allow-listed operations (comparisons, && || !,
    // + -, .length, a few string methods, Number() and matches()). Anything else is rejected.
    tree = parseRule(rule, RULE_LANGUAGE);
  } catch (err) {
    throw new UserError('The rule is not valid: unsupported expression.');
  }
  try {
    // The tree is interpreted over primitive values only; no JavaScript is compiled or run.
    return { value: toJson(evaluate(tree, { value, record }, { matches })) };
  } catch (err) {
    throw new UserError('The rule could not be evaluated.');
  }
}
// @endregion

module.exports = { LAB_ID, OPERATIONS, PATTERNS, matches, vulnerableTest, secureTest };
