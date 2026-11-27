import { decodeSeed, digest, fixedEqual, hex, randomKey, totp } from "./crypto";
import { fence, HttpError, number, readBody, reading, string } from "./input";
import type { Fence, Reading } from "./input";

type Limiter = { limit(input: { key: string }): Promise<{ success: boolean }> };
type Env = {
  DB: D1Database;
  ASSETS: Fetcher;
  LOGIN_LIMIT: Limiter;
  API_LIMIT: Limiter;
  PISKO_OWNER_KEY_HASH?: string;
  PISKO_TOTP_SECRET?: string;
  PISKO_EXTERNAL_REPORTING?: string;
};
type Device = { id: string; name: string; revoked: number; seen: number; latest_fix: string | null; latest_report: string | null };
const DAY = 86400;
const nowSeconds = () => Date.now() / 1000;
const dbRow = <T>(db: D1Database, sql: string, ...parameters: (string | number | null)[]) =>
  db.prepare(sql).bind(...parameters).first<T>();
const dbRows = async <T>(db: D1Database, sql: string, ...parameters: (string | number | null)[]) =>
  (await db.prepare(sql).bind(...parameters).all<T>()).results;
const audit = (db: D1Database, time: number, kind: string, detail: string) =>
  db.prepare("INSERT INTO events(timestamp,kind,detail) VALUES(?,?,?)").bind(time, kind, detail);

function security(response: Response) {
  const output = new Response(response.body, response);
  output.headers.set("Cache-Control", "no-store");
  output.headers.set("X-Content-Type-Options", "nosniff");
  output.headers.set("Referrer-Policy", "no-referrer");
  output.headers.set("Content-Security-Policy", "default-src 'self'; img-src 'self' data: https://tile.openstreetmap.org; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'");
  output.headers.set("Strict-Transport-Security", "max-age=31536000");
  return output;
}

function bearer(request: Request) {
  const match = /^Bearer ([A-Za-z0-9_-]{32,128})$/i.exec(request.headers.get("authorization") ?? "");
  if (!match) throw new HttpError(401, "Authentication required");
  return digest(match[1]);
}

async function ownerSettings(env: Env) {
  const hash = env.PISKO_OWNER_KEY_HASH ?? "";
  const seed = env.PISKO_TOTP_SECRET ?? "";
  if (!/^[0-9a-f]{64}$/.test(hash)) throw new HttpError(503, "Owner authentication is unconfigured");
  try {
    return { hash, secret: decodeSeed(seed), version: await digest("owner:" + hash + ":" + seed.toUpperCase()) };
  } catch {
    throw new HttpError(503, "Owner authentication is unconfigured");
  }
}

async function owner(request: Request, env: Env, now: number) {
  const tokenDigest = await bearer(request);
  const { version } = await ownerSettings(env);
  if (!await dbRow(env.DB, "SELECT 1 FROM tokens WHERE digest=? AND purpose='session' AND owner_version=? AND expires>?",
    tokenDigest, version, now)) throw new HttpError(401, "Session expired or invalid");
  return { tokenDigest, version };
}

async function login(request: Request, env: Env, now: number) {
  const input = await readBody(request);
  const password = string(input.password, 1, 256, "owner access key");
  const code = string(input.code, 6, 6, "authenticator code");
  if (!/^\d{6}$/.test(code)) throw new HttpError(422, "Invalid authenticator code");
  const settings = await ownerSettings(env);
  if (!/^[A-Za-z0-9_-]{43}$/.test(password) || !fixedEqual(await digest(password), settings.hash)) {
    throw new HttpError(401, "Invalid credentials");
  }
  const db = env.DB;
  const minute = Math.floor(now / 60);
  const limit = await dbRow(db, `INSERT INTO otp_attempts(minute,attempts) VALUES(?,1)
    ON CONFLICT(minute) DO UPDATE SET attempts=attempts+1 WHERE attempts<8 RETURNING attempts`, minute);
  if (!limit) throw new HttpError(429, "Too many authenticator attempts", "60");
  const counter = Math.floor(now / 30);
  if (!fixedEqual(code, await totp(settings.secret, counter))) {
    await audit(db, now, "login_denied", "Owner authenticator").run();
    throw new HttpError(401, "Invalid credentials");
  }
  const token = randomKey();
  const marker = await digest("otp:" + settings.version + ":" + counter);
  const tokenDigest = await digest(token);
  const first = db.prepare("INSERT OR IGNORE INTO tokens VALUES(?,'otp',?,?)").bind(marker, settings.version, now + 90);
  const batch = await db.batch([
    first,
    db.prepare("INSERT INTO tokens SELECT ?, 'session', ?, ? WHERE changes()=1").bind(tokenDigest, settings.version, now + 28800),
    db.prepare("INSERT INTO events(timestamp,kind,detail) SELECT ?, 'login', 'Owner session' WHERE changes()=1").bind(now),
  ]);
  if (!batch[0].meta.changes) throw new HttpError(401, "Use a fresh authenticator code");
  return { token };
}

