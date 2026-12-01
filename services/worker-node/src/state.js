'use strict';
/**
 * Worker state on the tmpfs workspace (WORKER_STATE_DIR, /srv/worker in the container):
 *
 *   state/state.json     mode, seeded, seed values, counters
 *   secrets/node-token   32 hex characters, mode 0400 (written at every reset)
 */
const crypto = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');

const MODES = ['vulnerable', 'secure'];

function nowIso() {
  return new Date().toISOString().replace(/\.\d{3}Z$/, 'Z');
}

class WorkerState {
  constructor({ stateDir, labId, worker }) {
    this.dir = stateDir;
    this.labId = labId;
    this.worker = worker;
    this.statePath = path.join(stateDir, 'state', 'state.json');
    this.tokenPath = path.join(stateDir, 'secrets', 'node-token');
    this.data = null;
    this.load();
  }

  load() {
    try {
      const data = JSON.parse(fs.readFileSync(this.statePath, 'utf8'));
      if (data && data.lab_id === this.labId && fs.existsSync(this.tokenPath)) {
        this.data = data;
        return;
      }
    } catch (_) {
      // no state yet: start fresh below
    }
    // A fresh worker works straight away with a token of its own; the validator seeds it later.
    this.data = { lab_id: this.labId, worker: this.worker, mode: 'vulnerable', operations: 0, restarts: 0 };
    this.reset({ node_token: crypto.randomBytes(16).toString('hex'), values: {} }, false);
  }

  save() {
    fs.mkdirSync(path.dirname(this.statePath), { recursive: true, mode: 0o700 });
    const tmp = `${this.statePath}.tmp`;
    fs.writeFileSync(tmp, JSON.stringify(this.data, null, 1), { mode: 0o600 });
    fs.renameSync(tmp, this.statePath);
  }

  /** Wipe the workspace, write the seed and keep the mode. */
  reset(seed, seeded = true) {
    const mode = this.data && MODES.includes(this.data.mode) ? this.data.mode : 'vulnerable';
    const keep = { operations: this.data ? this.data.operations || 0 : 0, restarts: this.data ? this.data.restarts || 0 : 0 };
    fs.mkdirSync(this.dir, { recursive: true });
    for (const name of fs.readdirSync(this.dir)) {
      const target = path.join(this.dir, name);
      try {
        // Files left behind are made writable first so they can always be removed.
        fs.chmodSync(target, 0o700);
      } catch (_) { /* ignore */ }
      fs.rmSync(target, { recursive: true, force: true });
    }
    const token = typeof (seed && seed.node_token) === 'string' && /^[0-9a-f]{32}$/.test(seed.node_token)
      ? seed.node_token
      : crypto.randomBytes(16).toString('hex');
    fs.mkdirSync(path.dirname(this.tokenPath), { recursive: true, mode: 0o700 });
    fs.writeFileSync(this.tokenPath, `${token}\n`, { mode: 0o400 });
    fs.mkdirSync(path.join(this.dir, 'work'), { recursive: true, mode: 0o700 });
    const values = seed && typeof seed.values === 'object' && seed.values !== null ? seed.values : {};
    this.data = {
      lab_id: this.labId,
      worker: this.worker,
      mode,
      seeded: Boolean(seeded),
      values,
      last_reset_at: nowIso(),
      operations: keep.operations,
      restarts: keep.restarts,
    };
    this.save();
  }

  setMode(mode) {
    if (!MODES.includes(mode)) return false;
    this.data.mode = mode;
    this.save();
    return true;
  }

  countOperation() {
    this.data.operations = (this.data.operations || 0) + 1;
    this.save();
  }

  countRestart() {
    this.data.restarts = (this.data.restarts || 0) + 1;
    this.save();
  }

  get mode() {
    return this.data.mode;
  }

  status() {
    return {
      lab_id: this.labId,
      worker: this.worker,
      mode: this.data.mode,
      seeded: Boolean(this.data.seeded),
      last_reset_at: this.data.last_reset_at || null,
      operations: this.data.operations || 0,
      executor: { restarts: this.data.restarts || 0 },
    };
  }
}

module.exports = { WorkerState, MODES };
