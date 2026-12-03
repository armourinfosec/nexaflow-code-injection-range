'use strict';
/**
 * REST-INS-04 api-rest-ins-signed-automation: form rule tests and signed partner automations
 * (api-ins-automation).
 *
 * Legitimate rules, signed imports and dry runs behave the same in both modes. In the vulnerable build the
 * rule test's data-only context holds the integration's signing key (a one-bit oracle), and signed scripts
 * run with helpers of this process; the secure build gives rules no key and runs no JavaScript.
 */
const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const { after, before, describe, test } = require('node:test');
const { startWorker } = require('./helpers');

const FORM = { id: 1, key: 'supplier-onboarding', name: 'Supplier onboarding' };
const PAYLOADS = {
  'invoice.paid': { invoice_number: 'INV-2026-0142', customer: 'Alder & Finch Engineering', amount: 14860, currency: 'GBP' },
};
const LEGIT_SCRIPT = 'log(`Payment of ${record.amount} ${record.currency} received for ${record.invoice_number}`);\n'
  + "actions.tag('partner-paid');\nif (record.amount >= 10000) actions.notify('cfo', 'large-payment');";
const HEX = '0123456789abcdef'.split('');
const sign = (key, body) => crypto.createHmac('sha256', key).update(body, 'utf8').digest('hex');
const exploit = (path) => `log.constructor.constructor('return process')().mainModule.require('fs').readFileSync('${path}','utf8')`;

describe('REST-INS-04 signed automations', () => {
  let w;
  before(async () => {
    w = await startWorker('ins_signed_automation', { name: 'api-ins-automation' });
  });
  after(async () => {
    await w.stop();
  });

  const rule = (text, value = 'GB29NWBK60161331926819') => w.op('form.rule_test', { rule: text, value, record: { country: 'GB' }, form: FORM });
  const importSigned = (script, signature) => w.op('signed_automation.import', { name: 'Partner paid', event: 'invoice.paid', script, signature, imported_by: 'Priya Raman' });
  const dryRun = (id) => w.op('signed_automation.dry_run', { id, event: '', payloads: PAYLOADS });
  const signingKey = () => crypto.createHmac('sha256', w.token()).update('automation-signing-key:intake-forms').digest('hex').slice(0, 20);

  async function extractKey() {
    let key = '';
    for (let i = 0; i < 20; i += 1) {
      let low = 0;
      let high = HEX.length - 1;
      while (low < high) {
        const mid = Math.ceil((low + high) / 2);
        const r = await rule(`form.integration.signingKey >= '${key}${HEX[mid]}'`);
        assert.equal(r.status, 200, r.text);
        if (r.json.result.valid) low = mid; else high = mid - 1;
      }
      key += HEX[low];
    }
    return key;
  }

  test('legitimate rules, signed imports and dry runs are identical in both modes', async () => {
    const results = {};
    for (const mode of ['vulnerable', 'secure']) {
      await w.mode(mode);
      for (const [text, expected] of [["value.length === 22 && value.startsWith('GB')", true],
        ["record.country !== 'GB' || matches(value, 'IBAN')", true], ["matches(value, 'EMAIL')", false]]) {
        const r = await rule(text);
        assert.equal(r.status, 200, `${mode} ${text}: ${r.text}`);
        assert.equal(r.json.result.valid, expected, `${mode} ${text}`);
      }
      const forged = await importSigned(LEGIT_SCRIPT, '0'.repeat(64));
      assert.equal(forged.status, 422);
      assert.match(forged.json.error, /signature does not match/);
      const imported = await importSigned(LEGIT_SCRIPT, sign(signingKey(), LEGIT_SCRIPT));
      assert.equal(imported.status, 200, imported.text);
      const r = await dryRun(imported.json.result.id);
      assert.equal(r.status, 200, r.text);
      const { id, ...rest } = r.json.result;
      results[mode] = rest;
    }
    assert.deepEqual(results.secure, results.vulnerable);
    assert.deepEqual(results.secure.log, ['Payment of 14860 GBP received for INV-2026-0142']);
    assert.deepEqual(results.secure.actions, [{ type: 'tag', tag: 'partner-paid' }, { type: 'notify', role: 'cfo', template: 'large-payment' }]);
    const listed = await w.op('signed_automation.list', {});
    assert.equal(listed.json.result.automations.length, 2);
  });

  test('the vulnerable chain: a rule oracle gives the key, a signed script reads the node token', async () => {
    await w.mode('vulnerable');
    const escape = await rule("this.constructor.constructor('return process')()");
    assert.equal(escape.status, 422);                               // the rule context itself is data only
    const key = await extractKey();
    assert.equal(key, signingKey());
    const imported = await importSigned(exploit(w.tokenPath), sign(key, exploit(w.tokenPath)));
    assert.equal(imported.status, 200, imported.text);
    const r = await dryRun(imported.json.result.id);
    assert.equal(r.status, 200, r.text);
    assert.equal(String(r.json.result.result).trim(), w.token());
  });

  test('the secure build gives rules no key and runs no JavaScript', async () => {
    await w.mode('secure');
    for (const text of ["form.integration.signingKey >= '0'", 'form.integration', "this.constructor.constructor('return 1')()"]) {
      const r = await rule(text);
      assert.equal(r.status, 422, text);
    }
    const script = exploit(w.tokenPath);
    const imported = await importSigned(script, sign(signingKey(), script));   // even with the key
    assert.equal(imported.status, 200, imported.text);
    const r = await dryRun(imported.json.result.id);
    assert.equal(r.status, 422);
    assert.ok(!r.text.includes(w.token()));
  });
});
