'use strict';
/**
 * Executor: a short-lived child process that runs exactly one evaluation and exits.
 *
 * The supervisor forks it with a small heap (--max-old-space-size=64), a minimal environment and its
 * own process group, sends one job over IPC and kills the whole group when the wall-clock budget runs
 * out. Nothing the evaluation does can outlive this process.
 */
const path = require('node:path');

const MODULE_NAME = /^[a-z_]+$/;

function reply(message) {
  try {
    process.send(message, () => process.exit(0));
  } catch (_) {
    process.exit(1);
  }
}

process.once('message', (job) => {
  let message;
  try {
    if (!job || !MODULE_NAME.test(String(job.module))) throw new Error('invalid job');
    // eslint-disable-next-line global-require, import/no-dynamic-require
    const lab = require(path.join(__dirname, 'labs', `${job.module}.js`));
    const fn = lab[job.fn];
    if (typeof fn !== 'function') throw new Error('invalid job');
    // Labs that keep records or derive per-reset secrets get the worker's state directory as a third argument.
    const worker = { stateDir: typeof job.stateDir === 'string' ? job.stateDir : '/srv/worker' };
    const result = fn(job.params && typeof job.params === 'object' ? job.params : {}, job.context || {}, worker);
    message = { ok: true, result };
  } catch (err) {
    const userFacing = Boolean(err && err.userFacing);
    let text = 'error';
    try {
      text = String(err && err.message);
    } catch (_) { /* ignore */ }
    message = { ok: false, user: userFacing, message: userFacing ? text : '' };
  }
  try {
    // Make sure the result can cross the IPC channel as JSON.
    JSON.stringify(message);
  } catch (_) {
    message = { ok: false, user: false, message: '' };
  }
  reply(message);
});
