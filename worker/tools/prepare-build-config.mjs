import { readFileSync, writeFileSync, existsSync } from "node:fs";

const id = process.env.PISKO_D1_DATABASE_ID?.trim();
const uuid = /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;
if (!id || !uuid.test(id) || id === "00000000-0000-0000-0000-000000000000") {
  throw new Error("Set PISKO_D1_DATABASE_ID to the approved Cloudflare D1 database ID.");
}
const blueprint = JSON.parse(readFileSync("wrangler.jsonc", "utf8"));
blueprint.d1_databases.find(database => database.binding === "DB").database_id = id;
blueprint.vars.PISKO_EXTERNAL_REPORTING = "0";
const output = JSON.stringify(blueprint, null, 2) + "\n";
const destination = "wrangler.local.jsonc";
if (existsSync(destination)) {
  if (readFileSync(destination, "utf8") !== output) {
    throw new Error("Existing local Wrangler config was preserved. Review it before using the Builds helper.");
  }
} else {
  writeFileSync(destination, output, { flag: "wx" });
}
console.log("Prepared an untracked Wrangler configuration. External reporting remains off.");
