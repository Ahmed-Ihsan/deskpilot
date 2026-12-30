; Installer for Windows. For the current user only, so no administrator is needed.
[Setup]
AppId=io.github.deskpilot
AppName=DeskPilot
AppVersion={#AppVersion}
DefaultDirName={localappdata}\Programs\DeskPilot
DisableProgramGroupPage=yes
DisableDirPage=yes
PrivilegesRequired=lowest
SetupIconFile=luna.ico
UninstallDisplayIcon={app}\DeskPilot.exe
OutputDir=..\dist
OutputBaseFilename=DeskPilot-Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern

[Languages]
Name: "ar"; MessagesFile: "compiler:Languages\Arabic.isl"
Name: "en"; MessagesFile: "compiler:Default.isl"

[Files]
Source: "..\dist\DeskPilot\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{userprograms}\DeskPilot"; Filename: "{app}\DeskPilot.exe"
Name: "{userdesktop}\DeskPilot"; Filename: "{app}\DeskPilot.exe"

[Run]
Filename: "{app}\DeskPilot.exe"; Flags: nowait postinstall skipifsilent; Description: "DeskPilot"
