$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)
$registry = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\{69514B2B-D1C8-448F-B195-03D624B3E58D}_is1'
$runRegistry = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run'
if ((Test-Path -LiteralPath $registry) -or ((Get-ItemProperty -LiteralPath $runRegistry -ErrorAction SilentlyContinue).'PISKO Device Tracker')) {
    throw 'An existing installation or startup entry was found. Use a separate Windows account for smoke testing.'
}
$qa = Join-Path $PWD ('build\smoke-' + [guid]::NewGuid().ToString('N'))
$install = Join-Path $qa 'installed'
$profile = Join-Path $qa 'profile'
[IO.Directory]::CreateDirectory($qa) | Out-Null
$setup = Join-Path $PWD 'release\PISKO Device Tracker 1.1.0 Setup.exe'
$uninstall = Join-Path $install 'unins000.exe'
$originalAppData = $env:LOCALAPPDATA
try {
    $setupLog = Join-Path $qa 'setup.log'
    $args = '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /MERGETASKS="!desktopicon,!startup" /DIR="' + $install + '" /LOG="' + $setupLog + '"'
    $proc = Start-Process -FilePath $setup -ArgumentList $args -PassThru -WindowStyle Hidden
    if (!$proc.WaitForExit(45000)) { throw 'Install did not complete within 45 seconds.' }
    if ($proc.ExitCode -ne 0 -or !(Test-Path -LiteralPath $uninstall)) { throw "Install failed ($($proc.ExitCode)). See $setupLog." }
    Write-Output 'Silent installer completed with optional tasks disabled.'
    $env:LOCALAPPDATA = $profile
    $exe = Join-Path $install 'PiskoTracker.exe'
    $proc = Start-Process -FilePath $exe -ArgumentList '--smoke-test --tray' -PassThru -WindowStyle Hidden
    if (!$proc.WaitForExit(12000)) { Stop-Process -Id $proc.Id; throw 'Packaged agent failed to exit from smoke test.' }
    $db = Join-Path $profile 'PISKO Device Tracker\pending.db'
    if ($proc.ExitCode -ne 0 -or !(Test-Path -LiteralPath $db)) { throw "Packaged agent did not initialize its isolated queue ($($proc.ExitCode))." }
    Write-Output 'Packaged agent initialized and exited with location reporting disabled.'
    $lock = Join-Path $profile 'PISKO Device Tracker\instance.lock'
    $primary = Start-Process -FilePath $exe -ArgumentList '--tray' -PassThru -WindowStyle Hidden
    try {
        $deadline = [DateTime]::UtcNow.AddSeconds(10)
        while (!(Test-Path -LiteralPath $lock) -and !$primary.HasExited -and [DateTime]::UtcNow -lt $deadline) {
            Start-Sleep -Milliseconds 75
        }
        if (!(Test-Path -LiteralPath $lock) -or $primary.HasExited) { throw 'Primary agent did not acquire its instance lock.' }
        $duplicate = Start-Process -FilePath $exe -ArgumentList '--tray' -PassThru -WindowStyle Hidden
        if (!$duplicate.WaitForExit(8000)) { Stop-Process -Id $duplicate.Id; throw 'Duplicate agent remained running.' }
        if ($duplicate.ExitCode -ne 0 -or $primary.HasExited) { throw 'Duplicate agent check failed.' }
        Write-Output 'The second packaged process exited while the primary process held the startup lock.'
    } finally {
        if (!$primary.HasExited) { Stop-Process -Id $primary.Id; $primary.WaitForExit() }
    }
    $restarted = Start-Process -FilePath $exe -ArgumentList '--smoke-test --tray' -PassThru -WindowStyle Hidden
    if (!$restarted.WaitForExit(12000)) { Stop-Process -Id $restarted.Id; throw 'Restarted agent failed to exit.' }
    if ($restarted.ExitCode -ne 0 -or (Test-Path -LiteralPath $lock)) { throw 'Agent did not recover the stale lock.' }
    Write-Output 'Packaged agent recovered its instance lock after process restart.'
} finally {
    $env:LOCALAPPDATA = $originalAppData
    if (Test-Path -LiteralPath $uninstall) {
        $uninstallLog = Join-Path $qa 'uninstall.log'
        $proc = Start-Process -FilePath $uninstall -ArgumentList ('/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /LOG="' + $uninstallLog + '"') -PassThru -WindowStyle Hidden
        if (!$proc.WaitForExit(45000)) { throw 'Uninstall did not complete within 45 seconds.' }
        if ($proc.ExitCode -ne 0 -or (Test-Path -LiteralPath (Join-Path $install 'PiskoTracker.exe')) -or (Test-Path -LiteralPath $registry)) {
            throw "Uninstall failed ($($proc.ExitCode)). See $uninstallLog."
        }
        Write-Output 'Uninstaller removed the installed executable and Windows uninstall registration.'
    }
}
