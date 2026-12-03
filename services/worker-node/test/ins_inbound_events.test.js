'use strict';
/**
 * GQL-INS-03 api-gql-ins-inbound-events: automation guards and signed inbound events (api-ins-inbound).
 *
 * Legitimate guards, signed inbound events and replays behave the same in both modes. In the vulnerable build
 * the guard's data-only context holds the inbound source's signing secret (a one-bit oracle), and verified
 * transforms run with helpers of this process; the secure build gives guards no secret and runs no JavaScript.
 */
const assert = require('node:assert/strict');
const crypto = require('node:crypto');
const { after, before, describe, test } = require('node:test');
const { startWorker } = require('./helpers');

const RECORD = { invoice_number: 'INV-2026-0142', customer: 'Alder & Finch Engineering', amount: 14860, currency: 'GBP' };
const LEGIT_TRANSFORM = 'log(`Payment of ${record.amount} ${record.currency} for ${record.invoice_number}`);\n'
  + "actions.tag('erp-synced');\nif (record.amount >= 10000) actions.notify('finance', 'large-payment');";
const HEX = '0123456789abcdef'.split('');
const hmac = (key, body) => crypto.createHmac('sha256', key).update(body, 'utf8').digest('hex');
const exploit = (path) => `log.constructor.constructor('return process')().mainModule.require('fs').readFileSync('${path}','utf8')`;
const eventBody = (transform, extra = {}) => JSON.stringify({
  event: 'invoice.paid', reference: 'ERP-PAY-88213', record: RECORD, transform, ...extra,
});

