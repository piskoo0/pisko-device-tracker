[Setup]
AppId={{69514B2B-D1C8-448F-B195-03D624B3E58D}
AppName=PISKO Device Tracker
AppVersion=1.1.0
AppPublisher=PISKO
DefaultDirName={localappdata}\Programs\PISKO Device Tracker
DefaultGroupName=PISKO Device Tracker
DisableProgramGroupPage=yes
OutputDir=..\release
OutputBaseFilename=PISKO Device Tracker 1.1.0 Setup
SetupIconFile=pisko.ico
WizardStyle=modern
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
Compression=lzma2
SolidCompression=yes
CloseApplications=yes
RestartApplications=no
AppMutex=Local\PiskoDeviceTrackerApplication
InfoBeforeFile=location-info.txt
VersionInfoVersion=1.1.0.0
VersionInfoProductName=PISKO Device Tracker
UninstallDisplayIcon={app}\PiskoTracker.exe

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"
Name: "startup"; Description: "Start the tracker when I sign in to Windows"; Flags: unchecked

[Files]
Source: "..\dist\PiskoTracker\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\docs\USER-MANUAL.md"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\PISKO Device Tracker"; Filename: "{app}\PiskoTracker.exe"
Name: "{autodesktop}\PISKO Device Tracker"; Filename: "{app}\PiskoTracker.exe"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "PISKO Device Tracker"; ValueData: """{app}\PiskoTracker.exe"" --tray"; Tasks: startup; Flags: uninsdeletevalue

[Run]
Filename: "{app}\PiskoTracker.exe"; Description: "Open PISKO Device Tracker"; Flags: nowait postinstall skipifsilent unchecked

[Code]
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  DataDir: String;
begin
  if CurUninstallStep = usPostUninstall then
  begin
    RegDeleteValue(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Run', 'PISKO Device Tracker');
    if SuppressibleMsgBox('Remove local enrollment, USB registrations, preferences and pending reports?', mbConfirmation, MB_YESNO or MB_DEFBUTTON2, IDNO) = IDYES then
    begin
      DataDir := ExpandConstant('{localappdata}\PISKO Device Tracker');
      DeleteFile(DataDir + '\device.bin');
      DeleteFile(DataDir + '\preferences.json');
      DeleteFile(DataDir + '\preferences.tmp');
      DeleteFile(DataDir + '\pending.db');
      DeleteFile(DataDir + '\pending.db-wal');
      DeleteFile(DataDir + '\pending.db-shm');
      DeleteFile(DataDir + '\pending.db-journal');
      DeleteFile(DataDir + '\instance.lock');
      RemoveDir(DataDir);
    end;
  end;
end;
