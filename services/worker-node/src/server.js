'use strict';
/**
 * NexaFlow evaluation worker (Node.js): supervisor process.
 *
 *   GET  /healthz                 liveness
 *   POST /v1/ops/<operation>      X-NexaFlow-Service-Key   business operations (web, jobs)
 *   GET  /v1/control/status       X-Worker-Control-Key     lab state (validator)
 *   POST /v1/control/reset        X-Worker-Control-Key     {"seed": {"node_token", "values"}}
 *   POST /v1/control/mode         X-Worker-Control-Key     {"mode": "vulnerable" | "secure"}
 *   GET  /v1/control/info         X-Worker-Control-Key     isolation self-report
 *
 * The supervisor never evaluates anything itself: every operation runs in a fresh executor child
 * process (src/executor.js) with a small heap, a minimal environment, its own process group and a
 * wall-clock budget after which the whole group is killed.
 */
const crypto = require('node:crypto');
const http = require('node:http');
const os = require('node:os');
const path = require('node:path');
const { fork } = require('node:child_process');
const { WorkerState } = require('./state');
const info = require('./info');

const WORKER_NAME = process.env.WORKER_NAME || os.hostname();
const LAB_MODULE = process.env.LAB_MODULE || '';
const STATE_DIR = process.env.WORKER_STATE_DIR || '/srv/worker';
const PORT = Number(process.env.PORT || 8700);
const SERVICE_KEY = process.env.SERVICE_KEY || '';
const CONTROL_KEY = process.env.WORKER_CONTROL_KEY || '';
const EXECUTOR = path.join(__dirname, 'executor.js');
const MAX_BODY = 512 * 1024;
const MAX_OUTPUT = 64 * 1024;
const MAX_RUNNING = 2;
const MAX_WAITING = 16;

if (!/^[a-z_]+$/.test(LAB_MODULE)) {
  console.error('LAB_MODULE is not set');
  process.exit(2);
}
// eslint-disable-next-line import/no-dynamic-require
const lab = require(`./labs/${LAB_MODULE}.js`);
const state = new WorkerState({ stateDir: STATE_DIR, labId: lab.LAB_ID, worker: WORKER_NAME });

function log(line) {
  process.stdout.write(`${new Date().toISOString()} ${WORKER_NAME} ${line}\n`);
}

function digest(value) {
  return crypto.createHash('sha256').update(String(value)).digest();
}

function keyMatches(supplied, expected) {
  return Boolean(expected) && typeof supplied === 'string'
    && crypto.timingSafeEqual(digest(supplied), digest(expected));
}

// ------------------------------------------------------------------ executor
let running = 0;
const waiting = [];

function acquire() {
  if (running < MAX_RUNNING) {
    running += 1;
    return Promise.resolve();
  }
  if (waiting.length >= MAX_WAITING) return Promise.reject(new Error('busy'));
  return new Promise((resolve) => waiting.push(resolve));
}

function release() {
  const next = waiting.shift();
  if (next) next();
  else running -= 1;
}

function killGroup(child) {
  try {
    process.kill(-child.pid, 'SIGKILL');
  } catch (_) {
    try {
      child.kill('SIGKILL');
    } catch (__) { /* already gone */ }
  }
}

/** Run one evaluation in a fresh executor process. */
function execute(fnName, params, context, budgetMs, mode) {
  return new Promise((resolve) => {
    const execArgv = ['--max-old-space-size=64', '--v8-pool-size=1'];
    // Defence in depth for the hardened implementation: string-to-code is switched off entirely.
    if (mode === 'secure') execArgv.push('--disallow-code-generation-from-strings');
    let child;
    try {
      child = fork(EXECUTOR, [], {
        execArgv,
        cwd: os.tmpdir(),
        detached: true,
        serialization: 'json',
        stdio: ['ignore', 'ignore', 'ignore', 'ipc'],
        env: {
          PATH: process.env.PATH || '/usr/local/bin:/usr/bin:/bin',
          HOME: os.tmpdir(),
          LANG: 'C.UTF-8',
          NODE_ENV: 'production',
          UV_THREADPOOL_SIZE: '2',
        },
      });
    } catch (err) {
      resolve({ kind: 'crash' });
      return;
    }
    let settled = false;
    const settle = (outcome) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      // Whatever happens, nothing started by the evaluation survives it.
      setTimeout(() => killGroup(child), outcome.kind === 'timeout' ? 0 : 250).unref();
      resolve(outcome);
    };
    const timer = setTimeout(() => {
      killGroup(child);
      settle({ kind: 'timeout' });
    }, budgetMs);
    child.once('message', (msg) => {
      if (msg && msg.ok === true) settle({ kind: 'ok', result: msg.result });
      else if (msg && msg.user === true) settle({ kind: 'user', message: String(msg.message || '') });
      else settle({ kind: 'crash' });
    });
    child.once('exit', () => settle({ kind: 'crash' }));
    child.once('error', () => settle({ kind: 'crash' }));
    try {
      child.send({ module: LAB_MODULE, fn: fnName, params, context, stateDir: STATE_DIR });
    } catch (_) {
      killGroup(child);
      settle({ kind: 'crash' });
    }
  });
}

// ------------------------------------------------------------------ HTTP
function send(res, status, body) {
  const text = JSON.stringify(body);
  res.writeHead(status, {
    'Content-Type': 'application/json; charset=utf-8',
    'Content-Length': Buffer.byteLength(text),
    'Cache-Control': 'no-store',
  });
  res.end(text);
}

