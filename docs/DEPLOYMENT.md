# Local setup and deployment

## Local development on Windows

From the project directory, create a Python 3.11 virtual environment and install the dependencies.

```powershell
py -3.11 -m venv .venv
& .\.venv\Scripts\python.exe -m pip install -r requirements.txt
npm.cmd --prefix dashboard ci
npm.cmd --prefix dashboard run build
& .\.venv\Scripts\python.exe -m alembic upgrade head
& .\.venv\Scripts\python.exe -m pisko.admin configure
```

Scan the printed QR in your authenticator. Set the generated values in the shell that will run the server. Use single quotes around the password hash in PowerShell to preserve its dollar signs. Set `PISKO_OWNER_HASH` and `PISKO_TOTP_SECRET` via private environment injection and clear the setup output when finished. Never commit either value. Run:

```powershell
& .\.venv\Scripts\python.exe -m uvicorn pisko.backend:app --host 127.0.0.1 --port 8765
```

Open `http://127.0.0.1:8765` on the same PC. The development dashboard is served by FastAPI once built. Run Python tests with `& .\.venv\Scripts\python.exe -m pytest -q`. To rebuild Setup, pass the installed Inno Setup compiler path to `installer/build.ps1 -Compiler`.

## Private server

Install the backend-only dependencies with `python -m pip install -r requirements-server.txt`. Provision PostgreSQL with a dedicated database and restricted service account. Set `PISKO_DATABASE_URL` to a private `postgresql+psycopg://` connection string. Require verified database TLS for a remote database. Apply the migration with a separate deployment identity and grant the runtime identity only the table and sequence privileges it needs. Store and inject all secrets via your hosting environment. Deploy the source and compiled dashboard as one origin.

Use one Uvicorn worker behind a TLS reverse proxy with a trusted certificate. Bind the service to loopback or a private socket, set `PISKO_REQUIRE_HTTPS=1`, and configure proxy headers to be accepted only from the proxy. The proxy must replace incoming forwarded headers, enforce HTTPS, and cap request sizes. Restrict dashboard access to your authorized network where feasible. The built-in rate limit is per process. Enforce stricter proxy limits if publishing outside a private network.

The backend purges expired records on startup and periodically. Protect and expire snapshots and backups separately. For an on-demand cleanup, run `python -m pisko.admin purge`. Configure logs to avoid authentication headers and report payloads. Keep the Windows app and all dependencies updated.

Phase 9 mobile scope is deferred. A future Flutter client can reuse one-time enrollment and report endpoints after Android and iOS consent, battery behavior, and platform-specific background permissions are designed and tested.
