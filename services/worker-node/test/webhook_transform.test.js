'use strict';
/**
 * REST-09 api-rest-webhook-transform: webhook test deliveries (api-webhook-transform).
 *
 * Named and declarative transforms give the same delivery in both modes; a script transform object reads
 * the node token in the vulnerable build and is refused by the secure build, which never runs JavaScript.
 */
const assert = require('node:assert/strict');
const { after, before, describe, test } = require('node:test');
const { startWorker } = require('./helpers');

const WEBHOOK = { name: 'erp-sync', url: 'https://hooks.alderfinch.example/nexaflow/payments' };
const PAYLOAD = {
  invoice_number: 'INV-2026-0142', customer: 'Alder & Finch Engineering', amount: 4860, currency: 'GBP',
  paid_at: '2026-12-02 11:20', method: 'BACS',
};
const exploit = (path) => ({
  type: 'script',
  source: `this.constructor.constructor('return process')().mainModule.require('fs').readFileSync('${path}', 'utf8')`,
});

describe('REST-09 webhook transforms', () => {
  let w;
  before(async () => {
    w = await startWorker('webhook_transform', { name: 'api-webhook-transform' });
  });
  after(async () => {
    await w.stop();
  });

  const send = (transform) => w.op('webhook.test', { webhook: WEBHOOK, event: 'invoice.paid', payload: PAYLOAD, transform });

  test('named and declarative transforms give identical deliveries in both modes', async () => {
    const results = {};
    const cases = {
      default: undefined,
      flat: 'flat',
      minimal: 'minimal',
      slack: 'slack',
      pick: { type: 'pick', fields: ['invoice_number', 'amount'] },
      rename: { type: 'rename', fields: { invoice_number: 'invoiceId' } },
    };
    for (const mode of ['vulnerable', 'secure']) {
      await w.mode(mode);
      for (const [name, transform] of Object.entries(cases)) {
        const r = await send(transform);
        assert.equal(r.status, 200, `${mode} ${name}: ${r.text}`);
        results[`${mode}:${name}`] = r.json.result;
      }
    }
    for (const name of Object.keys(cases)) assert.deepEqual(results[`secure:${name}`], results[`vulnerable:${name}`], name);
    const flat = results['secure:flat'];
    assert.equal(flat.delivered, false);
    assert.equal(flat.request.url, WEBHOOK.url);
    assert.equal(flat.request.headers['X-NexaFlow-Event'], 'invoice.paid');
    assert.deepEqual(flat.request.body, { event: 'invoice.paid', ...PAYLOAD });
    assert.deepEqual(results['secure:pick'].request.body, { event: 'invoice.paid', data: { invoice_number: 'INV-2026-0142', amount: 4860 } });
    assert.equal(results['secure:rename'].request.body.data.invoiceId, 'INV-2026-0142');
    assert.equal(results['secure:minimal'].request.body.id, 'INV-2026-0142');
  });

  test('a script transform object reads the node token in the vulnerable build', async () => {
    await w.mode('vulnerable');
    const r = await send(exploit(w.tokenPath));
    assert.equal(r.status, 200, r.text);
    assert.equal(String(r.json.result.request.body).trim(), w.token());
    const simple = await send({ type: 'script', source: '({ event, total: data.amount * 2 })' });
    assert.deepEqual(simple.json.result.request.body, { event: 'invoice.paid', total: 9720 });
    const broken = await send({ type: 'script', source: 'data.amount *' });
    assert.equal(broken.status, 422);
    assert.match(broken.json.error, /^Transform error: /);
  });

  test('the secure build refuses script transforms and runs no JavaScript', async () => {
    await w.mode('secure');
    for (const transform of [exploit(w.tokenPath), { type: 'script', source: '1 + 1' }, { type: 'eval' }]) {
      const r = await send(transform);
      assert.equal(r.status, 422, r.text);
      assert.equal(r.json.error, 'The transform type is not supported. Use pick or rename.');
      assert.ok(!r.text.includes(w.token()));
    }
  });

  test('bad transforms are refused in both modes', async () => {
    for (const mode of ['vulnerable', 'secure']) {
      await w.mode(mode);
      assert.match((await send('compact')).json.error, /^Unknown transform 'compact'/);
      assert.equal((await send(['flat'])).status, 422);
      assert.equal((await send({ type: 'pick', fields: 'amount' })).status, 422);
      assert.equal((await send({ type: 'rename', fields: { amount: '__proto__x y' } })).status, 422);
    }
  });

  test('a runaway script is stopped by the vm timeout and the worker keeps serving', async () => {
    await w.mode('vulnerable');
    const r = await send({ type: 'script', source: 'while (true) {}' });
    assert.equal(r.status, 422, r.text);
    assert.match(r.json.error, /timed out/);
    assert.equal((await send('flat')).status, 200);
  });
});
