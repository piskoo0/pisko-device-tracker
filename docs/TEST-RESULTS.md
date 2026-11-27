# PISKO Device Tracker 1.0.0 validation

Tested on Windows 11 build 26200 with Python 3.11.9, Node 26.13.0, PyInstaller 6.22.3, and Inno Setup 6. Setup is unsigned.

**Installer SHA-256**

`6DB76F8B267B2319D4D7BF17AA89C2670912F8D237E9FA8A2B826A47141CADC3`

| Check | Result and scope |
| --- | --- |
| Python automated suite | 17 passed. Includes authorized and unauthorized USB recognition, removal and reinsert, local USB revocation, native notification dispatch with synthetic messages, encrypted queue, mocked network disconnect/reconnect, opt-in IP approximation, invalid credentials, rate limiting, HTTPS policy, enrollment reuse, report replay, input validation, device revocation, denied and unavailable payloads, geofencing and retention. |
| Dashboard build | TypeScript and Vite production build succeeded. |
| Chrome browser smoke | Passed over loopback with a dedicated SQLite database. Verified sign-in, all nine pages, one-time enrollment, synthetic report, empty and populated Leaflet views, default absence of external tile requests, theme and sign-out. |
| SQLite migration | Upgrade succeeded and Alembic reported no model drift. |
| PostgreSQL schema | Alembic generated PostgreSQL SQL offline. Live PostgreSQL execution remains unverified. |
| WinRT package | Geolocation binding imports succeeded. The packaged tray application initialized with location reporting disabled. |
| Installer lifecycle | Final installer compiled, installed under a temporary per-user path, launched the installed application, rejected a second process, recovered from a stale lock after a process restart, and removed the executable and uninstall registration. Optional tasks were disabled for the smoke test. |

Initial test runs exposed a too-short synthetic TOTP secret, browser harness issues, and a PowerShell smoke-test registry lookup issue. The fixtures and harnesses were corrected. All reported passes are from later executions. The final pytest run emitted one Starlette deprecation warning about its httpx test client.

## Still to verify on enrolled hardware

- Actual USB arrival and removal broadcasts on the owner's drive. Tests used temporary directories and synthetic Windows messages.
- Windows reboot and sign-in startup. The installer smoke test exercised a process restart.
- Windows privacy prompt, a real GPS or Wi-Fi fix, accuracy, permission revocation and supply of real reports. The tests used synthetic data and did not enable real reporting.
- Physical network loss and recovery, live PostgreSQL, production TLS proxy configuration, and OpenStreetMap requests.
- Interactive installer wizard, optional desktop and startup tasks, and the uninstaller's optional data-removal choice. The automated lifecycle exercised silent installation and removal.
