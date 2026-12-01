#ifndef MyAppVersion
  #define MyAppVersion "0.1.0"
#endif

[Setup]
AppId={{8D4F5B42-3A91-4B27-9D31-5D19A72A0110}
AppName=Friday
AppVersion={#MyAppVersion}
AppPublisher=Friday
DefaultDirName={localappdata}\Programs\Friday
DefaultGroupName=Friday
PrivilegesRequired=lowest
OutputDir=..\..\dist
OutputBaseFilename=Friday-{#MyAppVersion}-Windows-Setup
SetupIconFile=..\..\assets\friday.ico
UninstallDisplayIcon={app}\Friday.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern

[Tasks]
Name: "autostart"; Description: "Start Friday with Windows"; GroupDescription: "Startup:"; Flags: unchecked

[Files]
Source: "..\..\dist\Friday\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\Friday"; Filename: "{app}\Friday.exe"
Name: "{group}\Uninstall Friday"; Filename: "{uninstallexe}"

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "Friday"; ValueData: """{app}\Friday.exe"""; Flags: uninsdeletevalue; Tasks: autostart

[Run]
Filename: "{app}\Friday.exe"; Description: "Launch Friday"; Flags: nowait postinstall skipifsilent
