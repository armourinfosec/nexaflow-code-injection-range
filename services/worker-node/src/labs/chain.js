'use strict';
/**
 * Per-reset credentials and stored records for the services that issue their own secrets.
 *
 * A service's own credentials (a signing key, a client secret) are derived from the worker's node token, so
 * they change at every reset and cannot be worked out from outside: HMAC-SHA256(node token, label) as hex.
 * Knowing one never reveals the node token or another credential. Records a service keeps between requests
 * (imported automations) live in the worker's state directory, which is wiped at every reset.
 */
const crypto = require('node:crypto');
const fs = require('node:fs');
const path = require('node:path');

function nodeToken(stateDir) {
  return fs.readFileSync(path.join(stateDir, 'secrets', 'node-token'), 'ascii').trim();
}

/** A credential of this service for the current reset (hex, `length` characters). */
function derive(stateDir, label, length = 24) {
  return crypto.createHmac('sha256', nodeToken(stateDir)).update(label).digest('hex').slice(0, length);
}

function sign(key, body) {
  return crypto.createHmac('sha256', key).update(String(body), 'utf8').digest('hex');
}

/** Constant-time comparison of a presented credential with the expected one. */
function same(supplied, expected) {
  if (typeof supplied !== 'string' || !expected) return false;
  const a = Buffer.from(supplied.trim(), 'utf8');
  const b = Buffer.from(expected, 'utf8');
  return a.length === b.length && crypto.timingSafeEqual(a, b);
}

const SLEEP = new Int32Array(new SharedArrayBuffer(4));
const STALE_LOCK_MS = 5000;

/** A small JSON list of records in the worker's state directory, safe across concurrent executors. */
class RecordStore {
  constructor(stateDir, name, prefix, limit = 50) {
    this.dir = path.join(stateDir, 'records');
    this.file = path.join(this.dir, `${name}.json`);
    this.lock = path.join(this.dir, `${name}.lock`);
    this.prefix = prefix;
    this.limit = limit;
  }

  withLock(fn) {
    fs.mkdirSync(this.dir, { recursive: true, mode: 0o700 });
    for (let i = 0; ; i += 1) {
      try {
        fs.mkdirSync(this.lock);
        break;
      } catch (err) {
        if (err.code !== 'EEXIST') throw err;
        if (this.stale()) {
          // Holders keep the lock for a file read or write; one older than that was left by a killed executor.
          fs.rmSync(this.lock, { recursive: true, force: true });
          continue;
        }
        if (i > 200) throw err;
        Atomics.wait(SLEEP, 0, 0, 10);
      }
    }
    try {
      return fn();
    } finally {
      fs.rmSync(this.lock, { recursive: true, force: true });
    }
  }

  stale() {
    try {
      return Date.now() - fs.statSync(this.lock).mtimeMs > STALE_LOCK_MS;
    } catch (_) {
      return false;
    }
  }

  read() {
    try {
      const data = JSON.parse(fs.readFileSync(this.file, 'utf8'));
      return Array.isArray(data) ? data.filter((r) => r && typeof r === 'object') : [];
    } catch (_) {
      return [];
    }
  }

  all() {
    return this.withLock(() => this.read());
  }

  get(id) {
    return this.all().find((r) => r.id === id) || null;
  }

  add(record) {
    return this.withLock(() => {
      const stored = { id: `${this.prefix}${crypto.randomBytes(4).toString('hex')}`, ...record };
      const records = [...this.read(), stored].slice(-this.limit);
      const tmp = `${this.file}.tmp`;
      fs.writeFileSync(tmp, JSON.stringify(records), { mode: 0o600 });
      fs.renameSync(tmp, this.file);
      return stored;
    });
  }
}

module.exports = { nodeToken, derive, sign, same, RecordStore };
