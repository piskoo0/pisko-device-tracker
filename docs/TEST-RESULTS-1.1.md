# PISKO Device Tracker 1.1.0 validation

Validated locally on Windows 11 build 26200. Collection stayed disabled outside synthetic tests. The installer is unsigned.

**Installer SHA-256**

`44C4B8585CA3B9D93C24F44C6ABD4B70B0A5E41FF0C2E73641E16DB85A2D4A39`

| Check | Result |
| --- | --- |
| Python suite | 22 passed. Coverage includes USB key recognition and state transitions with fixtures, native notification dispatch, enrollment, rate limiting, report replay, encrypted outbox, retry timing, denied/unavailable fallback policy, report retention on a validation error, and device authorization. Starlette emitted one httpx test-client deprecation warning. |
| Offline synchronization | A real loopback connection was unavailable, the DPAPI-encrypted outbox retained the synthetic report, and the same queue delivered it after Uvicorn started. This did not switch off the PC's Wi-Fi or WAN. |
| Device revocation | After durable revocation, the actual loopback status endpoint rejected the device credential. The agent worker returned the terminal authorization status before calling the location provider. Existing API tests also verified that subsequent uploads are rejected. |
| Dashboard | TypeScript and Vite built successfully. Headless Chrome exercised all nine pages, sign-in, synthetic enrollment and reporting, map states, theme and sign-out. At 390 CSS pixels it verified the collapsible menu and content width. |
| Final installer | Inno Setup generated the 1.1.0 artifact. A disposable install launched the windowed agent with collection disabled, blocked a duplicate, recovered after a forced process restart, and uninstalled successfully. Optional startup and desktop tasks were disabled for this run. |
| Cloud configuration | Caddy 2.11.9 validated the proxy configuration using a reserved test hostname. Compose 5.6.0 accepted the deployment model. Python syntax and JSON checks passed. No Docker containers, external ingress, live PostgreSQL session, or certificate issuance were exercised. |

## Resource measurements

Both samples used the packaged app, an isolated profile with tracking off, and a 35-second idle window after warm-up. Process RSS is the Windows working set sampled once per second.

| Release | Median RSS | Peak RSS | Process CPU time |
| --- | ---: | ---: | ---: |
| 1.0.0 | 69.93 MiB | 69.94 MiB | 0.0 s |
| 1.1.0 | 64.81 MiB | 64.81 MiB | 0.0 s |

The samples did not demonstrate a CPU-time reduction at the available accounting resolution. The scheduler removes the 15-second idle poll and backs off repeated network errors from 30 seconds to a five-minute cap. An active idle session can make a lightweight device status request about every five minutes to detect revocation. Visible dashboard refreshes occur every 30 seconds and periodic refresh pauses while the browser tab is hidden. Network bytes and active GPS power were not benchmarked.

## Physical and production checks still open

- **USB insertion, removal and tracking activation.** The physical observer detected removable drive F: at baseline and recorded 2 native notifications and 0 removable-volume transitions. A generic broadcast does not establish insertion or removal of the authorized volume. The owner has not confirmed the requested operation. The separate fixture test does not establish hardware success.
- **Windows startup.** The read-only baseline showed no tracker sign-in startup entry. Windows reported the same boot time during this run. The packaged application restart validated stale-lock recovery.
- **Real Windows GPS/Wi-Fi and accuracy.** The isolated hardware test fixture initialized with collection disabled. No owner-approved permission test, Windows fix, known-reference error measurement, or live IP fallback was performed.
- **Live hosting.** This update produced a deployment package. Public ingress, PostgreSQL, WAN reporting and remote dashboard access require an approved host and separate testing.
- **Installer scope.** Interactive settings, optional startup enrollment, and installation over an existing live user profile were outside the clean temporary installer smoke.

See [the security audit](SECURITY-1.1.md), [the physical test procedure](HARDWARE-1.1.md), and [the cloud configuration](CLOUD-1.1.md).
