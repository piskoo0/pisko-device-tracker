import { createHash, createHmac, randomBytes, randomUUID } from "node:crypto";
import { spawn, execFile } from "node:child_process";
import { once } from "node:events";
import { mkdir, mkdtemp } from "node:fs/promises";
import { existsSync } from "node:fs";
import { createServer } from "node:net";
import path from "node:path";
import { setTimeout as delay } from "node:timers/promises";
import { promisify } from "node:util";
import assert from "node:assert/strict";
import test from "node:test";

const execute = promisify(execFile);
const cli = path.resolve("node_modules/wrangler/bin/wrangler.js");
const env = { ...process.env, WRANGLER_SEND_METRICS: "false", CLOUDFLARE_API_TOKEN: "", CLOUDFLARE_ACCOUNT_ID: "" };
const alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";
const seedBytes = randomBytes(20);
const bitString = Array.from(seedBytes, byte => byte.toString(2).padStart(8, "0")).join("");
const seed = bitString.match(/.{5}/g).map(bits => alphabet[parseInt(bits, 2)]).join("");
const access = randomBytes(32).toString("base64url");
const accessHash = createHash("sha256").update(access).digest("hex");

function authenticator() {
  const bytes = Buffer.alloc(8);
  bytes.writeBigUInt64BE(BigInt(Math.floor(Date.now() / 30_000)));
  const mac = createHmac("sha1", seedBytes).update(bytes).digest();
  return String((mac.readUInt32BE(mac.at(-1) & 15) & 0x7fffffff) % 1_000_000).padStart(6, "0");
}

async function localPort() {
  const socket = createServer();
  socket.listen(0, "127.0.0.1");
  await once(socket, "listening");
  const { port } = socket.address();
  await new Promise(resolve => socket.close(resolve));
  return port;
}

async function worker(directory, reporting, configureOwner = true) {
  const port = await localPort();
  const args = [cli, "dev", "--local", "--ip", "127.0.0.1", "--port", String(port),
    "--inspector-port", "0", "--persist-to", directory, "--var", "PISKO_EXTERNAL_REPORTING:" + Number(reporting)];
  if (configureOwner) args.push("--var", "PISKO_OWNER_KEY_HASH:" + accessHash, "--var", "PISKO_TOTP_SECRET:" + seed);
  const child = spawn(process.execPath, args, { env, windowsHide: true, stdio: ["ignore", "pipe", "pipe"] });
  let log = "";
  const read = data => { log = (log + data).slice(-7000); };
  child.stdout.on("data", read);
  child.stderr.on("data", read);
  const exited = once(child, "exit");
  const base = "http://127.0.0.1:" + port;
  const stop = async () => {
    if (child.exitCode === null && child.signalCode === null) child.kill();
    await exited;
  };
  for (let count = 0; count < 100; ++count) {
    if (child.exitCode !== null || child.signalCode !== null) break;
    try {
      if ((await fetch(base + "/healthz", { signal: AbortSignal.timeout(400) })).ok) return { base, stop };
    } catch { /* Wait for the local runtime. */ }
    await delay(150);
  }
  await stop();
  throw new Error("Wrangler lab failed to start: " + log.replaceAll(accessHash, "<test hash>").replaceAll(seed, "<test seed>"));
}

async function windowsClient(base, token, directory, revoked) {
  const python = path.resolve(".venv/Scripts/python.exe");
  if (process.platform !== "win32" || !existsSync(python)) return;
  await new Promise((resolve, reject) => {
    const child = spawn(python, ["worker/tests/windows-client.py"], {
      env: { ...env, PYTHONPATH: process.cwd() }, windowsHide: true, stdio: ["pipe", "pipe", "pipe"],
    });
    let result = "";
    child.stdout.on("data", data => { result += data; });
    child.on("error", reject);
    child.on("exit", code => code === 0 && result.includes("Windows client verified")
      ? resolve() : reject(new Error("Windows queue or authorization compatibility check failed.")));
    child.stdin.end(JSON.stringify([base, token, directory, revoked]));
  });
  console.log("Windows client verified with real DPAPI outbox; revoked=" + revoked);
}

async function api(base, endpoint, { method = "GET", token, body, headers, raw } = {}) {
  const response = await fetch(base + endpoint, { method, headers: {
    ...(token ? { Authorization: "Bearer " + token } : {}),
    ...(body !== undefined || raw !== undefined ? { "Content-Type": "application/json" } : {}), ...headers,
  }, body: raw ?? (body === undefined ? undefined : JSON.stringify(body)) });
  const content = await response.json().catch(() => null);
  return { status: response.status, body: content, headers: response.headers };
}

