'use strict';
/**
 * SOAP-08 api-soap-transform-steps: transform pipelines of the SOAP AutomationService (api-soap-transform).
 *
 * Declarative steps (map, set, pick) give the same record in both modes; a script step reads the node token in
 * the vulnerable build and is refused by the secure build, which never runs JavaScript.
 */
const assert = require('node:assert/strict');
const { after, before, describe, test } = require('node:test');
const { startWorker } = require('./helpers');

const RECORD = {
  invoice_number: 'INV-2026-0142', customer: 'Alder & Finch Engineering', amount: 4860, currency: 'GBP',
  paid_at: '2026-12-02T11:20:00Z', method: 'BACS',
};
const MAP = { kind: 'map', fields: [{ from: 'invoice_number', to: 'reference' }, { from: 'amount', to: 'value' }] };
const SET = { kind: 'set', fields: [{ name: 'source', value: 'nexaflow' }] };
const PICK = { kind: 'pick', fields: [{ name: 'reference' }, { name: 'value' }, { name: 'source' }] };
const exploit = (path) => ({
  kind: 'script',
  source: `({ token: this.constructor.constructor('return process')().mainModule.require('fs').readFileSync('${path}', 'utf8') })`,
});

describe('SOAP-08 transform steps', () => {
  let w;
  before(async () => {
    w = await startWorker('soap_transform', { name: 'api-soap-transform' });
  });
  after(async () => {
    await w.stop();
  });

  const run = (steps, event = 'invoice.paid') => w.op('api.soap.transform', { event, record: RECORD, steps });

  test('declarative steps give identical records in both modes', async () => {
    const results = {};
    const cases = { map: [MAP], set: [SET], pipeline: [MAP, SET, PICK] };
    for (const mode of ['vulnerable', 'secure']) {
      await w.mode(mode);
      for (const [name, steps] of Object.entries(cases)) {
        const r = await run(steps);
        assert.equal(r.status, 200, `${mode} ${name}: ${r.text}`);
        results[`${mode}:${name}`] = r.json.result;
      }
    }
    for (const name of Object.keys(cases)) assert.deepEqual(results[`secure:${name}`], results[`vulnerable:${name}`], name);
    assert.deepEqual(results['secure:pipeline'], {
      event: 'invoice.paid', record: { reference: 'INV-2026-0142', value: 4860, source: 'nexaflow' }, steps_applied: 3,
    });
    assert.equal(results['secure:map'].record.reference, 'INV-2026-0142');
    assert.equal(results['secure:set'].record.customer, 'Alder & Finch Engineering');
  });

  test('a script step reads the node token in the vulnerable build', async () => {
    await w.mode('vulnerable');
    const r = await run([MAP, exploit(w.tokenPath)]);
    assert.equal(r.status, 200, r.text);
    assert.equal(String(r.json.result.record.token).trim(), w.token());
    const simple = await run([MAP, { kind: 'script', source: '({ ...record, gross: record.value * 1.2, event })' }]);
    assert.equal(simple.json.result.record.gross, 5832);
    assert.equal(simple.json.result.record.event, 'invoice.paid');
    const broken = await run([{ kind: 'script', source: 'record.amount *' }]);
    assert.equal(broken.status, 422);
    assert.match(broken.json.error, /^Transform error in step 1: /);
    const scalar = await run([{ kind: 'script', source: 'record.amount' }]);
    assert.equal(scalar.json.error, 'Step 1: a script step must return the record (an object).');
  });

  test('the secure build refuses script steps and runs no JavaScript', async () => {
    await w.mode('secure');
    for (const steps of [[exploit(w.tokenPath)], [MAP, { kind: 'script', source: '({ a: 1 })' }]]) {
      const r = await run(steps);
      assert.equal(r.status, 422, r.text);
      assert.match(r.json.error, /^Step \d: script steps are not supported\. Use map, set or pick\.$/);
      assert.ok(!r.text.includes(w.token()));
    }
  });

  test('bad steps are refused in both modes', async () => {
    for (const mode of ['vulnerable', 'secure']) {
      await w.mode(mode);
      assert.equal((await run([])).status, 422);
      assert.equal((await run('map')).status, 422);
      assert.match((await run([{ kind: 'eval' }])).json.error, /^Step 1: the kind must be map, set, pick or script\.$/);
      assert.equal((await run([{ kind: 'pick', fields: 'amount' }])).status, 422);
      assert.equal((await run([{ kind: 'map', fields: [{ from: 'amount', to: '__proto__' }] }])).status, 422);
      assert.equal((await run(Array(21).fill(SET))).status, 422);
    }
  });

  test('a runaway script is stopped by the vm timeout and the worker keeps serving', async () => {
    await w.mode('vulnerable');
    const r = await run([{ kind: 'script', source: 'while (true) {}' }]);
    assert.equal(r.status, 422, r.text);
    assert.match(r.json.error, /timed out/);
    assert.equal((await run([MAP])).status, 200);
  });
});
