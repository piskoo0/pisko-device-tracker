import assert from 'node:assert/strict';
import { execFileSync, spawn } from 'node:child_process';
import { mkdir, readFile } from 'node:fs/promises';
import { randomUUID } from 'node:crypto';
import path from 'node:path';
import { setTimeout as delay } from 'node:timers/promises';

const chrome = process.argv[2];
assert(chrome, 'Pass the path to Chrome or Edge.');
await mkdir('build', { recursive: true });
const root = path.resolve('build', 'browser-' + randomUUID());
await mkdir(root);
const python = path.resolve('.venv', 'Scripts', 'python.exe');
const password = randomUUID();
const otp = execFileSync(python, ['-c', 'import pyotp; print(pyotp.random_base32())'], { encoding: 'utf8', windowsHide: true }).trim();
const server = spawn(python, ['-c', [
  'import os, socket, uvicorn',
  'from pathlib import Path',
  'from argon2 import PasswordHasher',
  'os.environ["PISKO_OWNER_HASH"] = PasswordHasher().hash(os.environ["PISKO_BROWSER_PASSWORD"])',
  'sock = socket.socket()',
  'sock.bind(("127.0.0.1", 0))',
  'sock.listen()',
  'Path(os.environ["PISKO_BROWSER_PORT"]).write_text(str(sock.getsockname()[1]))',
  'uvicorn.Server(uvicorn.Config("pisko.backend:app", log_level="warning")).run(sockets=[sock])',
].join('\n')], {
  windowsHide: true, stdio: ['ignore', 'inherit', 'inherit'],
  env: { ...process.env, PISKO_BROWSER_PASSWORD: password, PISKO_TOTP_SECRET: otp, PISKO_DEV: '1',
    PISKO_REQUIRE_HTTPS: '0', PISKO_BROWSER_PORT: path.join(root, 'server-port'),
    PISKO_DATABASE_URL: 'sqlite:///' + path.join(root, 'browser.db').replaceAll('\\', '/') },
});

async function waitFor(get, label) {
  for (let attempt = 0; attempt < 100; attempt++) {
    try { const result = await get(); if (result) return result; } catch { /* Process may still be starting. */ }
    await delay(100);
  }
  throw new Error('Timed out waiting for ' + label);
}

