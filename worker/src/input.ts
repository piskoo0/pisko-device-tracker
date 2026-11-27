export class HttpError extends Error {
  constructor(readonly status: number, detail: string, readonly retry?: string) { super(detail); }
}

export type Payload = Record<string, unknown>;
export async function readBody(request: Request): Promise<Payload> {
  const length = request.headers.get("content-length");
  if (length !== null && (!/^\d{1,5}$/.test(length) || Number(length) > 8192)) {
    throw new HttpError(413, "Request body is too large");
  }
  const reader = request.body?.getReader();
  if (!reader) throw new HttpError(422, "JSON object required");
  const bytes = new Uint8Array(8192);
  let size = 0;
  while (true) {
    const chunk = await reader.read();
    if (chunk.done) break;
    if (size + chunk.value.byteLength > bytes.length) {
      await reader.cancel();
      throw new HttpError(413, "Request body is too large");
    }
    bytes.set(chunk.value, size);
    size += chunk.value.byteLength;
  }
  try {
    const input: unknown = JSON.parse(new TextDecoder("utf-8", { fatal: true, ignoreBOM: false }).decode(bytes.subarray(0, size)));
    if (typeof input !== "object" || !input || Array.isArray(input)) throw new Error();
    return input as Payload;
  } catch {
    throw new HttpError(422, "JSON object required");
  }
}

export function string(value: unknown, min: number, max: number, field: string) {
  if (typeof value !== "string" || value.length < min || value.length > max || value.includes("\0")) {
    throw new HttpError(422, "Invalid " + field);
  }
  return value;
}

export function number(value: unknown, min: number, max: number, field: string, integer = false) {
  if (typeof value !== "number" || !Number.isFinite(value) || value < min || value > max || (integer && !Number.isInteger(value))) {
    throw new HttpError(422, "Invalid " + field);
  }
  return value;
}

function optionalNumber(value: unknown, min: number, max: number, field: string) {
  return value == null ? null : number(value, min, max, field);
}

export function reading(input: Payload) {
  const id = string(input.id, 36, 36, "report ID").toLowerCase();
  if (!/^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/.test(id)) throw new HttpError(422, "Invalid report ID");
  const kind = input.kind;
  if (kind !== "position" && kind !== "activation" && kind !== "usb_removed") throw new HttpError(422, "Invalid report kind");
  const status = input.status ?? "unavailable";
  if (status !== "precise" && status !== "approximate" && status !== "unavailable" && status !== "permission_denied") {
    throw new HttpError(422, "Invalid location status");
  }
  const latitude = optionalNumber(input.latitude, -90, 90, "latitude");
  const longitude = optionalNumber(input.longitude, -180, 180, "longitude");
  const accuracy = optionalNumber(input.accuracy, Number.MIN_VALUE, 40_000_000, "accuracy");
  const source = input.source ?? null;
  if (source !== null && source !== "windows" && source !== "ip") throw new HttpError(422, "Invalid source");
  if (status === "precise" || status === "approximate") {
    if (kind !== "position" || latitude === null || longitude === null || accuracy === null ||
        (status === "precise" && accuracy > 100)) throw new HttpError(422, "Invalid location fix");
  } else if (latitude !== null || longitude !== null || accuracy !== null) {
    throw new HttpError(422, "Unavailable location cannot contain coordinates");
  }
  if (source === "ip" && (status !== "approximate" || accuracy === null || accuracy < 1000)) {
    throw new HttpError(422, "IP estimates must be approximate");
  }
  const usb = input.usb == null ? null : string(input.usb, 12, 12, "USB ID");
  if ((usb !== null && !/^[0-9a-f]{12}$/.test(usb)) || (usb === null && kind !== "position")) {
    throw new HttpError(422, "Invalid USB ID");
  }
  return { id, timestamp: number(input.timestamp, Number.MIN_VALUE, Number.MAX_SAFE_INTEGER, "timestamp"),
    kind, status, source, latitude, longitude, accuracy, battery: optionalNumber(input.battery, 0, 100, "battery"),
    os: string(input.os ?? "Windows", 0, 100, "operating system"), usb,
    interval: number(input.interval ?? 300, 60, 86400, "interval", true) };
}
export type Reading = ReturnType<typeof reading>;

export function fence(input: Payload) {
  return { name: string(input.name, 1, 80, "name"), latitude: number(input.latitude, -90, 90, "latitude"),
    longitude: number(input.longitude, -180, 180, "longitude"), radius: number(input.radius, 50, 100000, "radius") };
}
export type Fence = ReturnType<typeof fence> & { id: string };
