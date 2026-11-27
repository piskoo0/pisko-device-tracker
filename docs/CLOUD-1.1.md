# Private cloud deployment

The deployment package targets a single Linux VM with Docker Engine and Compose, host-managed Caddy 2.10 or newer, and a private PostgreSQL instance. It uses loopback between Caddy and the backend. PostgreSQL connection strings must use `sslmode=verify-full`. The same HTTPS origin serves the API and dashboard. The package was prepared locally. Provisioning, DNS changes, certificate issuance and external reporting require approval.

## Prepare the host

1. On an approved Linux host, install supported Docker Engine with Compose and Caddy. Allow inbound TCP 80 and 443 for the dashboard and ACME. Restrict SSH to your management network. Keep port 8765 and PostgreSQL private.
2. Point your approved dashboard hostname at the VM. Set `PISKO_DOMAIN` in the Caddy service environment. Place `deploy/Caddyfile` in the host Caddy configuration. Validate it with `caddy validate --config /etc/caddy/Caddyfile`. Configure the host service's deployment lifecycle and persistent certificate storage. [Automatic HTTPS](https://caddyserver.com/docs/automatic-https)
3. Create a database and separate migration and runtime identities. Keep the migration identity as schema owner. Grant the runtime identity CONNECT on the database and USAGE on the application schema. Grant SELECT, INSERT, UPDATE and DELETE for `devices`, `reports`, `secrets`, `events` and `config`; grant USAGE on the event ID sequence. Keep schema creation, DDL and superuser privileges with deployment administration. Scope inbound PostgreSQL access to the app host. Use a trusted server certificate and an explicit trusted CA file or `sslrootcert=system` where supported.
4. Run the existing owner setup utility locally. Store the Argon2 hash and TOTP seed in `deploy/secrets/owner_hash` and `deploy/secrets/totp_secret`. Store migration and runtime DSNs in `deploy/secrets/migration_db_url` and `deploy/secrets/runtime_db_url`. Use files readable only by container UID 10001 and trusted host administrators. Keep the containing directory restricted and exclude it from copies and backups. Compose mounts separate secrets in each container. [Compose secrets](https://docs.docker.com/compose/how-tos/use-secrets)

## Deploy after approval

From the project root, run `docker compose -f deploy/compose.json config --quiet`. Build the image with `docker compose -f deploy/compose.json build migrate`. Run the initial migration with `docker compose -f deploy/compose.json run --rm migrate` and apply runtime grants. Then run `docker compose -f deploy/compose.json up -d`. The startup dependency requires a successful migration before the app starts. [Compose startup order](https://docs.docker.com/compose/how-tos/startup-order)

Verify TLS and unauthenticated API denial from an approved client. Confirm that 8765 and PostgreSQL are unreachable externally. Test owner sign-in and synthetic enrollment first. Enroll an actual PC and enable location collection only after separate approval. Keep database backups encrypted and ensure restoration drills honor the retention policy. Run one application worker with this package because rate limiting is process-local.

For updates, take a private backup, retain the previous app image, apply the reviewed migration while the service is stopped if required, and verify the smoke checks after restart. Roll back the app image only when the migration is compatible. Restore the database snapshot when rollback requires reversing an incompatible migration.
