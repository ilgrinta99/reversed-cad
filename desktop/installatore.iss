; Installatore per Windows (Inno Setup). Si installa per l'utente, senza amministratore.
[Setup]
AppId={{6E0B6B0E-6C1B-4B0B-9B7E-6D1C5B0C7A51}
AppName=Disegno quotato
AppVersion=1.0.0
DefaultDirName={localappdata}\Programs\Disegno quotato
DefaultGroupName=Disegno quotato
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\output\app
OutputBaseFilename=Disegno-quotato-windows
SetupIconFile=icona.ico
UninstallDisplayIcon={app}\Disegno quotato.exe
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
Source: "..\dist\Disegno quotato\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{group}\Disegno quotato"; Filename: "{app}\Disegno quotato.exe"
Name: "{autodesktop}\Disegno quotato"; Filename: "{app}\Disegno quotato.exe"; Tasks: desktop

[Run]
Filename: "{app}\Disegno quotato.exe"; Description: "{cm:LaunchProgram,Disegno quotato}"; Flags: nowait postinstall skipifsilent