async function enroll(request: Request, env: Env, now: number) {
  const input = await readBody(request);
  const code = string(input.code, 32, 128, "enrollment code");
  const name = string(input.name, 1, 100, "device name");
  const { version } = await ownerSettings(env);
  const credential = randomKey(48);
  const id = hex(crypto.getRandomValues(new Uint8Array(16)));
  const saved = await dbRow(env.DB, `INSERT INTO devices(id,digest,name,enrollment_digest)
    SELECT ?,?,?,digest FROM tokens WHERE digest=? AND purpose='enroll' AND owner_version=? AND expires>? RETURNING id`,
  id, await digest(credential), name, await digest(code), version, now);
  if (!saved) throw new HttpError(401, "Invalid or expired enrollment code");
  return { id, credential };
}

async function settings(db: D1Database) {
  const row = await dbRow<{ retention_days: number; notifications: number }>(db,
    "SELECT retention_days,notifications FROM settings WHERE id=1");
  if (!row) throw new Error("Database schema is unavailable");
  return { retention_days: row.retention_days, notifications: row.notifications === 1 };
}

async function purge(db: D1Database, now: number) {
  const cutoff = now - (await settings(db)).retention_days * DAY;
  await db.batch([
    db.prepare("DELETE FROM reports WHERE rowid IN (SELECT rowid FROM reports WHERE timestamp<? LIMIT 1000)").bind(cutoff),
    db.prepare("DELETE FROM tokens WHERE digest IN (SELECT digest FROM tokens WHERE expires<? LIMIT 1000)").bind(now),
    db.prepare("DELETE FROM events WHERE id IN (SELECT id FROM events WHERE timestamp<? LIMIT 1000)").bind(now - 90 * DAY),
    db.prepare("DELETE FROM otp_attempts WHERE minute<?").bind(Math.floor(now / 60) - 60),
    db.prepare("UPDATE devices SET latest_fix=NULL,fix_at=NULL WHERE fix_at<?").bind(cutoff),
    db.prepare("UPDATE devices SET latest_report=NULL,report_at=NULL WHERE report_at<?").bind(cutoff),
  ]);
}

function fenceCandidate(fence: Fence, report: Reading) {
  const radians = (degrees: number) => degrees * Math.PI / 180;
  const lat1 = radians(fence.latitude), lat2 = radians(report.latitude!);
  const lonDelta = radians(report.longitude! - fence.longitude);
  const factor = Math.sin((lat2 - lat1) / 2) ** 2 + Math.cos(lat1) * Math.cos(lat2) * Math.sin(lonDelta / 2) ** 2;
  const distance = 12742000 * Math.asin(Math.sqrt(Math.min(1, factor)));
  return Math.abs(distance - fence.radius) <= report.accuracy! ? null : Number(distance < fence.radius);
}

async function receive(request: Request, db: D1Database, now: number) {
  const credential = await bearer(request);
  const device = await dbRow<{ id: string }>(db, "SELECT id FROM devices WHERE digest=? AND revoked=0", credential);
  if (!device) throw new HttpError(401, "Device credential invalid or revoked");
  const report = reading(await readBody(request));
  if (report.timestamp > now + 120) throw new HttpError(422, "Report timestamp is in the future");
  const preferences = await settings(db);
  if (report.timestamp < now - DAY * preferences.retention_days) throw new HttpError(410, "Report expired");
  const candidates: Record<string, number> = {};
  if (report.latitude !== null && preferences.notifications && now - report.timestamp <= Math.max(900, report.interval * 3)) {
    for (const fence of await dbRows<Fence>(db, "SELECT * FROM fences")) {
      const inside = fenceCandidate(fence, report);
      if (inside !== null) candidates[fence.id] = inside;
    }
  }
  const data = JSON.stringify(report);
  const saved = await dbRow(db, `INSERT INTO reports(device,id,timestamp,received,data,fence_candidates)
    SELECT id,?,?,?,?,? FROM devices WHERE digest=? AND revoked=0 AND ? >=
      (? - 86400 * (SELECT retention_days FROM settings WHERE id=1))
    ON CONFLICT(device,id) DO NOTHING RETURNING id`,
  report.id, report.timestamp, now, data, JSON.stringify(candidates), credential, report.timestamp, now);
  if (saved) return { duplicate: false };
  const conflict = await dbRow<{ data: string | null }>(db, `SELECT reports.data FROM devices LEFT JOIN reports
    ON reports.device=devices.id AND reports.id=? WHERE devices.digest=? AND devices.revoked=0`, report.id, credential);
  if (!conflict) throw new HttpError(401, "Device credential invalid or revoked");
  if (conflict.data === null) throw new HttpError(410, "Report expired");
  if (conflict.data !== data) throw new HttpError(409, "Report identifier already used");
  return { duplicate: true };
}

