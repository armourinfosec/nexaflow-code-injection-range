'use strict';
/**
 * CI-02 ci-js-validation-rule: intake form validation rules (rules-forms).
 *
 * Legitimate rules behave the same in both modes; the exploit reads the node token in the vulnerable
 * build and is rejected by the secure build; limits hold and the worker survives them.
 */
const assert = require('node:assert/strict');
const { after, before, describe, test } = require('node:test');
const { startWorker, processesMatching } = require('./helpers');

const LEGIT = [
  { rule: "value.length === 22 && value.startsWith('GB')", value: 'GB29NWBK60161331926819', expect: true },
  { rule: "value.length === 22 && value.startsWith('GB')", value: 'DE89370400440532013000', expect: false },
  { rule: "matches(value, 'EMAIL')", value: 'ap@kestrelridge.example', expect: true },
  { rule: "matches(value, 'EMAIL')", value: 'not-an-email', expect: false },
  { rule: 'Number(value) > 0 && Number(value) <= 50000', value: '1250.50', expect: true },
  { rule: 'Number(value) > 0 && Number(value) <= 50000', value: '75000', expect: false },
  { rule: 'value.trim().length >= 3', value: '  ab ', expect: false },
  { rule: 'value.trim().length >= 3', value: 'Northwind', expect: true },
  { rule: "record.country !== 'GB' || matches(value, 'POSTCODE_UK')", value: 'LS1 4AP', record: { country: 'GB' }, expect: true },
  { rule: "record.country !== 'GB' || matches(value, 'POSTCODE_UK')", value: 'ABC', record: { country: 'GB' }, expect: false },
  { rule: "record.country !== 'GB' || matches(value, 'POSTCODE_UK')", value: 'ABC', record: { country: 'IE' }, expect: true },
  { rule: "matches(value, 'PO_NUMBER') && !value.includes('0000')", value: 'PO-2026-04417', expect: true },
  { rule: "value.toUpperCase().endsWith('LTD') || value.toLowerCase().includes('limited')", value: 'Kestrel Ridge Distribution Ltd', expect: true },
  { rule: "matches(value, 'VAT_EU') || matches(value, 'PHONE_E164')", value: '+442071838750', expect: true },
];

