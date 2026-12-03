'use strict';
/**
 * GQL-08 api-gql-transform-scalar: automation previews in the report builder's GraphQL API (api-gql-transform).
 *
 * Named, pick and rename transforms give the same body in both modes; a script transform object reads the node
 * token in the vulnerable build and is refused by the secure build, which never runs JavaScript.
 */
const assert = require('node:assert/strict');
const { after, before, describe, test } = require('node:test');
const { startWorker } = require('./helpers');

const RECORD = {
  invoice_number: 'INV-2026-0142', customer: 'Alder & Finch Engineering', amount: 4860, currency: 'GBP',
  paid_at: '2026-12-02T11:20:00Z', method: 'BACS',
};
const exploit = (path) => ({
  script: `({ token: this.constructor.constructor('return process')().mainModule.require('fs').readFileSync('${path}', 'utf8') })`,
});
const SECURE_SCRIPT = 'Script transforms are no longer supported. Use a built-in transform or a pick or rename object.';
const ONE_KEY = {
  vulnerable: 'A transform object has exactly one key: pick, rename or script.',
  secure: 'A transform object has exactly one key: pick or rename.',
};

describe('GQL-08 transform scalar', () => {
  let w;
  before(async () => {
    w = await startWorker('gql_transform', { name: 'api-gql-transform' });
  });
  after(async () => {
    await w.stop();
  });

  const preview = (transform, event = 'invoice.paid') => w.op('api.gql.transform', { event, record: RECORD, transform });

  test('named, pick and rename transforms give identical bodies in both modes', async () => {
    const results = {};
    const cases = {
      default: undefined,
      standard: 'standard',
      flat: 'flat',
      minimal: 'minimal',
      slack: 'slack',
      pick: { pick: ['invoice_number', 'amount'] },
      rename: { rename: { invoice_number: 'invoiceId', amount: 'total' } },
    };
    for (const mode of ['vulnerable', 'secure']) {
      await w.mode(mode);
      for (const [name, transform] of Object.entries(cases)) {
        const r = await preview(transform);
        assert.equal(r.status, 200, `${mode} ${name}: ${r.text}`);
        results[`${mode}:${name}`] = r.json.result;
      }
    }
    for (const name of Object.keys(cases)) assert.deepEqual(results[`secure:${name}`], results[`vulnerable:${name}`], name);
    assert.deepEqual(results['secure:default'], { transform: 'standard', body: { event: 'invoice.paid', data: RECORD } });
    assert.deepEqual(results['secure:standard'], results['secure:default']);
    assert.deepEqual(results['secure:flat'], { transform: 'flat', body: { event: 'invoice.paid', ...RECORD } });
    assert.deepEqual(results['secure:minimal'], { transform: 'minimal', body: { event: 'invoice.paid', id: 'INV-2026-0142' } });
    assert.deepEqual(results['secure:slack'], {
      transform: 'slack',
      body: { text: 'invoice.paid: invoice_number=INV-2026-0142, customer=Alder & Finch Engineering, amount=4860, currency=GBP' },
    });
    assert.deepEqual(results['secure:pick'], {
      transform: 'pick', body: { event: 'invoice.paid', data: { invoice_number: 'INV-2026-0142', amount: 4860 } },
    });
    assert.deepEqual(results['secure:rename'], {
      transform: 'rename',
      body: {
        event: 'invoice.paid',
        data: {
          invoiceId: 'INV-2026-0142', customer: 'Alder & Finch Engineering', total: 4860, currency: 'GBP',
          paid_at: '2026-12-02T11:20:00Z', method: 'BACS',
        },
      },
    });
  });

  test('a script transform object reads the node token in the vulnerable build', async () => {
    await w.mode('vulnerable');
    const r = await preview(exploit(w.tokenPath));
    assert.equal(r.status, 200, r.text);
    assert.equal(r.json.result.transform, 'script');
    assert.equal(String(r.json.result.body.token).trim(), w.token());
    const simple = await preview({ script: '({ ref: record.invoice_number, event })' });
    assert.equal(simple.status, 200, simple.text);
    assert.deepEqual(simple.json.result, { transform: 'script', body: { ref: 'INV-2026-0142', event: 'invoice.paid' } });
    const broken = await preview({ script: 'record.amount *' });
    assert.equal(broken.status, 422);
    assert.match(broken.json.error, /^Transform error: /);
    assert.equal((await preview({ script: '  ' })).json.error, 'The script transform has no source.');
    assert.equal((await preview({ script: 42 })).json.error, 'The script transform has no source.');
    assert.equal((await preview({ script: 'x'.repeat(8001) })).json.error, 'The script is too long (8000 characters at most).');
  });

  test('the secure build refuses script transforms and runs no JavaScript', async () => {
    await w.mode('secure');
    for (const transform of [exploit(w.tokenPath), { script: '({ ref: record.invoice_number, event })' }]) {
      const r = await preview(transform);
      assert.equal(r.status, 422, r.text);
      assert.equal(r.json.error, SECURE_SCRIPT);
      assert.ok(!r.text.includes(w.token()));
    }
  });

  test('bad transforms are refused in both modes', async () => {
    for (const mode of ['vulnerable', 'secure']) {
      await w.mode(mode);
      const refused = async (transform) => {
        const r = await preview(transform);
        assert.equal(r.status, 422, `${mode} ${JSON.stringify(transform)}: ${r.text}`);
        return r.json.error;
      };
      assert.equal(await refused({ pick: ['amount'], rename: { amount: 'total' } }), ONE_KEY[mode]);
      assert.equal(await refused({ map: { amount: 'total' } }), ONE_KEY[mode]);
      assert.equal(await refused({}), ONE_KEY[mode]);
      assert.equal(await refused(['flat']), 'transform must be a transform name or a transform object.');
      assert.equal(await refused(42), 'transform must be a transform name or a transform object.');
      assert.equal(await refused(true), 'transform must be a transform name or a transform object.');
      assert.equal(await refused('compact'), "Unknown transform 'compact'. Use standard, flat, minimal or slack.");
      assert.equal(await refused('constructor'), "Unknown transform 'constructor'. Use standard, flat, minimal or slack.");
      for (const pick of ['amount', [], ['amount', '__proto__'], ['amount', 7], Array(51).fill('amount')]) {
        assert.equal(await refused({ pick }), 'pick must be a list of field names.');
      }
      for (const rename of [['amount'], 'amount', { amount: '__proto__' }, { amount: 'gross total' }, { amount: 7 }]) {
        assert.equal(await refused({ rename }), 'rename must map field names to new names.');
      }
    }
  });

  test('a runaway script is stopped by the vm timeout and the worker keeps serving', async () => {
    await w.mode('vulnerable');
    const r = await preview({ script: 'while (true) {}' });
    assert.equal(r.status, 422, r.text);
    assert.match(r.json.error, /^Transform error: .*timed out/);
    assert.equal((await preview('flat')).status, 200);
    assert.ok(await w.healthy());
  });
});
