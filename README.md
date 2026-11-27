# PISKO Device Tracker

A private, owner-operated device tracker for Windows 11. The tray app starts tracking after it detects an explicitly registered USB volume. After activation, removing the USB leaves tracking active. The app is installed per user and runs after sign-in when you enable startup.

- [Windows user manual](docs/USER-MANUAL.md)
- [Backend setup, dashboard, and deployment](docs/DEPLOYMENT.md)
- [1.1.0 security review](docs/SECURITY-1.1.md)
- [1.1.0 release validation](docs/TEST-RESULTS-1.1.md)
- [Cloudflare Workers and D1 deployment](docs/CLOUDFLARE-DEPLOYMENT.md)
- [FastAPI Render deployment package](docs/RENDER-DEPLOYMENT.md)
- [Cloud deployment package](docs/CLOUD-1.1.md) · [Physical QA procedure](docs/HARDWARE-1.1.md)

`release/PISKO Device Tracker 1.1.0 Setup.exe` installs the Windows application. The backend and React dashboard run as a separate service. For local use, start the service on loopback, create an owner login, and enroll the PC from the dashboard.

Prepare a removable drive with the installer and one-click launcher using the [USB installation and managed deployment guide](docs/USB-DEPLOYMENT.md).

The USB manager is built into the tray application. A registered USB can activate each enrolled PC on which you explicitly trust its key. Location capture is gated by application consent and Windows location permissions. Keep the tray process running for automatic activation.

## Source layout

| Path | Contents |
| --- | --- |
| `agent.py` and `pisko/agent_core.py` | Windows tray, USB registration, location and synchronization |
| `pisko/backend.py` and `pisko/admin.py` | FastAPI, owner setup, retention and authorization |
| `dashboard/` | React, TypeScript and Leaflet |
| `migrations/` | Alembic schema |
| `installer/` | PyInstaller and Inno Setup build, icon and smoke test |
| `tests/` | Automated tests using synthetic inputs |
