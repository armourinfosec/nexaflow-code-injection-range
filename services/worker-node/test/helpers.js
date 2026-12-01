'use strict';
/**
 * Test helpers: start a real worker (src/server.js) as a child process and talk to it over HTTP,
 * exactly as NexaFlow and the validator do.
 *
 * In the container the tests use NF_TEST_STATE_DIR=/srv/worker, so the exploit payloads read the same
 * path as in the walkthroughs (/srv/worker/secrets/node-token). Elsewhere a temporary directory is used.
 */
const fs = require('node:fs');
const net = require('node:net');
const os = require('node:os');
const path = require('node:path');
const { spawn } = require('node:child_process');

const SERVICE_KEY = 'test-service-key';

function freePort() {
  return new Promise((resolve, reject) => {
    const srv = net.createServer();
    srv.listen(0, '127.0.0.1', () => {
      const { port } = srv.address();
      srv.close(() => resolve(port));
    });
    srv.on('error', reject);
  });
}

function stateDirectory() {
  const fixed = process.env.NF_TEST_STATE_DIR;
  if (fixed) {
    fs.mkdirSync(fixed, { recursive: true });
    // Every test file starts from an empty workspace, like a freshly created container.
    for (const name of fs.readdirSync(fixed)) fs.rmSync(path.join(fixed, name), { recursive: true, force: true });
    return fixed;
  }
  return fs.mkdtempSync(path.join(os.tmpdir(), 'nf-worker-'));
}

async function startWorker(labModule, { name = `test-${labModule}` } = {}) {
  const stateDir = stateDirectory();
  const port = await freePort();
  const controlKey = `control-key-${labModule}`;
  const proc = spawn(process.execPath, [path.join(__dirname, '..', 'src', 'server.js')], {
    env: {
      PATH: process.env.PATH,
      PORT: String(port),
      WORKER_NAME: name,
      LAB_MODULE: labModule,
      SERVICE_KEY,
      WORKER_CONTROL_KEY: controlKey,
      WORKER_STATE_DIR: stateDir,
    },
    stdio: ['ignore', 'ignore', 'inherit'],
  });
  const url = `http://127.0.0.1:${port}`;
  const deadline = Date.now() + 15000;
  for (;;) {
    try {
      const r = await fetch(`${url}/healthz`);
      if (r.ok) break;
    } catch (_) { /* not up yet */ }
    if (Date.now() > deadline) throw new Error('worker did not start');
    await new Promise((r) => setTimeout(r, 100));
  }

  async function call(method, route, body, headers = {}) {
    const started = Date.now();
    const r = await fetch(`${url}${route}`, {
      method,
      headers: { 'Content-Type': 'application/json', ...headers },
      body: body === undefined ? undefined : (typeof body === 'string' ? body : JSON.stringify(body)),
    });
    const text = await r.text();
    let json = null;
    try {
      json = JSON.parse(text);
    } catch (_) { /* not JSON */ }
    return { status: r.status, json, text, ms: Date.now() - started };
  }

  const worker = {
    url,
    stateDir,
    controlKey,
    tokenPath: path.join(stateDir, 'secrets', 'node-token'),
    token: () => fs.readFileSync(path.join(stateDir, 'secrets', 'node-token'), 'utf8').trim(),
    call,
    op: (operation, params, context = { actor: 'priya.raman', request_ref: 'TEST', trigger: 'interactive' }) => call(
      'POST', `/v1/ops/${operation}`, { params, context }, { 'X-NexaFlow-Service-Key': SERVICE_KEY },
    ),
    control: (method, action, body, key = controlKey) => call(
      method, `/v1/control/${action}`, body, { 'X-Worker-Control-Key': key },
    ),
    async mode(mode) {
      const r = await worker.control('POST', 'mode', { mode });
      if (r.status !== 200) throw new Error(`mode switch failed: ${r.text}`);
    },
    async healthy() {
      const r = await call('GET', '/healthz');
      return r.status === 200 && r.json && r.json.ok === true;
    },
    stop() {
      return new Promise((resolve) => {
        if (proc.exitCode !== null) {
          resolve();
          return;
        }
        proc.once('exit', () => resolve());
        proc.kill('SIGTERM');
      });
    },
  };
  return worker;
}

/** Processes currently running whose command line contains `needle` (read from /proc). */
function processesMatching(needle) {
  const found = [];
  for (const pid of fs.readdirSync('/proc').filter((d) => /^\d+$/.test(d))) {
    try {
      const cmd = fs.readFileSync(`/proc/${pid}/cmdline`, 'utf8').replace(/\0/g, ' ');
      if (cmd.includes(needle)) found.push(`${pid}: ${cmd}`);
    } catch (_) { /* exited */ }
  }
  return found;
}

module.exports = { startWorker, processesMatching, SERVICE_KEY };
