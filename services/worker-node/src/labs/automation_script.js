'use strict';
/**
 * Automation scripts (automation-runner).
 *
 * NexaFlow automations run a short script when a business event happens, for example when an invoice
 * is paid. The script sees the event's `record`, can write to the run log with log(), and can request
 * follow-up actions through `actions` (tag, notify, set). Saving a script validates it
 * (automation.lint); the jobs service runs it when the event fires (automation.run).
 */
const vm = require('node:vm');
const { UserError } = require('../errors');
const { messageOf, plainRecord, collector } = require('./common');
const { parseScript, runScript } = require('../safe/automation_language');

const LAB_ID = 'ci-js-automation-script';
const OPERATIONS = {
  'automation.lint': { vulnerable: 'vulnerableLint', secure: 'secureLint', budgetMs: 3000 },
  'automation.run': { vulnerable: 'vulnerableRun', secure: 'secureRun', budgetMs: 5000 },
};
const MAX_SCRIPT = 8000;

function inputs(params) {
  const script = typeof params.script === 'string' ? params.script : '';
  if (!script.trim()) throw new UserError('The script is empty.');
  if (script.length > MAX_SCRIPT) throw new UserError(`The script is too long (${MAX_SCRIPT} characters at most).`);
  const event = typeof params.event === 'string' ? params.event.slice(0, 64) : '';
  return { script, event, record: plainRecord(params.record) };
}

function finish(out, status) {
  return { status, log: out.log, actions: out.actions };
}

// @region vulnerable
function vulnerableLint(params) {
  const { script } = inputs(params);
  try {
    // Compiling checks the syntax without running anything.
    new vm.Script(script, { filename: 'automation.js' });
  } catch (err) {
    throw new UserError(`Script error: ${messageOf(err)}`);
  }
  return { valid: true };
}

function vulnerableRun(params) {
  const { script, record } = inputs(params);
  const out = collector();
  // The script gets a fresh global object ("context"), but log() and the actions are functions of
  // this process. Their .constructor is this process's Function, which leads straight back out of
  // the context: node:vm is not a security boundary.
  const sandbox = {
    record: { ...record },
    log: out.api.log,
    actions: { tag: out.api.tag, notify: out.api.notify, set: out.api.set },
  };
  try {
    vm.runInNewContext(script, sandbox, { timeout: 1000, filename: 'automation.js' });
  } catch (err) {
    out.log.push(`Error: ${messageOf(err)}`);
    return finish(out, 'failed');
  }
  return finish(out, 'succeeded');
}
// @endregion

// @region secure
function invalid(err) {
  return err && err.line
    ? `The script is not valid: unsupported statement (line ${err.line}).`
    : 'The script is not valid: unsupported statement.';
}

function secureLint(params) {
  const { script } = inputs(params);
  try {
    // Scripts are parsed into a fixed list of allow-listed actions; nothing is compiled.
    parseScript(script);
  } catch (err) {
    throw new UserError(invalid(err));
  }
  return { valid: true };
}

function secureRun(params) {
  const { script, record } = inputs(params);
  const out = collector();
  let program;
  try {
    program = parseScript(script);
  } catch (err) {
    out.log.push(invalid(err));
    return finish(out, 'failed');
  }
  try {
    // Each statement is dispatched to a built-in handler (log, tag, notify, set) by the interpreter.
    runScript(program, record, out.api);
  } catch (err) {
    out.log.push('The script could not be completed.');
    return finish(out, 'failed');
  }
  return finish(out, 'succeeded');
}
// @endregion

module.exports = {
  LAB_ID, OPERATIONS, vulnerableLint, vulnerableRun, secureLint, secureRun,
};