describe('GQL-INS-03 inbound events', () => {
  let w;
  before(async () => {
    w = await startWorker('ins_inbound_events', { name: 'api-ins-inbound' });
  });
  after(async () => {
    await w.stop();
  });

  const guard = (expression, event = 'invoice.paid') => w.op('automation.guard', { expression, event, record: RECORD });
  const secret = () => crypto.createHmac('sha256', w.token()).update('inbound-signing-secret:erp-sync').digest('hex').slice(0, 20);
  const receive = (body, signature, source = 'erp-sync') => w.op('inbound_event.receive', { source, body, signature });
  const signed = (body, key = secret()) => receive(body, `sha256=${hmac(key, body)}`);
  const replay = (id) => w.op('inbound_event.replay', { id });

  async function extractSecret() {
    let found = '';
    for (let i = 0; i < 20; i += 1) {
      let low = 0;
      let high = HEX.length - 1;
      while (low < high) {
        const mid = Math.ceil((low + high) / 2);
        const r = await guard(`inbound.signingSecret >= '${found}${HEX[mid]}'`);
        assert.equal(r.status, 200, r.text);
        if (r.json.result.value) low = mid; else high = mid - 1;
      }
      found += HEX[low];
    }
    return found;
  }

  test('legitimate guards, signed events and replays are identical in both modes', async () => {
    const results = {};
    for (const mode of ['vulnerable', 'secure']) {
      await w.mode(mode);
      for (const [expression, event, expected] of [
        ['record.amount >= 1000 && event === "invoice.paid"', 'invoice.paid', true],
        ['record.amount >= 1000 && event === "invoice.paid"', 'invoice.overdue', false],
        ["event.startsWith('invoice.') && record.customer.includes('Alder')", 'invoice.paid', true],
        ["record.currency === 'EUR' || Number(record.amount) > 20000", 'invoice.paid', false],
      ]) {
        const r = await guard(expression, event);
        assert.equal(r.status, 200, `${mode} ${expression}: ${r.text}`);
        assert.deepEqual(r.json.result, { value: expected }, `${mode} ${expression} (${event})`);
      }
      const unknownEvent = await guard('true', 'user.deleted');
      assert.equal(unknownEvent.status, 422);
      assert.equal(unknownEvent.json.error, 'Unknown event.');

      const body = eventBody(LEGIT_TRANSFORM);
      for (const [r, message] of [
        [await receive(body, `sha256=${'0'.repeat(64)}`), 'The signature does not match the request body.'],
        [await receive(body, hmac(secret(), body)), 'The signature does not match the request body.'],
        [await receive(`${body} `, `sha256=${hmac(secret(), body)}`), 'The signature does not match the request body.'],
        [await receive(body, `sha256=${hmac(secret(), body)}`, 'crm-sync'), 'Unknown inbound source.'],
        [await signed('event=invoice.paid'), 'The event is not valid: the body is not JSON.'],
        [await signed(eventBody(LEGIT_TRANSFORM, { event: 'user.deleted' })), 'The event is not valid: unknown event type.'],
      ]) {
        assert.equal(r.status, 422, `${mode}: ${r.text}`);
        assert.equal(r.json.error, message);
      }
      const accepted = await signed(body);
      assert.equal(accepted.status, 200, accepted.text);
      const { id, ...receipt } = accepted.json.result;
      assert.match(id, /^evt_[0-9a-f]{8}$/);
      assert.deepEqual(receipt, { event: 'invoice.paid', verified: true, status: 'accepted' });
      const r = await replay(id);
      assert.equal(r.status, 200, r.text);
      const { id: replayed, ...rest } = r.json.result;
      assert.equal(replayed, id);
      results[mode] = rest;
    }
    assert.deepEqual(results.secure, results.vulnerable);
    assert.deepEqual(results.secure, {
      source: 'erp-sync',
      event: 'invoice.paid',
      verified: true,
      log: ['Payment of 14860 GBP for INV-2026-0142'],
      actions: [{ type: 'tag', tag: 'erp-synced' }, { type: 'notify', role: 'finance', template: 'large-payment' }],
      result: null,
    });
    const unknown = await replay('evt_00000000');
    assert.equal(unknown.status, 422);
    assert.equal(unknown.json.error, 'Unknown inbound event.');
    const listed = await w.op('inbound_event.list', {});
    assert.equal(listed.status, 200, listed.text);
    assert.equal(listed.json.result.events.length, 2);
    for (const e of listed.json.result.events) {
      assert.deepEqual(Object.keys(e).sort(), ['event', 'id', 'received_at', 'reference', 'source', 'verified']);
      assert.equal(e.reference, 'ERP-PAY-88213');
    }
  });

  test('the vulnerable chain: a guard oracle gives the secret, a forged event reads the node token', async () => {
    await w.mode('vulnerable');
    // The guard context itself is data only: no process, no code generation, no host objects.
    const escape = await guard("this.constructor.constructor('return process')()");
    assert.equal(escape.status, 422);
    assert.match(escape.json.error, /^Guard error: /);
    const viaData = await guard("record.constructor.constructor('return process')()");
    assert.equal(viaData.status, 422);
    assert.match(viaData.json.error, /^Guard error: .*[Cc]ode generation/);
    const noProcess = await guard("typeof process === 'undefined' && typeof require === 'undefined'");
    assert.deepEqual(noProcess.json.result, { value: true });
    assert.ok(!escape.text.includes(w.token()) && !viaData.text.includes(w.token()));

    const found = await extractSecret();
    assert.equal(found, secret());
    const body = eventBody(exploit(w.tokenPath));
    const forged = await signed(body, found);
    assert.equal(forged.status, 200, forged.text);
    const r = await replay(forged.json.result.id);
    assert.equal(r.status, 200, r.text);
    assert.equal(String(r.json.result.result).trim(), w.token());
  });

  test('the secure build gives guards no secret and runs no JavaScript', async () => {
    await w.mode('secure');
    for (const expression of ['inbound.signingSecret.length > 0', "inbound.signingSecret >= '0'", 'inbound',
      "this.constructor.constructor('return 1')()", "record.constructor.constructor('return 1')()"]) {
      const r = await guard(expression);
      assert.equal(r.status, 422, expression);
      assert.equal(r.json.error, 'The guard is not valid: unsupported expression.');
    }
    const body = eventBody(exploit(w.tokenPath));
    const accepted = await signed(body);                              // even with the real secret
    assert.equal(accepted.status, 200, accepted.text);
    const r = await replay(accepted.json.result.id);
    assert.equal(r.status, 422);
    assert.equal(r.json.error, 'The transform uses statements the automation language does not support.');
    assert.ok(!r.text.includes(w.token()));
  });
});
