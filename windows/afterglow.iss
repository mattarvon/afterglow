; Installs for the current user only, so it needs no administrator rights.
#ifndef Version
  #define Version "0.0.0"
#endif
[Setup]
AppId={{6E1C1C0B-6A0C-4B0B-9A53-2F3F0B7B8C11}
AppName=Afterglow
AppVersion={#Version}
DefaultDirName={localappdata}\Programs\Afterglow
DisableProgramGroupPage=yes
DisableDirPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist
OutputBaseFilename=AfterglowSetup
SetupIconFile=..\afterglow.ico
UninstallDisplayIcon={app}\Afterglow.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=force
[Files]
Source: "..\dist\Afterglow\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion
[Icons]
Name: "{userprograms}\Afterglow"; Filename: "{app}\Afterglow.exe"
Name: "{userdesktop}\Afterglow"; Filename: "{app}\Afterglow.exe"
[Run]
Filename: "{app}\Afterglow.exe"; Description: "Open Afterglow"; Flags: nowait postinstall skipifsilent
; the app updating itself: open it again afterwards
Filename: "{app}\Afterglow.exe"; Flags: nowait; Check: Relaunch
[Code]
function Relaunch: Boolean;
begin
  Result := ExpandConstant('{param:RELAUNCH|0}') = '1';
end;
