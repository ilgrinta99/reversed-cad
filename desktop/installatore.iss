; Installatore per Windows (Inno Setup). Si installa per l'utente, senza amministratore.
[Setup]
AppId={{D130ACB3-FF0D-4E06-A223-01FE07010F6D}
AppName=Reverse Cad
AppVersion=1.0.0
DefaultDirName={localappdata}\Programs\Reverse Cad
DefaultGroupName=Reverse Cad
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\output\app
OutputBaseFilename=Reverse-Cad-windows
SetupIconFile=icona.ico
UninstallDisplayIcon={app}\Reverse Cad.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern

[Languages]
Name: "it"; MessagesFile: "compiler:Languages\Italian.isl"

[Tasks]
Name: "desktop"; Description: "{cm:CreateDesktopIcon}"

[InstallDelete]
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\dist\Reverse Cad\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{group}\Reverse Cad"; Filename: "{app}\Reverse Cad.exe"
Name: "{autodesktop}\Reverse Cad"; Filename: "{app}\Reverse Cad.exe"; Tasks: desktop

[Run]
Filename: "{app}\Reverse Cad.exe"; Description: "{cm:LaunchProgram,Reverse Cad}"; Flags: nowait postinstall skipifsilent