let browser;
let connection;
try {
  const port = (await waitFor(() => readFile(path.join(root, 'server-port'), 'utf8'), 'private server port')).trim();
  const origin = 'http://127.0.0.1:' + port;
  await waitFor(async () => (await fetch(origin)).ok, 'dashboard HTML');
  browser = spawn(chrome, [
    '--headless=new', '--disable-background-networking', '--disable-sync', '--no-first-run',
    '--remote-debugging-port=0', '--user-data-dir=' + path.join(root, 'profile'), origin,
  ], { windowsHide: true, stdio: 'ignore' });
  const debug = (await waitFor(() => readFile(path.join(root, 'profile', 'DevToolsActivePort'), 'utf8'), 'browser port')).split(/\r?\n/)[0];
  const target = await waitFor(async () => {
    const targets = await (await fetch('http://127.0.0.1:' + debug + '/json/list')).json();
    return targets.find(item => item.type === 'page' && item.url.startsWith(origin));
  }, 'dashboard browser tab');
  connection = new WebSocket(target.webSocketDebuggerUrl);
  await new Promise((resolve, reject) => {
    connection.addEventListener('open', resolve, { once: true });
    connection.addEventListener('error', reject, { once: true });
  });
  let sequence = 0;
  function cdp(method, params) {
    const id = ++sequence;
    return new Promise((resolve, reject) => {
      const timeout = setTimeout(() => { connection.removeEventListener('message', listener); reject(new Error('Browser command timed out')); }, 5000);
      function listener(event) {
        const message = JSON.parse(event.data);
        if (message.id !== id) return;
        clearTimeout(timeout);
        connection.removeEventListener('message', listener);
        if (message.error) reject(new Error(message.error.message)); else resolve(message.result);
      }
      connection.addEventListener('message', listener);
      connection.send(JSON.stringify({ id, method, params }));
    });
  }
  async function evaluate(expression) {
    const value = await cdp('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true });
    if (value.exceptionDetails) throw new Error(value.exceptionDetails.text);
    return value.result.value;
  }
  await waitFor(() => evaluate('document.querySelector("h1")?.textContent === "Owner sign-in"'), 'rendered sign-in');
  const code = execFileSync(python, ['-c', 'import pyotp; print(pyotp.TOTP("' + otp + '").now())'], { encoding: 'utf8', windowsHide: true }).trim();
  await evaluate('document.querySelector("[name=password]").value=' + JSON.stringify(password) +
    ';document.querySelector("[name=code]").value=' + JSON.stringify(code) + ';document.querySelector("form").requestSubmit()');
  try {
    await waitFor(() => evaluate('document.querySelector("h1")?.textContent === "Overview" && !!document.querySelector(".map-empty")'), 'owner dashboard and empty map');
  } catch (error) {
    const state = await evaluate('({ heading: document.querySelector("h1")?.textContent, error: document.querySelector("[role=alert]")?.textContent, map: !!document.querySelector(".map") })');
    throw new Error(String(error) + ' ' + JSON.stringify(state));
  }
  assert.equal(await evaluate('document.querySelectorAll(".leaflet-overlay-pane circle,.leaflet-overlay-pane path").length'), 0);
  for (const name of ['Live Map', 'My Devices', 'Location History', 'USB Management', 'Geofencing', 'Notifications', 'Security', 'Settings', 'My Devices']) {
    await evaluate('[...document.querySelectorAll("nav button")].find(b => b.textContent.endsWith(' + JSON.stringify(name) + ')).click()');
    await waitFor(() => evaluate('document.querySelector("h1")?.textContent === ' + JSON.stringify(name)), name);
  }
  await evaluate('[...document.querySelectorAll("button")].find(b => b.textContent === "Generate enrollment code").click()');
  const enrollment = await waitFor(() => evaluate('document.querySelector(".enrollment-code")?.value'), 'one-time enrollment');
  const enrolled = await fetch(origin + '/api/enroll', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ code: enrollment, name: 'Synthetic browser QA PC' }),
  });
  assert.equal(enrolled.status, 200);
  const { credential } = await enrolled.json();
  const report = await fetch(origin + '/api/reports', {
    method: 'POST', headers: { 'Content-Type': 'application/json', Authorization: 'Bearer ' + credential },
    body: JSON.stringify({ id: randomUUID(), kind: 'position', status: 'precise', latitude: 0, longitude: 0,
      accuracy: 16, timestamp: Date.now() / 1000 }),
  });
  assert.equal(report.status, 200);
  await evaluate('[...document.querySelectorAll("button")].find(b => b.textContent === "Refresh").click()');
  await waitFor(() => evaluate('document.querySelector(".device h3")?.textContent === "Synthetic browser QA PC"'), 'enrolled PC card');
  await evaluate('[...document.querySelectorAll("nav button")].find(b => b.textContent.endsWith("Live Map")).click()');
  await waitFor(() => evaluate('document.querySelectorAll(".leaflet-overlay-pane path").length >= 2'), 'reported location marker and accuracy');
  assert.equal(await evaluate('document.querySelectorAll("img.leaflet-tile").length'), 0);
  await evaluate('[...document.querySelectorAll("button")].find(b => b.textContent === "Light mode").click()');
  assert.equal(await evaluate('document.documentElement.dataset.theme'), 'light');
  await cdp('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true });
  await waitFor(() => evaluate('matchMedia("(max-width: 720px)").matches'), 'mobile viewport');
  assert.equal(await evaluate('document.documentElement.scrollWidth <= 390'), true);
  await evaluate('document.querySelector(".menu-button").click()');
  assert.equal(await evaluate('document.querySelector(".menu-button").getAttribute("aria-expanded")'), 'true');
  await evaluate('[...document.querySelectorAll("nav button")].find(b => b.textContent.endsWith("Location History")).click()');
  await waitFor(() => evaluate('document.querySelector("h1")?.textContent === "Location History"'), 'mobile navigation');
  assert.equal(await evaluate('document.querySelector(".menu-button").getAttribute("aria-expanded")'), 'false');
  assert.equal(await evaluate('document.documentElement.scrollWidth <= 390'), true);
  await evaluate('document.querySelector(".menu-button").click()');
  await evaluate('[...document.querySelectorAll("button")].find(b => b.textContent === "Sign out").click()');
  await waitFor(() => evaluate('document.querySelector("h1")?.textContent === "Owner sign-in"'), 'sign-out');
  await cdp('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true });
  await evaluate('document.querySelector("[name=password]").value=' + JSON.stringify(password));
  assert.equal(await evaluate('document.documentElement.scrollWidth <= 390'), true);
  await cdp('Emulation.clearDeviceMetricsOverride');
  console.log('Chrome dashboard smoke passed: sign-in, nine pages, enrollment, synthetic report, empty and populated maps, theme, sign-out and 390px sign-in layout.');
} finally {
  connection?.close();
  browser?.kill();
  server.kill();
}
