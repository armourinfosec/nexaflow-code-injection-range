'use strict';
/** Worker contract: authentication, routes, state, reset, mode and the isolation self-report. */
const assert = require('node:assert/strict');
const fs = require('node:fs');
const { after, before, describe, test } = require('node:test');
const { startWorker } = require('./helpers');

describe('worker contract (rules-forms)', () => {
  let w;
  before(async () => {
    w = await startWorker('validation_rule', { name: 'rules-forms' });
  });
  after(async () => {
    await w.stop();
  });

  test('healthz answers without credentials', async () => {
    const r = await w.call('GET', '/healthz');
    assert.equal(r.status, 200);
    assert.deepEqual(r.json, { ok: true, worker: 'rules-forms', lab_id: 'ci-js-validation-rule' });
  });

  test('operations need the service key', async () => {
    const body = { params: { rule: 'true', value: 'x' } };
    let r = await w.call('POST', '/v1/ops/validation.test', body);
    assert.equal(r.status, 401);
    assert.deepEqual(r.json, { ok: false, error: 'Unauthorized.' });
    r = await w.call('POST', '/v1/ops/validation.test', body, { 'X-NexaFlow-Service-Key': 'wrong' });
    assert.equal(r.status, 401);
  });

  test('unknown operations and routes are 404', async () => {
    let r = await w.op('automation.run', { script: 'log("x")' });
    assert.equal(r.status, 404);
    assert.equal(r.json.error, 'Unknown operation.');
    r = await w.call('GET', '/v1/whatever');
    assert.equal(r.status, 404);
    r = await w.control('GET', 'nothing');
    assert.equal(r.status, 404);
  });

  test('malformed JSON is a 400', async () => {
    const r = await w.call('POST', '/v1/ops/validation.test', '{not json', { 'X-NexaFlow-Service-Key': 'test-service-key' });
    assert.equal(r.status, 400);
  });

  test('the control API needs this worker’s own key', async () => {
    for (const action of ['status', 'info']) {
      let r = await w.call('GET', `/v1/control/${action}`);
      assert.equal(r.status, 401);
      r = await w.control('GET', action, undefined, 'control-key-automation_script');
      assert.equal(r.status, 401, 'another worker’s key must be refused');
    }
    const r = await w.control('POST', 'mode', { mode: 'secure' }, 'test-service-key');
    assert.equal(r.status, 401, 'the service key is not a control key');
  });

  test('a fresh worker is vulnerable, unseeded and already has a token', async () => {
    const r = await w.control('GET', 'status');
    assert.equal(r.status, 200);
    assert.equal(r.json.lab_id, 'ci-js-validation-rule');
    assert.equal(r.json.worker, 'rules-forms');
    assert.equal(r.json.mode, 'vulnerable');
    assert.equal(r.json.seeded, false);
    assert.equal(typeof r.json.operations, 'number');
    assert.equal(typeof r.json.executor.restarts, 'number');
    assert.match(w.token(), /^[0-9a-f]{32}$/);
  });

  test('reset writes the seed (token mode 0400), wipes the workspace and keeps the mode', async () => {
    await w.mode('secure');
    fs.writeFileSync(`${w.stateDir}/work/left-behind.txt`, 'x');
    const token = '0123456789abcdef0123456789abcdef';
    const r = await w.control('POST', 'reset', { seed: { node_token: token, values: { colour: 'teal' } } });
    assert.equal(r.status, 200);
    assert.equal(r.json.seeded, true);
    assert.equal(r.json.mode, 'secure');
    assert.ok(r.json.last_reset_at);
    assert.equal(w.token(), token);
    assert.equal(fs.statSync(w.tokenPath).mode & 0o777, 0o400);
    assert.equal(fs.existsSync(`${w.stateDir}/work/left-behind.txt`), false);
    const saved = JSON.parse(fs.readFileSync(`${w.stateDir}/state/state.json`, 'utf8'));
    assert.deepEqual(saved.values, { colour: 'teal' });
    await w.mode('vulnerable');
  });

  test('mode accepts only vulnerable or secure', async () => {
    let r = await w.control('POST', 'mode', { mode: 'secure' });
    assert.equal(r.status, 200);
    assert.equal(r.json.mode, 'secure');
    r = await w.control('POST', 'mode', { mode: 'off' });
    assert.equal(r.status, 400);
    r = await w.control('POST', 'mode', { mode: 'vulnerable' });
    assert.equal(r.json.mode, 'vulnerable');
  });

  test('info reports the isolation facts', async () => {
    const r = await w.control('GET', 'info');
    assert.equal(r.status, 200);
    const i = r.json;
    for (const key of ['worker', 'runtime', 'uid', 'gid', 'read_only_root', 'cap_eff', 'no_new_privs', 'seccomp',
      'pids_max', 'memory_max', 'cpu_max', 'docker_socket', 'internet_reachable', 'metadata_reachable',
      'host_reachable', 'external_dns']) {
      assert.ok(key in i, `info.${key} is missing`);
    }
    assert.match(i.runtime, /^Node\.js v\d+\./);
    assert.equal(typeof i.docker_socket, 'boolean');
    if (process.env.NF_EXPECT_ISOLATED === '1') {
      assert.equal(i.docker_socket, false);
      // Run in the container with --network none --read-only --cap-drop ALL --user 10001.
      assert.match(i.runtime, /^Node\.js v22\./);
      assert.equal(i.uid, 10001);
      assert.equal(i.gid, 10001);
      assert.equal(i.read_only_root, true);
      assert.equal(i.cap_eff, '0000000000000000');
      assert.equal(i.no_new_privs, true);
      assert.equal(i.internet_reachable, false);
      assert.equal(i.metadata_reachable, false);
      assert.equal(i.host_reachable, false);
      assert.equal(i.external_dns, false);
    }
  });
});
