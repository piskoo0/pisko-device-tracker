@echo off
setlocal
set "SETUP=%~dp0PISKO Device Tracker 1.1.0 Setup.exe"
if not exist "%SETUP%" (
    echo PISKO setup was not found next to this launcher.
    pause
    exit /b 2
)
start "" "%SETUP%"
exit /b %errorlevel%
