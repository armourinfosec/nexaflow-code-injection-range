'use strict';
/**
 * SOAP-INS-04 api-soap-ins-partner-triggers: trigger descriptions and registered partner triggers
 * (api-ins-triggers).
 *
 * Legitimate descriptions, registrations and trigger runs behave the same in both modes. In the vulnerable
 * build a description is a template literal evaluated in a data-only context that holds the integration's
 * webhook secret, and verified triggers run as JavaScript with helpers of this process; the secure build
 * only looks placeholders up and runs no JavaScript.
 */
const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const { after, before, describe, test } = require('node:test');
const { startWorker } = require('./helpers');

const RECORDS = {
  'invoice.paid': { invoice_number: 'INV-2026-0142', customer: 'Alder & Finch Engineering', amount: 14860, currency: 'GBP' },
  'invoice.overdue': { invoice_number: 'INV-2026-0098', customer: 'Northgate Building Supplies', amount: 2410, currency: 'GBP' },
};
const LEGIT_DESCRIPTION = 'Invoice ${record.invoice_number} paid by ${record.customer} (${integration.name}, ${event})';
const LEGIT_TEXT = 'Invoice INV-2026-0142 paid by Alder & Finch Engineering (Brightline ERP, invoice.paid)';
const LEGIT_SCRIPT = 'log(`Payment of ${record.amount} ${record.currency} received for ${record.invoice_number}`);\n'
  + "actions.tag('erp-paid');\nif (record.amount >= 10000) actions.notify('cfo', 'large-payment');";
const READ_TOKEN = (path) => `log.constructor.constructor('return process')().mainModule.require('fs').readFileSync('${path}','utf8')`;

describe('SOAP-INS-04 partner triggers', () => {
  let w;
  before(async () => {
    w = await startWorker('ins_partner_triggers', { name: 'api-ins-triggers' });
  });
  after(async () => {
    await w.stop();
  });

  const describeTrigger = (description, event = 'invoice.paid') => w.op('trigger.describe', { event, description, record: RECORDS[event] });
  const register = (script, secret, event = 'invoice.paid') => w.op('trigger.register', { name: 'ERP paid', event, script, secret, registered_by: 'Priya Raman' });
  const fire = (id) => w.op('trigger.fire', { id, records: RECORDS });
  const webhookSecret = () => crypto.createHmac('sha256', w.token()).update('webhook-secret').digest('hex').slice(0, 24);

  test('legitimate descriptions, registrations and runs are identical in both modes', async () => {
    const results = {};
    for (const mode of ['vulnerable', 'secure']) {
      await w.mode(mode);
      const d = await describeTrigger(LEGIT_DESCRIPTION);
      assert.equal(d.status, 200, d.text);
      assert.equal(d.json.result.text, LEGIT_TEXT);
      const wrong = await register(LEGIT_SCRIPT, '0'.repeat(24));
      assert.equal(wrong.status, 422);
      assert.equal(wrong.json.error, 'The webhook secret does not match the integration.');
      for (const [secret, verified] of [['', false], [webhookSecret(), true]]) {
        const r = await register(LEGIT_SCRIPT, secret);
        assert.equal(r.status, 200, r.text);
        assert.match(r.json.result.id, /^trg_[0-9a-f]{8}$/);
        assert.equal(r.json.result.verified, verified);
        const run = await fire(r.json.result.id);
        assert.equal(run.status, 200, run.text);
        const { id, ...rest } = run.json.result;
        results[`${mode} ${verified}`] = rest;
      }
    }
    const expected = {
      name: 'ERP paid', event: 'invoice.paid', log: ['Payment of 14860 GBP received for INV-2026-0142'],
      actions: ['tag erp-paid', 'notify cfo (large-payment)'], result: null,
    };
    for (const [key, rest] of Object.entries(results)) {
      const { verified, ...shown } = rest;
      assert.deepEqual(shown, expected, key);
      assert.equal(verified, key.endsWith('true'), key);
    }
    const listed = await w.op('trigger.list', {});
    assert.equal(listed.json.result.triggers.length, 4);
    assert.deepEqual(Object.keys(listed.json.result.triggers[0]).sort(), ['event', 'id', 'name', 'registered_at', 'registered_by', 'verified']);
    const unknown = await fire('trg_00000000');
    assert.equal(unknown.status, 422);
    assert.equal(unknown.json.error, 'Unknown trigger.');
  });

  test('the vulnerable chain: a description prints the webhook secret, a verified trigger reads the node token', async () => {
    await w.mode('vulnerable');
    const leak = await describeTrigger('Delivered to ${integration.endpoint} with ${integration.webhookSecret}');
    assert.equal(leak.status, 200, leak.text);
    const secret = leak.json.result.text.split(' with ')[1];
    assert.equal(secret, webhookSecret());
    for (const escape of ["${integration.constructor.constructor('return process')()}", "${this.constructor}", '${process}']) {
      const r = await describeTrigger(escape);                   // the description context is data only
      assert.ok(r.status === 422 || !r.text.includes('[object process]'), `${escape}: ${r.text}`);
      assert.ok(!r.text.includes(w.token()));
    }
    const unverified = await register(READ_TOKEN(w.tokenPath), '');
    const blocked = await fire(unverified.json.result.id);
    assert.equal(blocked.status, 422);                            // unverified triggers use the automation language
    assert.ok(!blocked.text.includes(w.token()));
    const verified = await register(READ_TOKEN(w.tokenPath), secret);
    assert.equal(verified.json.result.verified, true);
    const r = await fire(verified.json.result.id);
    assert.equal(r.status, 200, r.text);
    assert.equal(String(r.json.result.result).trim(), w.token());
  });

  test('the secure build only looks placeholders up and runs no JavaScript', async () => {
    await w.mode('secure');
    const d = await describeTrigger('${integration.webhookSecret} ${integration.endpoint} ${1+1} ${record.amount}');
    assert.equal(d.status, 200, d.text);
    assert.equal(d.json.result.text, '${integration.webhookSecret} ${integration.endpoint} ${1+1} 14860');
    assert.ok(!d.text.includes(webhookSecret()));
    const script = READ_TOKEN(w.tokenPath);
    const registered = await register(script, webhookSecret());     // even with the real secret
    assert.equal(registered.json.result.verified, true);
    const r = await fire(registered.json.result.id);
    assert.equal(r.status, 422);
    assert.equal(r.json.error, 'The trigger uses statements the automation language does not support.');
    assert.ok(!r.text.includes(w.token()));
  });
});
