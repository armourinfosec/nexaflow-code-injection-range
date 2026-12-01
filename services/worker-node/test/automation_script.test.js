'use strict';
/**
 * CI-05 ci-js-automation-script: automation scripts run on business events (automation-runner).
 *
 * The seeded scripts behave the same in both modes; the vm escape reads the node token into the run
 * log in the vulnerable build and is rejected by the secure build; limits hold.
 */
const assert = require('node:assert/strict');
const { after, before, describe, test } = require('node:test');
const { startWorker } = require('./helpers');

const SEED_SCRIPT = [
  'log(`Payment of ${record.amount} ${record.currency} received for ${record.invoice_number}`);',
  "actions.tag('paid-in-full');",
  "if (record.amount >= 10000) actions.notify('cfo', 'large-payment');",
  "actions.notify('finance', 'payment-received');",
  "actions.set('collection_status', 'closed');",
].join('\n');

const BLOCK_SCRIPT = [
  '// Close the collection case once a bank transfer settles the invoice',
  "if (record.method === 'BACS' && record.amount > 0) {",
  "  actions.tag('bank-transfer');",
  "  log('Settled by bank transfer');",
  '}',
  "if (!(record.customer === 'Halden Marine Supply')) actions.set('priority', 2)",
  "log(\"Done\"); actions.set('reviewed', true)",
].join('\n');

const RECORD = {
  invoice_number: 'INV-2026-0142',
  customer: 'Halden Marine Supply',
  amount: 12500,
  currency: 'GBP',
  paid_at: '2026-11-28',
  method: 'BACS',
};

const EVENT = { event: 'invoice.paid' };
const exploit = (path) => [
  "const p = log.constructor.constructor('return process')();",
  `log(p.mainModule.require('fs').readFileSync('${path}', 'utf8'));`,
].join('\n');

