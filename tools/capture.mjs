#!/usr/bin/env node
// Headless page capture for the NexaFlow range (Node 22+, no dependencies).
//
//   node tools/capture.mjs --plan plan.json
//
// plan.json: {"width":1440,"height":900,
//             "login":{"url":"http://127.0.0.1:8580/login","username":"marcus.lindqvist","password":"..."},
//             "shots":[{"url":"http://127.0.0.1:8580/dashboard","out":"shots/dashboard.png","full":false}]}
//
// Drives Chromium/Chrome over the DevTools protocol. The browser runs headless with a
// throwaway profile, so it never takes focus or touches the person's own browser profile.
import { spawn } from "node:child_process";
import { mkdtempSync, rmSync, writeFileSync, existsSync, readFileSync, mkdirSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";

const args = process.argv.slice(2);
const planPath = args[args.indexOf("--plan") + 1];
if (!planPath) { console.error("usage: capture.mjs --plan plan.json"); process.exit(2); }
const plan = JSON.parse(readFileSync(planPath, "utf8"));
const width = plan.width || 1440, height = plan.height || 900;

const candidates = [process.env.CHROME, "/usr/bin/chromium", "/usr/bin/chromium-browser", "/usr/bin/google-chrome",
  "/usr/bin/google-chrome-stable", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe"].filter(Boolean);
const chrome = candidates.find((c) => existsSync(c));
if (!chrome) { console.error("No Chromium or Chrome found (set CHROME=/path/to/browser)."); process.exit(3); }

const profile = mkdtempSync(join(tmpdir(), "nexaflow-capture-"));
const browser = spawn(chrome, ["--headless=new", "--remote-debugging-port=0", `--user-data-dir=${profile}`,
  "--no-first-run", "--no-default-browser-check", "--disable-gpu", "--hide-scrollbars", "--mute-audio",
  "--disable-extensions", `--window-size=${width},${height}`, "about:blank"], { stdio: ["ignore", "ignore", "pipe"] });

const cleanup = () => { try { browser.kill("SIGKILL"); } catch {} try { rmSync(profile, { recursive: true, force: true }); } catch {} };
const fail = (msg) => { console.error(msg); cleanup(); process.exit(1); };
setTimeout(() => fail("capture timed out"), 90_000).unref();

const wsUrl = await new Promise((resolve, reject) => {
  let buf = "";
  browser.stderr.on("data", (d) => {
    buf += d.toString();
    const m = buf.match(/DevTools listening on (ws:\/\/\S+)/);
    if (m) resolve(m[1]);
  });
  browser.on("exit", (code) => reject(new Error(`browser exited (${code})`)));
}).catch((e) => fail(e.message));

const ws = new WebSocket(wsUrl);
await new Promise((r, j) => { ws.onopen = r; ws.onerror = () => j(new Error("devtools connection failed")); }).catch((e) => fail(e.message));
let nextId = 1;
const pending = new Map();
const listeners = [];
ws.onmessage = (ev) => {
  const msg = JSON.parse(ev.data);
  if (msg.id && pending.has(msg.id)) {
    const { resolve, reject } = pending.get(msg.id);
    pending.delete(msg.id);
    msg.error ? reject(new Error(msg.error.message)) : resolve(msg.result);
  } else if (msg.method) {
    for (const l of [...listeners]) l(msg);
  }
};
const send = (method, params = {}, sessionId) => new Promise((resolve, reject) => {
  const id = nextId++;
  pending.set(id, { resolve, reject });
  ws.send(JSON.stringify({ id, method, params, ...(sessionId ? { sessionId } : {}) }));
});
const waitEvent = (method, sessionId, ms = 30_000) => new Promise((resolve) => {
  const timer = setTimeout(() => { remove(); resolve(null); }, ms);
  const l = (msg) => { if (msg.method === method && msg.sessionId === sessionId) { clearTimeout(timer); remove(); resolve(msg); } };
  const remove = () => { const i = listeners.indexOf(l); if (i >= 0) listeners.splice(i, 1); };
  listeners.push(l);
});
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const { targetId } = await send("Target.createTarget", { url: "about:blank" });
const { sessionId } = await send("Target.attachToTarget", { targetId, flatten: true });
await send("Page.enable", {}, sessionId);
await send("Emulation.setDeviceMetricsOverride", { width, height, deviceScaleFactor: 1, mobile: false }, sessionId);
if (plan.colorScheme) {
  await send("Emulation.setEmulatedMedia", { features: [{ name: "prefers-color-scheme", value: plan.colorScheme }] }, sessionId);
}
const consoleLines = [];
if (plan.reportConsole) {
  await send("Log.enable", {}, sessionId);
  await send("Runtime.enable", {}, sessionId);
  listeners.push((msg) => {
    if (msg.sessionId !== sessionId) return;
    if (msg.method === "Log.entryAdded") consoleLines.push(`${msg.params.entry.level}: ${msg.params.entry.text}`);
    if (msg.method === "Runtime.consoleAPICalled" && ["error", "warning"].includes(msg.params.type))
      consoleLines.push(`${msg.params.type}: ${msg.params.args.map((a) => a.value ?? a.description).join(" ")}`);
    if (msg.method === "Runtime.exceptionThrown") consoleLines.push(`exception: ${msg.params.exceptionDetails.text}`);
  });
}

async function go(url) {
  const loaded = waitEvent("Page.loadEventFired", sessionId);
  await send("Page.navigate", { url }, sessionId);
  await loaded;
  await sleep(400);
}

try {
  if (plan.login) {
    await go(plan.login.url);
    const loaded = waitEvent("Page.loadEventFired", sessionId);
    await send("Runtime.evaluate", { expression: `(() => {
      const f = document.querySelector('form');
      f.querySelector('[name=username]').value = ${JSON.stringify(plan.login.username)};
      f.querySelector('[name=password]').value = ${JSON.stringify(plan.login.password)};
      f.submit(); })()` }, sessionId);
    await loaded;
    await sleep(300);
  }
  for (const shot of plan.shots) {
    await go(shot.url);
    for (const step of shot.fill || []) {
      await send("Runtime.evaluate", { expression: `document.querySelector(${JSON.stringify(step.selector)}).value = ${JSON.stringify(step.value)}` }, sessionId);
    }
    if (shot.submit) {
      const loaded = waitEvent("Page.loadEventFired", sessionId);
      await send("Runtime.evaluate", { expression: `document.querySelector(${JSON.stringify(shot.submit)}).click()` }, sessionId);
      await loaded;
      await sleep(400);
    }
    for (const expression of shot.eval || []) {
      const { result } = await send("Runtime.evaluate", { expression, returnByValue: true, awaitPromise: true }, sessionId);
      console.log(`eval ${shot.out}: ${JSON.stringify(result.value)}`);
    }
    if (shot.reload) {
      const loaded = waitEvent("Page.loadEventFired", sessionId);
      await send("Page.reload", {}, sessionId);
      await loaded;
      await sleep(400);
      for (const expression of shot.afterReload || []) {
        const { result } = await send("Runtime.evaluate", { expression, returnByValue: true }, sessionId);
        console.log(`after-reload ${shot.out}: ${JSON.stringify(result.value)}`);
      }
    }
    if (plan.reportWidth) {
      const { result } = await send("Runtime.evaluate", { expression: "JSON.stringify({scrollWidth: document.documentElement.scrollWidth, clientWidth: document.documentElement.clientWidth})", returnByValue: true }, sessionId);
      console.log(`width ${shot.out} ${result.value}`);
    }
    const shotArgs = { format: "png" };
    if (shot.full) {
      const { contentSize } = await send("Page.getLayoutMetrics", {}, sessionId);
      shotArgs.clip = { x: 0, y: 0, width, height: Math.min(Math.ceil(contentSize.height), 6000), scale: 1 };
      shotArgs.captureBeyondViewport = true;
    }
    const { data } = await send("Page.captureScreenshot", shotArgs, sessionId);
    mkdirSync(dirname(shot.out), { recursive: true });
    writeFileSync(shot.out, Buffer.from(data, "base64"));
    console.log(`saved ${shot.out}`);
  }
} catch (e) {
  fail(`capture failed: ${e.message}`);
}
for (const line of consoleLines) console.log(`console ${line}`);
if (plan.reportConsole) console.log(`console-messages ${consoleLines.length}`);
ws.close();
cleanup();
process.exit(0);