function readJson(req) {
  return new Promise((resolve, reject) => {
    const chunks = [];
    let size = 0;
    req.on('data', (chunk) => {
      size += chunk.length;
      if (size > MAX_BODY) {
        reject(Object.assign(new Error('too large'), { status: 413 }));
        req.destroy();
        return;
      }
      chunks.push(chunk);
    });
    req.on('end', () => {
      if (!chunks.length) {
        resolve({});
        return;
      }
      try {
        const value = JSON.parse(Buffer.concat(chunks).toString('utf8'));
        resolve(value && typeof value === 'object' && !Array.isArray(value) ? value : {});
      } catch (_) {
        reject(Object.assign(new Error('bad json'), { status: 400 }));
      }
    });
    req.on('error', reject);
  });
}

async function runOperation(req, res, operation) {
  if (!keyMatches(req.headers['x-nexaflow-service-key'], SERVICE_KEY)) {
    send(res, 401, { ok: false, error: 'Unauthorized.' });
    return;
  }
  const spec = Object.prototype.hasOwnProperty.call(lab.OPERATIONS, operation) ? lab.OPERATIONS[operation] : null;
  if (!spec) {
    send(res, 404, { ok: false, error: 'Unknown operation.' });
    return;
  }
  const body = await readJson(req);
  const params = body.params && typeof body.params === 'object' && !Array.isArray(body.params) ? body.params : {};
  const context = body.context && typeof body.context === 'object' ? body.context : {};
  const { mode } = state;
  const fnName = mode === 'secure' ? spec.secure : spec.vulnerable;
  try {
    await acquire();
  } catch (_) {
    send(res, 500, { ok: false, mode, error: 'The service could not complete the request.' });
    return;
  }
  const started = process.hrtime.bigint();
  let outcome;
  try {
    outcome = await execute(fnName, params, context, spec.budgetMs, mode);
  } finally {
    release();
  }
  const elapsed = Number((process.hrtime.bigint() - started) / 1000000n);
  state.countOperation();
  let status;
  let payload;
  if (outcome.kind === 'ok') {
    status = 200;
    payload = { ok: true, mode, result: outcome.result, elapsed_ms: elapsed };
    if (JSON.stringify(payload).length > MAX_OUTPUT) {
      status = 500;
      payload = { ok: false, mode, error: 'The result is too large to display.', elapsed_ms: elapsed };
    }
  } else if (outcome.kind === 'user') {
    status = 422;
    payload = { ok: false, mode, error: outcome.message.slice(0, 4000), elapsed_ms: elapsed };
  } else if (outcome.kind === 'timeout') {
    state.countRestart();
    status = 504;
    payload = { ok: false, mode, error: 'The request took too long to process.', timeout: true, elapsed_ms: elapsed };
  } else {
    state.countRestart();
    status = 500;
    payload = { ok: false, mode, error: 'The service could not complete the request.', elapsed_ms: elapsed };
  }
  log(`op=${operation} mode=${mode} status=${status} ms=${elapsed} actor=${String(context.actor || '-').slice(0, 64)}`);
  send(res, status, payload);
}

async function control(req, res, action) {
  if (!keyMatches(req.headers['x-worker-control-key'], CONTROL_KEY)) {
    send(res, 401, { ok: false, error: 'Unauthorized.' });
    return;
  }
  if (action === 'status' && req.method === 'GET') {
    send(res, 200, state.status());
    return;
  }
  if (action === 'info' && req.method === 'GET') {
    send(res, 200, await info.collect(WORKER_NAME));
    return;
  }
  if (action === 'reset' && req.method === 'POST') {
    const body = await readJson(req);
    state.reset(body.seed && typeof body.seed === 'object' ? body.seed : {}, true);
    log('control=reset');
    send(res, 200, state.status());
    return;
  }
  if (action === 'mode' && req.method === 'POST') {
    const body = await readJson(req);
    if (!state.setMode(String(body.mode || ''))) {
      send(res, 400, { ok: false, error: "Mode must be 'vulnerable' or 'secure'." });
      return;
    }
    // Executors are per evaluation, so the next one already starts fresh in the new mode.
    log(`control=mode mode=${state.mode}`);
    send(res, 200, state.status());
    return;
  }
  send(res, 404, { ok: false, error: 'Not found.' });
}

const server = http.createServer(async (req, res) => {
  const url = new URL(req.url, 'http://worker');
  try {
    if (url.pathname === '/healthz' && req.method === 'GET') {
      send(res, 200, { ok: true, worker: WORKER_NAME, lab_id: lab.LAB_ID });
      return;
    }
    const op = /^\/v1\/ops\/([A-Za-z0-9_.-]{1,64})$/.exec(url.pathname);
    if (op && req.method === 'POST') {
      await runOperation(req, res, op[1]);
      return;
    }
    const ctl = /^\/v1\/control\/([a-z]+)$/.exec(url.pathname);
    if (ctl) {
      await control(req, res, ctl[1]);
      return;
    }
    send(res, 404, { ok: false, error: 'Not found.' });
  } catch (err) {
    if (res.headersSent) return;
    const status = err && err.status ? err.status : 500;
    send(res, status, {
      ok: false,
      error: status === 413 ? 'The request is too large.' : status === 400
        ? 'The request could not be processed.' : 'The service could not complete the request.',
    });
  }
});

server.requestTimeout = 30000;
server.headersTimeout = 10000;
server.listen(PORT, '0.0.0.0', () => {
  log(`listening on :${PORT} lab=${lab.LAB_ID} mode=${state.mode}`);
});

function shutdown() {
  server.close(() => process.exit(0));
  setTimeout(() => process.exit(0), 2000).unref();
}
process.on('SIGTERM', shutdown);
process.on('SIGINT', shutdown);
