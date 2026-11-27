[CmdletBinding(SupportsShouldProcess)]
param(
    [Parameter(Mandatory)]
    [ValidatePattern('^[A-Za-z]:?$')]
    [string]$DriveLetter
)

$ErrorActionPreference = 'Stop'
$letter = $DriveLetter.TrimEnd(':').ToUpperInvariant() + ':'
$driveRoot = $letter + '\'
$folderName = 'PISKO Device Tracker 1.1.0'
$installerName = 'PISKO Device Tracker 1.1.0 Setup.exe'
$launcherName = 'Install PISKO Device Tracker.cmd'
$checksumName = 'SHA256.txt'
$expected = '44C4B8585CA3B9D93C24F44C6ABD4B70B0A5E41FF0C2E73641E16DB85A2D4A39'
$installer = Get-Item -LiteralPath (Join-Path (Split-Path -Parent $PSScriptRoot) ('release\' + $installerName))
$launcher = Get-Item -LiteralPath (Join-Path $PSScriptRoot $launcherName)
$launcherHash = (Get-FileHash -LiteralPath $launcher.FullName -Algorithm SHA256).Hash
$checksum = "$expected  $installerName"
if ((Get-FileHash -LiteralPath $installer.FullName -Algorithm SHA256).Hash -ne $expected) {
    throw 'The installer does not match the verified PISKO 1.1.0 release checksum.'
}

function Get-SelectedVolume {
    Get-CimInstance Win32_LogicalDisk -Filter "DeviceID='$letter' AND DriveType=2"
}

$volume = Get-SelectedVolume
if (!$volume -or !$volume.VolumeSerialNumber) {
    throw "$letter is not an identifiable mounted removable volume."
}
$destination = Join-Path $driveRoot $folderName

function Test-ExpectedBundle([string]$directory) {
    $item = Get-Item -LiteralPath $directory -ErrorAction SilentlyContinue
    if (!$item -or !$item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        return $false
    }
    $bundle = @{}
    foreach ($name in $installerName, $launcherName, $checksumName) {
        $file = Get-Item -LiteralPath (Join-Path $directory $name) -ErrorAction SilentlyContinue
        if (!$file -or $file.PSIsContainer -or ($file.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            return $false
        }
        $bundle[$name] = $file.FullName
    }
    return ((Get-FileHash -LiteralPath $bundle[$installerName] -Algorithm SHA256).Hash -eq $expected -and
        (Get-FileHash -LiteralPath $bundle[$launcherName] -Algorithm SHA256).Hash -eq $launcherHash -and
        ([IO.File]::ReadAllText($bundle[$checksumName]).Trim() -eq $checksum))
}

if (Test-Path -LiteralPath $destination) {
    if (!(Test-ExpectedBundle $destination)) {
        throw "A different or incomplete bundle already exists at $destination. Existing files were preserved."
    }
    Get-Item -LiteralPath (Join-Path $destination $launcherName)
    return
}
if ($volume.FreeSpace -lt ($installer.Length + $launcher.Length + 65536)) {
    throw "There is insufficient free space on $letter."
}
if (!$PSCmdlet.ShouldProcess("$destination (volume '$($volume.VolumeName)')", 'Copy and verify the PISKO installation bundle')) {
    return
}
if ((Get-SelectedVolume).VolumeSerialNumber -ne $volume.VolumeSerialNumber) {
    throw 'The selected USB volume changed before copying.'
}

$stagingName = '.pisko-setup-' + [guid]::NewGuid().ToString('N')
$stage = Join-Path $driveRoot $stagingName
[IO.Directory]::CreateDirectory($stage) | Out-Null
try {
    [IO.File]::Copy($installer.FullName, (Join-Path $stage $installerName), $false)
    [IO.File]::Copy($launcher.FullName, (Join-Path $stage $launcherName), $false)
    [IO.File]::WriteAllText((Join-Path $stage $checksumName), $checksum + [Environment]::NewLine, [Text.Encoding]::ASCII)
    if (!(Test-ExpectedBundle $stage)) {
        throw 'Verification of the copied installation bundle failed.'
    }
    if ((Get-SelectedVolume).VolumeSerialNumber -ne $volume.VolumeSerialNumber) {
        throw 'The selected USB volume changed during copying.'
    }
    [IO.Directory]::Move($stage, $destination)
}
finally {
    if ((Get-SelectedVolume).VolumeSerialNumber -eq $volume.VolumeSerialNumber -and
        (Test-Path -LiteralPath $stage)) {
        foreach ($name in $installerName, $launcherName, $checksumName) {
            [IO.File]::Delete((Join-Path $stage $name))
        }
        [IO.Directory]::Delete($stage, $false)
    }
}
Get-Item -LiteralPath (Join-Path $destination $launcherName)