describe('CI-02 validation rules', () => {
  let w;
  before(async () => {
    w = await startWorker('validation_rule', { name: 'rules-forms' });
  });
  after(async () => {
    await w.stop();
  });

  test('legitimate rules give the same result in both modes', async () => {
    for (const mode of ['vulnerable', 'secure']) {
      await w.mode(mode);
      for (const c of LEGIT) {
        const r = await w.op('validation.test', { rule: c.rule, value: c.value, record: c.record || {} });
        assert.equal(r.status, 200, `${mode}: ${c.rule} → ${r.text}`);
        assert.equal(r.json.mode, mode);
        assert.equal(r.json.result.value, c.expect, `${mode}: ${c.rule} with ${c.value}`);
        assert.equal(typeof r.json.elapsed_ms, 'number');
      }
    }
    await w.mode('vulnerable');
  });

  test('discovery probes used in the walkthrough', async () => {
    await w.mode('vulnerable');
    let r = await w.op('validation.test', { rule: "'nexa' + 'flow'", value: 'x' });
    assert.equal(r.json.result.value, 'nexaflow');
    r = await w.op('validation.test', { rule: 'typeof process', value: 'x' });
    assert.equal(r.json.result.value, 'object', 'the rule runs as JavaScript with Node globals');
    r = await w.op('validation.test', { rule: 'typeof process.mainModule.require', value: 'x' });
    assert.equal(r.json.result.value, 'function', 'require is one property away');
    await w.mode('secure');
    r = await w.op('validation.test', { rule: "'nexa' + 'flow'", value: 'x' });
    assert.equal(r.json.result.value, 'nexaflow');
    for (const rule of ['typeof process', 'typeof process.mainModule.require']) {
      r = await w.op('validation.test', { rule, value: 'x' });
      assert.equal(r.status, 422, rule);
    }
    await w.mode('vulnerable');
  });

  const exploit = (path) => `process.mainModule.require('fs').readFileSync('${path}','utf8')`;

  test('exploit: the rule runs as JavaScript and reads the node token (vulnerable)', async () => {
    await w.mode('vulnerable');
    if (process.env.NF_TEST_STATE_DIR === '/srv/worker') {
      assert.equal(w.tokenPath, '/srv/worker/secrets/node-token', 'walkthrough path');
    }
    const r = await w.op('validation.test', { rule: exploit(w.tokenPath), value: 'GB29NWBK60161331926819' });
    assert.equal(r.status, 200, r.text);
    assert.ok(String(r.json.result.value).includes(w.token()), 'node token disclosed');
  });

  test('exploit: process.getBuiltinModule also reaches fs (vulnerable)', async () => {
    await w.mode('vulnerable');
    const r = await w.op('validation.test', {
      rule: `process.getBuiltinModule('fs').readFileSync('${w.tokenPath}','utf8')`, value: 'x',
    });
    assert.equal(r.status, 200, r.text);
    assert.ok(String(r.json.result.value).includes(w.token()));
  });

  test('exploit: the same rule is rejected by the secure build', async () => {
    await w.mode('secure');
    for (const rule of [
      exploit(w.tokenPath),
      `process.getBuiltinModule('fs').readFileSync('${w.tokenPath}','utf8')`,
      "value.constructor.constructor('return process')().mainModule",
      "value['constructor']",
      'record.__proto__',
      'record.constructor',
      'globalThis',
      'this',
      "(function(){ return 1 })()",
      'value.length === 22; process.exit(1)',
      '`${value}`',
    ]) {
      const r = await w.op('validation.test', { rule, value: 'GB29NWBK60161331926819', record: { country: 'GB' } });
      assert.equal(r.status, 422, `${rule} → ${r.text}`);
      assert.equal(r.json.error, 'The rule is not valid: unsupported expression.');
      assert.ok(!r.text.includes(w.token()));
    }
    await w.mode('vulnerable');
  });

  test('rule errors: the engine message when vulnerable, a generic one when secure', async () => {
    await w.mode('vulnerable');
    let r = await w.op('validation.test', { rule: 'value.startsWith(', value: 'x' });
    assert.equal(r.status, 422);
    assert.match(r.json.error, /^Rule error: /);
    assert.notEqual(r.json.error, 'Rule error: ');
    r = await w.op('validation.test', { rule: "matches(value, 'SORT_CODE')", value: 'x' });
    assert.equal(r.json.error, "Rule error: Unknown pattern 'SORT_CODE'");
    await w.mode('secure');
    r = await w.op('validation.test', { rule: 'value.startsWith(', value: 'x' });
    assert.equal(r.status, 422);
    assert.equal(r.json.error, 'The rule is not valid: unsupported expression.');
    r = await w.op('validation.test', { rule: 'record.missing.length > 2', value: 'x' });
    assert.equal(r.status, 422);
    assert.equal(r.json.error, 'The rule could not be evaluated.');
    await w.mode('vulnerable');
  });

  test('rules are capped at 500 characters and must not be empty', async () => {
    for (const mode of ['vulnerable', 'secure']) {
      await w.mode(mode);
      let r = await w.op('validation.test', { rule: `${'1 + '.repeat(125)}1`, value: 'x' });
      assert.equal(r.status, 422);
      assert.equal(r.json.error, 'The rule is too long (500 characters at most).');
      r = await w.op('validation.test', { rule: '   ', value: 'x' });
      assert.equal(r.status, 422);
    }
    await w.mode('vulnerable');
  });

  test('limits: an endless loop is killed at the 3 s budget and the worker carries on', async () => {
    await w.mode('vulnerable');
    const r = await w.op('validation.test', { rule: '(() => { while (true) {} })()', value: 'x' });
    assert.equal(r.status, 504);
    assert.equal(r.json.timeout, true);
    assert.equal(r.json.error, 'The request took too long to process.');
    assert.ok(r.json.elapsed_ms >= 2900 && r.json.elapsed_ms < 4500, `elapsed ${r.json.elapsed_ms}`);
    assert.ok(await w.healthy());
    const ok = await w.op('validation.test', { rule: LEGIT[0].rule, value: LEGIT[0].value });
    assert.equal(ok.json.result.value, true);
  });

  test('limits: child processes started by an exploit die with the executor', async () => {
    await w.mode('vulnerable');
    const rule = "process.mainModule.require('child_process').execSync('sleep 37')";
    const r = await w.op('validation.test', { rule, value: 'x' });
    assert.equal(r.status, 504);
    await new Promise((res) => setTimeout(res, 600));
    assert.deepEqual(processesMatching('sleep 37'), []);
    assert.ok(await w.healthy());
  });

  test('limits: memory exhaustion fails without taking the worker down', async () => {
    await w.mode('vulnerable');
    const r = await w.op('validation.test', {
      rule: '(() => { const a = []; while (true) a.push(new Array(1e6).fill(7)); })()', value: 'x',
    });
    assert.ok([500, 504].includes(r.status), `status ${r.status}`);
    assert.ok(await w.healthy());
    const status = await w.control('GET', 'status');
    assert.ok(status.json.executor.restarts >= 1);
    const ok = await w.op('validation.test', { rule: "matches(value, 'EMAIL')", value: 'ap@kestrelridge.example' });
    assert.equal(ok.json.result.value, true);
  });
});
