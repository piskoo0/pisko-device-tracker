# Cloudflare Workers and D1

The existing React dashboard and Windows agent still use the same API routes and JSON fields. The `cloudflare` branch uses Workers and D1. The original FastAPI implementation remains on `fastapi` and `main`.

## Free-tier and billing boundaries

Cloudflare describes D1 on Workers Free as available without a credit card. Use the included `workers.dev` hostname. This configuration does not use Workers Paid, paid storage, Cloudflare Access, or a purchased domain. The no-card claim is verified against Cloudflare's published product and billing information. Account-specific onboarding has not been exercised. If an optional product asks for a payment method, stop at that screen and keep the account on Workers Free. [Cloudflare D1](https://www.cloudflare.com/products/d1/) · [Cloudflare privacy policy](https://www.cloudflare.com/privacypolicy/) · [workers.dev](https://developers.cloudflare.com/workers/configuration/routing/workers-dev/)

| Free allowance | Practical limit |
| --- | --- |
| Workers | 100,000 requests a day, 10 ms CPU per request, 50 subrequests per invocation, and 128 MB memory |
| D1 | 5 million rows read and 100,000 rows written a day, 500 MB per database, 5 GB per account, and seven days of Time Travel |
| Workers Builds | 3,000 build minutes per month and one concurrent build |
| PISKO | Up to 32 geofences. Hourly expiry removes old data in batches. An exhausted D1 daily quota causes requests to fail until midnight UTC. The Windows agent retains retryable reports in its existing encrypted local queue. |

A report can consume several D1 writes because of indexes, summaries and geofence events. Observe usage with synthetic data before approving reporting. Local tests do not measure deployed CPU or quotas. [Worker limits](https://developers.cloudflare.com/workers/platform/limits/) · [Builds limits](https://developers.cloudflare.com/workers/ci-cd/builds/limits-and-pricing/) · [D1 pricing](https://developers.cloudflare.com/d1/platform/pricing/) · [D1 limits](https://developers.cloudflare.com/d1/platform/limits/)

## Prepare locally

From the repository root on the `cloudflare` branch, install dependencies and run the checks. Commands below use npm; on Windows PowerShell, `npm.cmd` and `npx.cmd` also work.

```sh
npm ci
npm ci --prefix dashboard
npm run build
npm run typecheck
npm test
npm run dryrun
```

The repository ships an unbound all-zero D1 ID. Local Wrangler tests use temporary databases. Existing device records, owner sessions, PostgreSQL rows, and real location history stay in their current environment. This change migrates the schema. An approved cloud deployment starts with an empty D1 database.

The owner signs in using a generated 32-byte access key and a six-digit TOTP. Store the access key in your password manager. Workers stores its SHA-256 digest as `PISKO_OWNER_KEY_HASH`. Human passphrases or the previous FastAPI Argon2 hash are unsuitable for this field. Paste the access key into the dashboard’s existing Passphrase field. The TOTP seed is separate from the access key. Changing either secret invalidates prior owner sessions and enrollment codes.

On the trusted Windows PC, you can generate the access key, hash and QR without printing them to the terminal.

```powershell
& .\.venv\Scripts\pythonw.exe worker/tools/owner_setup.py
```

Scan the QR with your iPhone authenticator and verify a code in the window. Save the access key in your password manager, then copy the two secret values into Cloudflare's named Worker secret fields when provisioning is approved. Keep setup private. The QR and values exist only in the running window unless you explicitly copy them.

## Provision only after approval

1. Sign in to a Cloudflare account on **Workers Free**. From the project directory, authorize Wrangler with `npx wrangler login`. Create one D1 database with `npx wrangler d1 create pisko-device-tracker`. Replace the all-zero database ID in an untracked copy of `wrangler.jsonc` named `wrangler.local.jsonc`. [D1 Wrangler commands](https://developers.cloudflare.com/workers/wrangler/commands/d1/)
2. Apply the reviewed schema with `npx wrangler d1 migrations apply DB --config wrangler.local.jsonc --remote`. Keep `PISKO_EXTERNAL_REPORTING` set to `0`. Create the Worker using the Free plan and the same name in the config. Add `PISKO_OWNER_KEY_HASH` and `PISKO_TOTP_SECRET` as encrypted Worker secrets. Use Wrangler's authenticated secret prompts or the dashboard secret fields. [Worker secrets](https://developers.cloudflare.com/workers/configuration/secrets/)
3. When you approve a public dashboard deployment, run `npm run build` and `npx wrangler deploy --config wrangler.local.jsonc`. Verify `/healthz`, sign in with both factors, and verify the owner dashboard has no enrolled devices. Enrollment, device status and report ingestion return 503 while the reporting gate is closed. Keep the Windows PCs on their existing approved endpoint.
4. To connect GitHub after approval, go to **Workers & Pages > pisko-device-tracker > Settings > Builds**. Connect the GitHub App to only the private PISKO repository. Set the branch to `cloudflare` and the root to the repository root. Set the build variables `NODE_VERSION=24` and `PISKO_D1_DATABASE_ID` to your approved D1 ID. Use `npm ci --prefix dashboard && npm run build && npm run typecheck && npm test && npm run build:cloudflare` as the build command and `npx wrangler versions upload --config wrangler.local.jsonc` as the deploy command. This uploads versions with reporting disabled for manual promotion and leaves the active deployment untouched. Disable preview builds. Store only the D1 identifier in the build settings. Runtime secrets belong in the Worker secret settings. [Workers Builds configuration](https://developers.cloudflare.com/workers/ci-cd/builds/configuration/) · [Builds and version uploads](https://developers.cloudflare.com/workers/ci-cd/builds/)
5. After separate approval for external reporting, set `PISKO_EXTERNAL_REPORTING=1` in the approved production configuration and explicitly deploy. Enroll only authorized Windows PCs with new one-time codes. USB registration, visible tray controls, and in-app and Windows location permissions are unchanged. Keep the local or FastAPI deployment available for rollback.

The production API stores digests of device, session and enrollment credentials. TOTP replay and enrollment consume atomically in D1, and revocation is checked during report insertion. Cloudflare stores the SQLite data in its managed service. Consider the applicable retention and account access before approving real location reporting.

## Validation scope

The Wrangler integration suite applied both migrations to a disposable local D1 database and exercised every API route. It verified mandatory TOTP, authenticator and report replay prevention, expired sessions and enrollment codes, rejection of sessions from a rotated owner configuration, device and owner credential separation, revocation, request limits, geofence transitions, and the default reporting gate. On Windows it also ran the existing client's DPAPI outbox and revocation check against that local Worker. The React production build, TypeScript checks, Wrangler dry-run, and the existing 26 Python tests passed.

No Cloudflare account or remote database was provisioned. Live ingress, account-specific signup, deployed quota behavior, cron execution and the GitHub App connection remain to be verified after approval.
