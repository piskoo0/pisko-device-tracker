const encoder = new TextEncoder();
export const hex = (bytes: Uint8Array) => Array.from(bytes, byte => byte.toString(16).padStart(2, "0")).join("");
export function randomKey(length = 32) {
  const bytes = crypto.getRandomValues(new Uint8Array(length));
  return btoa(String.fromCharCode(...bytes)).replaceAll("+", "-").replaceAll("/", "_").replace(/=+$/, "");
}
export async function digest(value: string) {
  return hex(new Uint8Array(await crypto.subtle.digest("SHA-256", encoder.encode(value))));
}
export function fixedEqual(left: string, right: string) {
  if (left.length !== right.length) return false;
  let differences = 0;
  for (let i = 0; i < left.length; i++) differences |= left.charCodeAt(i) ^ right.charCodeAt(i);
  return differences === 0;
}
const alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";
export function decodeSeed(seed: string) {
  const normalized = seed.toUpperCase();
  if (!/^[A-Z2-7]{26,64}$/.test(normalized)) throw new Error("Invalid TOTP configuration");
  const bytes = new Uint8Array(Math.floor(normalized.length * 5 / 8));
  let value = 0, bits = 0, index = 0;
  for (const char of normalized) {
    value = (value << 5) | alphabet.indexOf(char);
    bits += 5;
    if (bits >= 8) {
      bits -= 8;
      bytes[index++] = (value >>> bits) & 255;
    }
  }
  return bytes;
}
export async function totp(secret: Uint8Array<ArrayBuffer>, counter: number) {
  const payload = new ArrayBuffer(8);
  new DataView(payload).setBigUint64(0, BigInt(counter));
  const key = await crypto.subtle.importKey("raw", secret, { name: "HMAC", hash: "SHA-1" }, false, ["sign"]);
  const mac = new Uint8Array(await crypto.subtle.sign("HMAC", key, payload));
  const offset = mac[mac.length - 1] & 15;
  const value = new DataView(mac.buffer).getUint32(offset) & 0x7fffffff;
  return String(value % 1_000_000).padStart(6, "0");
}
