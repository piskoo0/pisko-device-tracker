# Upgrade from PISKO Device Tracker 1.0.0

Exit the existing tracker from its Windows tray menu and run the 1.1.0 installer under the same Windows account. Setup uses the same app identifier and profile location. Keep the optional sign-in startup setting selected only if you want the tracker to run at sign-in. Open the app from its Start menu or desktop entry when you need settings. The tray continues to show status, pause, resume, disable and exit.

The existing device credentials, preferences, queued reports and USB registrations are retained by an in-place upgrade. New profiles start with activation notices off. Existing notification preferences are carried forward. The 1.1.0 agent can still upload to a 1.0.0 service. Upgrading the backend enables the proactive device authorization check. The application has no new database migration in this release.

Build the React dashboard and restart the FastAPI service when upgrading the backend from source. Existing session and device scopes are preserved. The updated dashboard remembers the current map viewport during refresh and provides Fit devices to recenter. Navigation collapses into a menu on mobile.

The installer is unsigned. Compare its SHA-256 with the validation report before installing. The original installer remains in the release directory for recovery.