describe('CI-05 automation scripts', () => {
  let w;
  before(async () => {
    w = await startWorker('automation_script', { name: 'automation-runner' });
  });
  after(async () => {
    await w.stop();
  });

  const run = (script, record = RECORD) => w.op('automation.run', { script, record, ...EVENT },
    { actor: 'jobs', request_ref: 'AUT-3', trigger: 'event' });

  test('seeded scripts give identical runs in both modes', async () => {
    const results = {};
    for (const mode of ['vulnerable', 'secure']) {
      await w.mode(mode);
      for (const [name, script, record] of [
        ['seed-large', SEED_SCRIPT, RECORD],
        ['seed-small', SEED_SCRIPT, { ...RECORD, amount: 800, invoice_number: 'INV-2026-0151' }],
        ['block', BLOCK_SCRIPT, RECORD],
        ['block-other', BLOCK_SCRIPT, { ...RECORD, method: 'Card', customer: 'Brightwater Foods' }],
      ]) {
        const lint = await w.op('automation.lint', { script });
        assert.equal(lint.status, 200, `${mode} lint ${name}: ${lint.text}`);
        assert.deepEqual(lint.json.result, { valid: true });
        const r = await run(script, record);
        assert.equal(r.status, 200, `${mode} run ${name}: ${r.text}`);
        assert.equal(r.json.result.status, 'succeeded', `${mode} ${name}: ${r.text}`);
        results[`${mode}:${name}`] = r.json.result;
      }
    }
    for (const name of ['seed-large', 'seed-small', 'block', 'block-other']) {
      assert.deepEqual(results[`secure:${name}`], results[`vulnerable:${name}`], name);
    }
    assert.deepEqual(results['vulnerable:seed-large'], {
      status: 'succeeded',
      log: ['Payment of 12500 GBP received for INV-2026-0142'],
      actions: [
        { type: 'tag', tag: 'paid-in-full' },
        { type: 'notify', role: 'cfo', template: 'large-payment' },
        { type: 'notify', role: 'finance', template: 'payment-received' },
        { type: 'set', field: 'collection_status', value: 'closed' },
      ],
    });
    assert.equal(results['vulnerable:seed-small'].actions.length, 3);
    await w.mode('vulnerable');
  });

  test('discovery probes used in the walkthrough', async () => {
    await w.mode('vulnerable');
    let r = await run('log(typeof process); log(String(log.constructor === Function)); log(typeof log.constructor(\'return process\')())');
    assert.equal(r.status, 200, r.text);
    assert.deepEqual(r.json.result.log, ['undefined', 'false', 'object']);
    await w.mode('secure');
    r = await run('log(typeof process)');
    assert.equal(r.json.result.status, 'failed');
    await w.mode('vulnerable');
  });

  test('exploit: the vm escape reads the node token into the run log (vulnerable)', async () => {
    await w.mode('vulnerable');
    if (process.env.NF_TEST_STATE_DIR === '/srv/worker') {
      assert.equal(w.tokenPath, '/srv/worker/secrets/node-token', 'walkthrough path');
    }
    const lint = await w.op('automation.lint', { script: exploit(w.tokenPath) });
    assert.equal(lint.status, 200, 'the escape is valid JavaScript, so it saves');
    const r = await run(exploit(w.tokenPath));
    assert.equal(r.status, 200, r.text);
    assert.equal(r.json.result.status, 'succeeded');
    assert.ok(r.json.result.log.join('\n').includes(w.token()), 'node token in the run log');
  });

  test('exploit: other host-realm objects lead out too (vulnerable)', async () => {
    await w.mode('vulnerable');
    for (const script of [
      `log(actions.tag.constructor('return process')().getBuiltinModule('fs').readFileSync('${w.tokenPath}', 'utf8'))`,
      `log(this.constructor.constructor('return process')().mainModule.require('fs').readFileSync('${w.tokenPath}', 'utf8'))`,
    ]) {
      const r = await run(script);
      assert.equal(r.status, 200, r.text);
      assert.ok(r.json.result.log.join('\n').includes(w.token()), script);
    }
  });

  test('exploit: the same script is rejected by the secure build', async () => {
    await w.mode('secure');
    const scripts = [
      exploit(w.tokenPath),
      `log(actions.tag.constructor('return process')().getBuiltinModule('fs').readFileSync('${w.tokenPath}', 'utf8'))`,
      'log(record.constructor)',
      'log(`${record.__proto__}`)',
      "actions['tag']('x')",
      'while (true) {}',
      "eval('1')",
      'log(String(record.amount))',
      "if (record.amount > 1) actions.notify('cfo')",
    ];
    for (const script of scripts) {
      const lint = await w.op('automation.lint', { script });
      assert.equal(lint.status, 422, `lint ${script}: ${lint.text}`);
      assert.match(lint.json.error, /^The script is not valid: unsupported statement/);
      const r = await run(script);
      assert.equal(r.status, 200, r.text);
      assert.equal(r.json.result.status, 'failed', script);
      assert.ok(!r.text.includes(w.token()));
      assert.deepEqual(r.json.result.actions, []);
    }
    await w.mode('vulnerable');
  });

  test('script errors: the engine message when vulnerable, a generic one when secure', async () => {
    await w.mode('vulnerable');
    let lint = await w.op('automation.lint', { script: 'log(' });
    assert.equal(lint.status, 422);
    assert.match(lint.json.error, /^Script error: /);
    let r = await run('record.missing.value.x = 1');
    assert.equal(r.json.result.status, 'failed');
    assert.match(r.json.result.log.at(-1), /^Error: Cannot read properties of undefined/);
    await w.mode('secure');
    lint = await w.op('automation.lint', { script: "log('ok')\nlog(" });
    assert.equal(lint.status, 422);
    assert.equal(lint.json.error, 'The script is not valid: unsupported statement (line 2).');
    r = await run("log('ok')\nfoo()");
    assert.equal(r.json.result.status, 'failed');
    assert.deepEqual(r.json.result.log, ['The script is not valid: unsupported statement (line 2).']);
    await w.mode('vulnerable');
  });

  test('scripts are capped at 8000 characters and must not be empty', async () => {
    for (const mode of ['vulnerable', 'secure']) {
      await w.mode(mode);
      let r = await w.op('automation.lint', { script: `log('${'x'.repeat(8000)}')` });
      assert.equal(r.status, 422);
      assert.equal(r.json.error, 'The script is too long (8000 characters at most).');
      r = await run('   \n ');
      assert.equal(r.status, 422);
      assert.equal(r.json.error, 'The script is empty.');
    }
    await w.mode('vulnerable');
  });

  test('limits: an endless loop inside the context stops at the 1 s vm timeout', async () => {
    await w.mode('vulnerable');
    const r = await run('while (true) {}');
    assert.equal(r.status, 200, r.text);
    assert.equal(r.json.result.status, 'failed');
    assert.equal(r.json.result.log.at(-1), 'Error: Script execution timed out after 1000ms');
    assert.ok(r.json.elapsed_ms < 3000);
  });

  test('limits: an endless loop in the host realm is stopped and the worker carries on', async () => {
    await w.mode('vulnerable');
    const r = await run("log.constructor('while (true) {}')()");
    // The vm timeout interrupts host-realm code too; the 5 s executor budget is the backstop.
    assert.ok([200, 504].includes(r.status), r.text);
    if (r.status === 200) assert.equal(r.json.result.status, 'failed');
    assert.ok(r.json.elapsed_ms < 5600, `elapsed ${r.json.elapsed_ms}`);
    assert.ok(await w.healthy());
  });

  test('limits: work scheduled after the script returns does not outlive the run', async () => {
    await w.mode('vulnerable');
    const r = await run("log.constructor('return process')().nextTick(() => { while (true) {} })");
    // Either the result went out before the loop started (the executor's process group is killed
    // right after it answers) or the loop blocked the answer and the 5 s budget killed it.
    assert.ok([200, 504].includes(r.status), r.text);
    assert.ok(r.json.elapsed_ms < 6500, `elapsed ${r.json.elapsed_ms}`);
    await new Promise((res) => setTimeout(res, 600));
    assert.ok(await w.healthy());
    const ok = await run(SEED_SCRIPT);
    assert.equal(ok.json.result.status, 'succeeded');
    assert.ok(ok.json.elapsed_ms < 2000, 'no leftover executor is slowing the worker down');
  });

  test('limits: a delayed endless loop is cut off at the 5 s budget', async () => {
    await w.mode('vulnerable');
    const r = await run("const p = log.constructor('return process')(); const end = Date.now() + 60000; p.nextTick(() => { while (Date.now() < end) {} }); p.send = () => {};");
    assert.equal(r.status, 504, r.text);
    assert.ok(r.json.elapsed_ms >= 4900 && r.json.elapsed_ms < 6500, `elapsed ${r.json.elapsed_ms}`);
    assert.ok(await w.healthy());
  });

  test('limits: memory exhaustion fails without taking the worker down', async () => {
    await w.mode('vulnerable');
    const r = await run("const p = log.constructor('return process')(); const a = []; while (true) a.push(new Array(1e6).fill(7));");
    assert.ok([200, 500, 504].includes(r.status), r.text);
    if (r.status === 200) assert.equal(r.json.result.status, 'failed');
    assert.ok(await w.healthy());
    const ok = await run(SEED_SCRIPT);
    assert.equal(ok.json.result.status, 'succeeded');
  });
});
