param([Parameter(Mandatory)][string]$Compiler)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)
$python = Join-Path $PWD '.venv\Scripts\python.exe'
& $python installer/generate_icon.py
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& $python -m PyInstaller --noconfirm --windowed --name PiskoTracker --icon installer/pisko.ico --add-data 'installer/pisko.ico:installer' --collect-submodules winrt agent.py
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& $Compiler installer/tracker.iss
exit $LASTEXITCODE
