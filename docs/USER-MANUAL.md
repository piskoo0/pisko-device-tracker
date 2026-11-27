# PISKO Device Tracker

## First use

Install from the setup wizard. Open your private dashboard and sign in with the owner passphrase and authenticator code. In My Devices, generate a one-time enrollment code. In the Windows application, enter the backend origin and select Enroll this PC.

Connect a removable USB drive and use Register USB. Select the drive letter carefully. The wizard writes one dedicated key file to its root. Leave the USB activation option checked to arm the tracker. Review Windows location settings, then select Enable location reporting and confirm. A registered drive that is already attached activates the tracker immediately.

Subsequent connections of registered USB drives activate tracking while the tray agent is running. Tracking continues after removal. If you enabled startup, Windows starts the tracker after you sign in. Use the tray menu to pause, resume, disable, or exit. Disable clears pending local reports and requires a fresh in-app consent step before capture resumes.

## Locations and settings

The dashboard shows the last reported location, estimated accuracy, fix time, and device availability. A device with no usable report has no marker. Stale markers show a previous fix. Precise means Windows estimated accuracy within 100 meters. Online status is estimated from recent server contact.

OpenStreetMap tiles are opt-in in each map view. Loading them sends viewport tile requests to OpenStreetMap. Precision depends on the Windows location provider. If you operate an IP lookup service, you can optionally supply an HTTPS endpoint. The tracker queries it only when Windows has granted access and cannot produce a fix. The endpoint must accept GET and return latitude, longitude and accuracy_m as JSON. IP estimates are marked approximate. To authorize the same USB on another PC, register it there and confirm use of its existing key. Use Settings to manage server retention and geofence notices. On the PC, adjust update interval, battery mode, sign-in startup, and USB mode.

Use Revoke USB on the PC to remove a registration. If you physically possess the USB drive, delete only the PISKO-Device-Tracker.key file before registering it again. Device revocation in the dashboard blocks further uploads when the tracker next connects.

## Uninstall

Exit the tray agent. Open Settings > Apps > Installed apps, find PISKO Device Tracker, and select Uninstall. Choose whether to remove local enrollment, preferences, and pending reports. Revoke the device in the dashboard to invalidate its server credential. Remove the PISKO-Device-Tracker.key file from USB volumes you previously registered if you no longer need it. Server history follows the configured retention policy.
