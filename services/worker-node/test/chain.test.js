'use strict';
/**
 * The record store shared by the REST-VH-04 and REST-INS-04 services (src/labs/chain.js).
 *
 * Its lock is a directory. An executor killed while holding it (a timeout, a crash) must not leave the store
 * locked until the next reset: a lock older than a few seconds is taken over.
 */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { describe, test } = require('node:test');
const { RecordStore } = require('../src/labs/chain');

function store() {
  // In the container the state tmpfs, like the services' own records (/tmp may hold an earlier test's core file).
  const base = process.env.NF_TEST_STATE_DIR || os.tmpdir();
  fs.mkdirSync(base, { recursive: true });
  const dir = fs.mkdtempSync(path.join(base, 'nf-chain-'));
  return { dir, records: new RecordStore(dir, 'automations', 'imp_') };
}

describe('RecordStore', () => {
  test('adds and reads records with the prefix', () => {
    const { dir, records } = store();
    const saved = records.add({ name: 'Paid invoices' });
    assert.match(saved.id, /^imp_[0-9a-f]+$/);
    assert.deepEqual(records.all().map((r) => r.name), ['Paid invoices']);
    assert.equal(records.get(saved.id).name, 'Paid invoices');
    assert.equal(fs.existsSync(path.join(dir, 'records', 'automations.lock')), false);
  });

  test('takes over a lock left behind by a killed executor', () => {
    const { dir, records } = store();
    const lock = path.join(dir, 'records', 'automations.lock');
    fs.mkdirSync(lock, { recursive: true });
    const old = new Date(Date.now() - 60_000);
    fs.utimesSync(lock, old, old);
    const started = Date.now();
    const saved = records.add({ name: 'After a crash' });
    assert.equal(records.get(saved.id).name, 'After a crash');
    assert.ok(Date.now() - started < 1000, 'the stale lock is taken over at once');
    assert.equal(fs.existsSync(lock), false);
  });

  test('still waits for a lock that is in use', () => {
    const { dir, records } = store();
    const lock = path.join(dir, 'records', 'automations.lock');
    fs.mkdirSync(lock, { recursive: true });
    assert.throws(() => records.all(), { code: 'EEXIST' });
    assert.equal(fs.existsSync(lock), true, 'a fresh lock is left to its holder');
  });
});