async function deviceList(db: D1Database, now: number) {
  const cutoff = now - DAY * (await settings(db)).retention_days;
  return (await dbRows<Device>(db, "SELECT id,name,revoked,seen,latest_fix,latest_report FROM devices ORDER BY name")).map(row => {
    const latest: Reading | null = row.latest_report ? JSON.parse(row.latest_report) : null;
    let fix: Reading | null = row.latest_fix ? JSON.parse(row.latest_fix) : null;
    if (fix && fix.timestamp < cutoff) fix = null;
    const timeout = Math.max(900, (latest?.interval ?? 300) * 3);
    const stale = fix && (now - fix.timestamp > timeout || (latest && latest.timestamp > fix.timestamp && latest.latitude === null));
    return { id: row.id, name: row.name, revoked: !!row.revoked, online: !!(row.seen && !row.revoked && now - row.seen <= timeout),
      seen: row.seen || null, fix, latest: latest && latest.timestamp >= cutoff ? latest : null,
      status: fix ? (stale ? "stale" : fix.status) : "unavailable" };
  });
}

async function history(db: D1Database, url: URL, now: number) {
  const device = url.searchParams.get("device");
  const before = url.searchParams.get("before");
  const cutoff = now - DAY * (await settings(db)).retention_days;
  const until = before === null ? Number.MAX_SAFE_INTEGER : number(Number(before), 0, Number.MAX_SAFE_INTEGER, "history cursor");
  if (device !== null && !/^[0-9a-f]{32}$/.test(device)) throw new HttpError(422, "Invalid device filter");
  const query = "SELECT device,data FROM reports WHERE timestamp>=? AND timestamp<?";
  const rows = device ? await dbRows<{ device: string; data: string }>(
    db, query + " AND device=? ORDER BY timestamp DESC LIMIT 250", cutoff, until, device
  ) : await dbRows<{ device: string; data: string }>(db, query + " ORDER BY timestamp DESC LIMIT 250", cutoff, until);
  return rows.map(row => ({ device: row.device, ...JSON.parse(row.data) }));
}

const gated = new Set(["/api/enrollment", "/api/enroll", "/api/reports", "/api/device/status"]);
const ownerRoutes = new Set([
  "POST /api/logout", "POST /api/enrollment", "GET /api/devices", "GET /api/history",
  "GET /api/events", "GET /api/settings", "PUT /api/settings", "GET /api/fences", "POST /api/fences",
]);

