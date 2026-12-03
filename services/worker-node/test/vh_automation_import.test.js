'use strict';
/**
 * REST-VH-04 api-rest-vh-automation-import: imported automations and their dry runs (api-vh-automation).
 *
 * Declarative steps behave the same in both modes. In the vulnerable build a script step runs in a hardened
 * vm context (no prototype, no code generation, a keyword filter, helpers whose constructors are hidden), but
 * the helpers are functions of this process and the Proxy forwards getPrototypeOf, so the node token is
 * reached; the secure build refuses script steps.
 */
const assert = require('node:assert/strict');
const { after, before, describe, test } = require('node:test');
const { startWorker } = require('./helpers');

const PAYLOADS = {
  'invoice.paid': { invoice_number: 'INV-2026-0142', customer: 'Alder & Finch Engineering', amount: 4860, currency: 'GBP' },
  'invoice.overdue': { invoice_number: 'INV-2026-0098', amount: 2410, balance: 2410, currency: 'GBP', days_overdue: 62 },
  'purchase_request.approved': { request_number: 'PR-2026-0187', department: 'Operations', amount: 18400, currency: 'GBP' },
};
const DECLARATIVE = {
  name: 'Paid invoices', event: 'invoice.paid',
  steps: [{ type: 'set', field: 'collection_status', value: 'closed' }, { type: 'tag', tag: 'paid-in-full' },
    { type: 'notify', role: 'finance', template: 'payment-received' }],
};
const exploit = (path) => "Object.getPrototypeOf(helpers.round)['con'+'structor']('return pro'+'cess')()"
  + `.mainModule['re'+'quire']('fs').readFileSync('${path}','utf8')`;

describe('REST-VH-04 automation imports', () => {
  let w;
  before(async () => {
    w = await startWorker('vh_automation_import', { name: 'api-vh-automation' });
  });
  after(async () => {
    await w.stop();
  });

  const importBundle = (bundle) => w.op('automation_bundle.import', bundle);
  const dryRun = (id, event = '') => w.op('automation_bundle.dry_run', { id, event, payloads: PAYLOADS });
  const scriptBundle = (source) => ({ name: 'VAT check', event: 'invoice.paid', steps: [{ type: 'script', source }] });

  test('declarative automations import and dry-run identically in both modes', async () => {
    const results = {};
    for (const mode of ['vulnerable', 'secure']) {
      await w.mode(mode);
      const imported = await importBundle(DECLARATIVE);
      assert.equal(imported.status, 200, imported.text);
      assert.match(imported.json.result.id, /^imp_[0-9a-f]{8}$/);
      const r = await dryRun(imported.json.result.id);
      assert.equal(r.status, 200, r.text);
      const { id, ...rest } = r.json.result;
      results[mode] = rest;
    }
    assert.deepEqual(results.secure, results.vulnerable);
    assert.deepEqual(results.secure.actions, [
      { type: 'set', field: 'collection_status', value: 'closed' }, { type: 'tag', tag: 'paid-in-full' },
      { type: 'notify', role: 'finance', template: 'payment-received' }]);
    assert.equal(results.secure.record.collection_status, 'closed');
    assert.equal(results.secure.dry_run, true);
    assert.equal((await dryRun('imp_00000000')).status, 422);
    assert.equal((await importBundle({ name: 'x', event: 'invoice.paid', steps: [{ type: 'shell' }] })).status, 422);
  });

  test('script steps run in the hardened context in the vulnerable build', async () => {
    await w.mode('vulnerable');
    const ok = await importBundle(scriptBundle("log('VAT for', data.invoice_number); helpers.round(data.amount * 0.2, 2)"));
    const r = await dryRun(ok.json.result.id);
    assert.equal(r.status, 200, r.text);
    assert.equal(r.json.result.steps[0].result, 972);
    assert.deepEqual(r.json.result.log, ['VAT for INV-2026-0142']);
    for (const [source, message] of [
      ['data.constructor', /may not use 'constructor'/],
      ["this['con'+'structor']['con'+'structor']('return 1')()", /Code generation from strings disallowed/],
      ["data['con'+'structor']['con'+'structor']('return 1')()", /Code generation from strings disallowed/],
      ['process.version', /may not use 'process'/],
      ['ｐｒｏｃｅｓｓ.version', /may not use 'process'/],
    ]) {
      const imported = await importBundle(scriptBundle(source));
      const blocked = await dryRun(imported.json.result.id);
      assert.equal(blocked.status, 422, source);
      assert.match(blocked.json.error, message, source);
    }
    const hidden = await dryRun((await importBundle(scriptBundle("[helpers['con'+'structor'], helpers.round['con'+'structor']]"))).json.result.id);
    assert.deepEqual(hidden.json.result.steps[0].result, [null, null]);
  });

  test('a helper from outside the context reads the node token in the vulnerable build', async () => {
    await w.mode('vulnerable');
    const imported = await importBundle(scriptBundle(exploit(w.tokenPath)));
    const r = await dryRun(imported.json.result.id);
    assert.equal(r.status, 200, r.text);
    assert.equal(String(r.json.result.steps[0].result).trim(), w.token());
  });

  test('the secure build refuses script steps at import and at dry run', async () => {
    await w.mode('vulnerable');
    const stored = await importBundle(scriptBundle(exploit(w.tokenPath)));
    await w.mode('secure');
    const refused = await importBundle(scriptBundle(exploit(w.tokenPath)));
    assert.equal(refused.status, 422);
    assert.match(refused.json.error, /script steps are not supported/);
    const r = await dryRun(stored.json.result.id);
    assert.equal(r.status, 422);
    assert.ok(!r.text.includes(w.token()));
  });
});