function expectStatus(result, status) {
  assert.equal(result.status, status, result.body?.detail);
  assert.equal(result.headers.get("cache-control"), "no-store");
  return result.body;
}

test("Wrangler and local D1 exercise every API and the reporting gate", { timeout: 110_000 }, async () => {
  await mkdir("build", { recursive: true });
  const directory = await mkdtemp(path.resolve("build/worker-api-"));
  const migration = await execute(process.execPath,
    [cli, "d1", "migrations", "apply", "DB", "--local", "--persist-to", directory], { env, windowsHide: true });
  assert.match(migration.stdout, /0001_initial\.sql/);
  assert.match(migration.stdout, /0002_fence_audit\.sql/);
  const hash = value => createHash("sha256").update(value).digest("hex");
  const ownerVersion = hash("owner:" + accessHash + ":" + seed);
  const expiredSession = randomBytes(32).toString("base64url");
  const rotatedSession = randomBytes(32).toString("base64url");
  const expiredCode = randomBytes(32).toString("base64url");
  const timestamp = Date.now() / 1000;
  const sql = "INSERT INTO tokens(digest,purpose,owner_version,expires) VALUES "
    + "('" + hash(expiredSession) + "','session','" + ownerVersion + "'," + (timestamp - 30) + "),"
    + "('" + hash(rotatedSession) + "','session','" + hash("previous version") + "'," + (timestamp + 10000) + "),"
    + "('" + hash(expiredCode) + "','enroll','" + ownerVersion + "'," + (timestamp - 30) + ")";
  await execute(process.execPath,
    [cli, "d1", "execute", "DB", "--local", "--persist-to", directory, "--command", sql], { env, windowsHide: true });

  const guarded = await worker(directory, false, false);
  try {
    for (const endpoint of ["enrollment", "enroll", "reports"]) {
      expectStatus(await api(guarded.base, "/api/" + endpoint, { method: "POST" }), 503);
    }
    expectStatus(await api(guarded.base, "/api/device/status"), 503);
    expectStatus(await api(guarded.base, "/api/login", { method: "POST", body: { password: access, code: "123456" } }), 503);
    const html = await fetch(guarded.base);
    assert.equal(html.status, 200);
    assert.match(await html.text(), /PISKO Device Tracker/);
    assert.match(html.headers.get("content-security-policy"), /frame-ancestors 'none'/);
  } finally { await guarded.stop(); }

  const managed = await worker(directory, true);
  const request = (endpoint, settings) => api(managed.base, "/api/" + endpoint, settings);
  try {
    expectStatus(await request("unknown"), 404);
    expectStatus(await request("devices"), 401);
    expectStatus(await request("devices", { token: expiredSession }), 401);
    expectStatus(await request("devices", { token: rotatedSession }), 401);
    expectStatus(await request("devices", { headers: { Origin: "https://cross-origin.invalid" } }), 403);
    expectStatus(await request("login", { method: "POST", raw: "x".repeat(8200) }), 413);
    expectStatus(await request("login", { method: "POST", raw: "{" }), 422);
    const phase = Date.now() % 30_000;
    if (phase > 26_000) await delay(30_100 - phase);
    const otp = authenticator();
    const wrong = otp === "111111" ? "222222" : "111111";
    expectStatus(await request("login", { method: "POST", body: { password: access, code: wrong } }), 401);
    const first = { method: "POST", body: { password: access, code: otp } };
    const logins = await Promise.all([request("login", first), request("login", first)]);
    assert.deepEqual(logins.map(item => item.status).sort(), [200, 401]);
    const { token } = logins.find(item => item.status === 200).body;
    assert.deepEqual(expectStatus(await request("devices", { token }), 200), []);
    const { code } = expectStatus(await request("enrollment", { method: "POST", token }), 200);
    expectStatus(await request("enroll", { method: "POST", body: { code: expiredCode, name: "Expired fixture" } }), 401);
    const claims = await Promise.all([1, 2].map(() => request("enroll", { method: "POST", body: { code, name: "Synthetic Windows PC" } })));
    assert.deepEqual(claims.map(item => item.status).sort(), [200, 401]);
    const { id, credential } = claims.find(item => item.status === 200).body;
    expectStatus(await request("devices", { token: credential }), 401);
    expectStatus(await request("device/status", { token }), 401);
    assert.equal(expectStatus(await request("device/status", { token: credential }), 200).authorized, true);

    const preferences = expectStatus(await request("settings", { token }), 200);
    assert.equal(preferences.retention_days, 30);
    expectStatus(await request("settings", { method: "PUT", token, body: { retention_days: 0 } }), 422);
    const settings = { retention_days: 1, notifications: true };
    expectStatus(await request("settings", { method: "PUT", token, body: settings }), 200);
    assert.deepEqual(expectStatus(await request("settings", { token }), 200), settings);

    const geometry = { name: "Synthetic fence", latitude: 0, longitude: 0, radius: 500 };
    expectStatus(await request("fences", { method: "POST", token, body: { ...geometry, latitude: 200 } }), 422);
    const { id: fence } = expectStatus(await request("fences", { method: "POST", token, body: geometry }), 200);
    assert.equal(expectStatus(await request("fences", { token }), 200)[0].id, fence);
    const position = (extra = {}) => ({ id: randomUUID(), timestamp: Date.now() / 1000, kind: "position",
      status: "precise", source: "windows", latitude: 0, longitude: 0, accuracy: 10, ...extra });
    const send = body => request("reports", { method: "POST", token: credential, body });
    const instant = Date.now() / 1000;
    expectStatus(await send(position({ timestamp: instant + 180 })), 422);
    expectStatus(await send(position({ timestamp: instant - 90000 })), 410);
    expectStatus(await send(position({ status: "permission_denied" })), 422);
    expectStatus(await send(position({ source: "ip" })), 422);
    const event = { id: randomUUID(), timestamp: instant, kind: "activation", usb: randomBytes(6).toString("hex") };
    assert.equal(expectStatus(await send(event), 200).duplicate, false);
    const outside = position({ latitude: 0.02, timestamp: instant + 0.1 });
    const duplicates = await Promise.all([send(outside), send(outside)]);
    assert.deepEqual(duplicates.map(result => expectStatus(result, 200).duplicate).sort(), [false, true]);
    expectStatus(await send({ ...outside, accuracy: 11 }), 409);
    expectStatus(await send(position({ timestamp: instant + 0.2 })), 200);
    expectStatus(await send(position({ latitude: 0.02, timestamp: instant + 0.3 })), 200);
    const denied = { id: randomUUID(), timestamp: instant + 0.4, kind: "position", status: "permission_denied" };
    expectStatus(await send(denied), 200);
    expectStatus(await send({ ...event, kind: "usb_removed", id: randomUUID() }), 200);
    const device = expectStatus(await request("devices", { token }), 200)[0];
    assert.equal(device.status, "stale");
    assert.equal(device.latest.status, "permission_denied");
    assert.equal(device.online, true);
    const history = expectStatus(await request("history?device=" + id, { token }), 200);
    assert.equal(history.length, 6);
    assert.equal(expectStatus(await request("history?before=" + (instant + 0.2), { token }), 200).length, 3);
    expectStatus(await request("history?before=invalid", { token }), 422);
    const events = expectStatus(await request("events", { token }), 200).map(item => item.kind);
    for (const action of ["login", "enrollment_issued", "enrolled", "activation", "usb_removed", "geofence_enter", "geofence_exit"]) {
      assert.ok(events.includes(action), action);
    }
    expectStatus(await request("fences/" + fence, { method: "DELETE", token }), 200);
    assert.deepEqual(expectStatus(await request("fences", { token }), 200), []);
    await windowsClient(managed.base, credential, directory, false);
    expectStatus(await request("devices/" + id, { method: "DELETE", token }), 200);
    await windowsClient(managed.base, credential, directory, true);
    expectStatus(await request("device/status", { token: credential }), 401);
    expectStatus(await send(position()), 401);
    assert.equal(expectStatus(await request("devices", { token }), 200)[0].revoked, true);
    expectStatus(await request("logout", { method: "POST", token }), 200);
    expectStatus(await request("devices", { token }), 401);
    let throttled = false;
    for (let attempt = 0; attempt < 12; attempt++) {
      const result = await request("login", { method: "POST", body: { password: randomBytes(32).toString("base64url"), code: "123456" } });
      if (result.status === 429) {
        assert.equal(result.headers.get("retry-after"), "60");
        throttled = true;
        break;
      }
      assert.equal(result.status, 401);
    }
    assert.ok(throttled, "per-location login limiter did not throttle");
  } finally { await managed.stop(); }
});
