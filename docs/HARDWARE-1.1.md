# Physical validation for Windows 11

The physical workflow requires an authorized USB, the signed-in owner, a separate approval to enable the local-only location test, and a manual reboot after saving work. Geolocation accuracy is compared qualitatively against a known nearby reference and the provider's stated radius. Store only the error distance or a pass range in shared evidence.

## USB and local location

The read-only observer uses actual Win32 notifications and mounted removable-volume changes. It records UTC timestamps, drive letters and event type only. Start it from the project root with the project interpreter and add the project root to PYTHONPATH if running it by filename. The release run writes `build/physical-usb-1.1.jsonl`.

After local-only location approval, start `python -m tests.local_hardware_lab prepare <new-lab-folder>` from the project interpreter, or run the script with PYTHONPATH set to the project root. It prepares an isolated Windows profile and listens on a dynamically selected loopback port. Launch the packaged tracker with LOCALAPPDATA set to the lab's `profile` directory in that child process only. Register the identified authorized USB using the tracker UI, then safely eject it before enabling location. Select Enable location reporting and approve the Windows consent dialog. Verify the settings show enabled, active false. Reinsert the registered USB and verify a native volume arrival, an activation event and a location or unavailable report. Safely remove the drive and verify the removal event and the next scheduled report. The durable `summary` mode prints status, timestamps, estimated accuracy, source and outbox count without coordinates.

An actual Windows fix and the IP fallback are separate checks. Verify fallback behavior only with an approved provider and a Windows-unavailable state. A permission denial must never trigger the IP provider. Establish the reference and record error distance without sharing the precise coordinates.

During actual network testing, use the authorized connection controls and allow the queue to grow while the service is unavailable. Restore connectivity and check that counts fall and report IDs appear once. Leave the test backend on loopback unless separate external reporting approval is granted.

## Startup

After the owner authorizes startup and installs 1.1.0, record the Windows boot time and whether the tracker startup entry is present. Restart Windows manually, sign in to the same account and verify that the tray icon appears without a settings or console window. Compare the new boot time to the prior boot time and verify a new packaged tracker process with the tray argument. Test with collection disabled unless the owner has already approved real reporting for the intended endpoint.
