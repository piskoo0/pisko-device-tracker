# Local hardware dashboard owner setup

Use the **PISKO Device Tracker | Local owner setup** window on the Windows PC. Scan the QR from your iPhone authenticator's add account flow. Enter a passphrase of at least 14 characters twice and the current six-digit code. Select **Save owner**, then sign in on the local dashboard using your passphrase and a current code.

To reopen the setup window for this lab, run from the project folder under the same Windows account, substituting your lab folder name.

```powershell
$env:PYTHONPATH = (Get-Location).Path
& .\.venv\Scripts\pythonw.exe tests/local_owner_setup.py build/owner-hardware-YOUR-LAB-ID
```

When an owner is already configured, the window shows **Reset owner**. Scan its newly displayed QR, choose a new passphrase, supply a current code from the new entry, and confirm the reset. Reset invalidates owner sessions and outstanding enrollment codes. Existing devices, device credentials, location reports, and settings remain in the database. Keep the previous authenticator entry until the new sign-in succeeds.

This Windows workflow is available only in the explicitly enabled loopback lab. DPAPI binds the stored owner credential data to the Windows account. Cloud deployments continue to use their own environment-injected secrets.
