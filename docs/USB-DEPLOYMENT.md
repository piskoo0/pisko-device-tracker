# USB installation and managed deployment

## Prepare an installation USB

On a trusted Windows PC, run the preparation utility from the project folder. Replace F: with the drive letter you selected. Preview writes with `-WhatIf`.

```powershell
.\installer\Prepare-Usb.ps1 -DriveLetter F:
```

The utility copies the verified 1.1.0 installer, a one-click launcher, and the SHA-256 checksum into a versioned folder. It leaves existing folders and USB registration files alone. An existing bundle is reused only when its files match the expected release. If the drive is read-only or Windows blocks removable writes, use the normal approved workflow for that PC.

On the target PC, open the USB folder and double-click **Install PISKO Device Tracker.cmd**, or open Setup directly. The launcher opens the ordinary interactive wizard. Inserting the USB alone runs nothing. The installer is unsigned, so verify the SHA-256 independently against the [1.1.0 release validation report](TEST-RESULTS-1.1.md) and follow the target organization's application-control policy.

## Authorized unattended deployment

Stage the verified EXE from a trusted deployment share or management tool. Target authorized **user accounts** and run in user context. For example, choose user install behavior in a managed package that supports it. This release is a per-user install and uses the target user's local application data, Start menu, uninstall registration, and optional sign-in startup. A SYSTEM-context deployment would install into the wrong profile.

Use this install command from the package directory. Exit a running tracker gracefully before upgrading. Capture the exit code and Setup log through your management tool.

```cmd
"PISKO Device Tracker 1.1.0 Setup.exe" /SP- /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /RESTARTEXITCODE=3010 /MERGETASKS="!startup,!desktopicon" /LOG
```

If sign-in startup has been authorized for that account, change the task value to `/MERGETASKS="startup,!desktopicon"`. Setup never changes Windows location permission or enrolls the device. A previously enabled startup preference can be managed in the tracker. Use the standard Windows uninstall registration in the same user context for removal. [Inno Setup command-line reference](https://jrsoftware.org/inno-setup/documentation/topic_setupcmdline.htm)

## Configure automatic tracking after installation

1. In the tracker, configure your approved server and enroll the PC with a one-time dashboard code.
2. In **Register USB**, select the intended activation drive. If it already holds your PISKO key, explicitly trust that key. Repeat registration on each authorized PC.
3. Keep **Wait for a registered USB before tracking** enabled. Enable location reporting in the app and grant the Windows location permission. To test a fresh insertion, safely eject the drive before enabling reporting, then reinsert it.
4. With the tray agent running, inserting a registered USB activates tracking, which continues after removal. Use the visible tray menu to pause, resume, disable or exit. Sign-in startup is optional.
5. Uninstall from **Settings > Apps > Installed apps** after exiting the tracker. Choose whether to remove local tracker data and revoke the enrolled device on the dashboard when appropriate.

The installation bundle can share the activation drive. USB key registration is a separate, explicit operation and the installation bundle contains no owner credentials or device authorization secrets.