async function api(request: Request, env: Env, url: URL) {
  const path = url.pathname;
  const route = request.method + " " + path;
  const db = env.DB, now = nowSeconds();
  const origin = request.headers.get("origin");
  if (origin && origin !== url.origin) throw new HttpError(403, "Cross-origin requests are forbidden");
  if (gated.has(path) && env.PISKO_EXTERNAL_REPORTING !== "1") throw new HttpError(503, "External device reporting is disabled");
  const address = request.headers.get("CF-Connecting-IP") ?? "local";
  const isLogin = path === "/api/login" || path === "/api/enroll";
  if (!(await (isLogin ? env.LOGIN_LIMIT : env.API_LIMIT).limit({ key: address + (isLogin ? path : "") })).success) {
    throw new HttpError(429, "Too many requests", "60");
  }
  if (route === "POST /api/login") return login(request, env, now);
  if (route === "POST /api/enroll") return enroll(request, env, now);
  if (route === "POST /api/reports") return receive(request, db, now);
  if (route === "GET /api/device/status") {
    if (!await dbRow(db, "SELECT 1 FROM devices WHERE digest=? AND revoked=0", await bearer(request))) {
      throw new HttpError(401, "Device credential invalid or revoked");
    }
    return { authorized: true };
  }
  const deviceDelete = request.method === "DELETE" && /^\/api\/devices\/([0-9a-f]{32})$/.exec(path);
  const fenceDelete = request.method === "DELETE" && /^\/api\/fences\/([0-9a-f]{24})$/.exec(path);
  if (!ownerRoutes.has(route) && !deviceDelete && !fenceDelete) throw new HttpError(404, "Unknown API endpoint");
  const session = await owner(request, env, now);
  switch (route) {
    case "POST /api/logout":
      await db.prepare("DELETE FROM tokens WHERE digest=? AND purpose='session'").bind(session.tokenDigest).run();
      return { ok: true };
    case "POST /api/enrollment": {
      const code = randomKey();
      await db.batch([db.prepare("INSERT INTO tokens VALUES(?,'enroll',?,?)").bind(await digest(code), session.version, now + 600),
        audit(db, now, "enrollment_issued", "Valid for ten minutes")]);
      return { code };
    }
    case "GET /api/devices": return deviceList(db, now);
    case "GET /api/history": return history(db, url, now);
    case "GET /api/events":
      return dbRows(db, "SELECT timestamp,kind,detail FROM events WHERE timestamp>=? ORDER BY id DESC LIMIT 250", now - 90 * DAY);
    case "GET /api/settings": return settings(db);
    case "PUT /api/settings": {
      const input = await readBody(request);
      const days = number(input.retention_days ?? 30, 1, 90, "retention days", true);
      const notifications = input.notifications ?? true;
      if (typeof notifications !== "boolean") throw new HttpError(422, "Invalid notification setting");
      await db.batch([db.prepare("UPDATE settings SET retention_days=?,notifications=? WHERE id=1").bind(days, Number(notifications)),
        audit(db, now, "settings_updated", "Retention and notifications")]);
      await purge(db, now);
      return { retention_days: days, notifications };
    }
    case "GET /api/fences": return dbRows<Fence>(db, "SELECT * FROM fences ORDER BY name");
    case "POST /api/fences": {
      const value = fence(await readBody(request));
      const id = hex(crypto.getRandomValues(new Uint8Array(12)));
      const saved = await dbRow(db, `INSERT INTO fences(id,name,latitude,longitude,radius)
        SELECT ?,?,?,?,? WHERE (SELECT count(*) FROM fences)<32 RETURNING id`, id, value.name, value.latitude, value.longitude, value.radius);
      if (!saved) throw new HttpError(409, "This Worker supports up to 32 geofences");
      return { id };
    }
  }
  if (deviceDelete) {
    const row = await dbRow(db, "UPDATE devices SET revoked=1 WHERE id=? RETURNING id", deviceDelete[1]);
    if (!row) throw new HttpError(404, "Device not found");
    return { ok: true };
  }
  if (fenceDelete) {
    await db.prepare("DELETE FROM fences WHERE id=?").bind(fenceDelete[1]).run();
    return { ok: true };
  }
  throw new HttpError(404, "Unknown API endpoint");
}

export default {
  async fetch(request, env) {
    try {
      const url = new URL(request.url);
      if (url.protocol !== "https:" && !["127.0.0.1", "localhost", "[::1]"].includes(url.hostname)) {
        throw new HttpError(400, "HTTPS is required");
      }
      if (request.method === "GET" && url.pathname === "/healthz") {
        if (!await dbRow(env.DB, "SELECT 1 FROM settings WHERE id=1")) throw new HttpError(503, "Database unavailable");
        return security(new Response(null, { status: 200 }));
      }
      if (url.pathname === "/api" || url.pathname.startsWith("/api/")) {
        return security(Response.json(await api(request, env, url)));
      }
      return security(await env.ASSETS.fetch(request));
    } catch (error) {
      if (error instanceof HttpError) {
        const headers = error.retry ? { "Retry-After": error.retry } : undefined;
        return security(Response.json({ detail: error.message }, { status: error.status, headers }));
      }
      return security(Response.json({ detail: "Service temporarily unavailable" }, { status: 503 }));
    }
  },
  async scheduled(_timer, env) {
    await purge(env.DB, nowSeconds());
  },
} satisfies ExportedHandler<Env>;
