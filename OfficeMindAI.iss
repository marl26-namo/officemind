#define MyAppName "OfficeMind"
#define MyAppVersion "1.0.0"
#define MyAppPublisher "OfficeMind"
#define MyAppExeName "OfficeMind.exe"

[Setup]
AppId={{A7A01C2E-247B-4AAB-9613-93B32D83B6A1}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={autopf}\OfficeMind
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
UninstallDisplayIcon={app}\{#MyAppExeName}
ArchitecturesAllowed=x64
ArchitecturesInstallIn64BitMode=x64
PrivilegesRequired=admin
SetupIconFile=assets\officemind.ico
OutputDir=dist
OutputBaseFilename=OfficeMind_Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern

ChangesAssociations=yes

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Additional icons:"; Flags: unchecked

[Files]
Source: "dist\OfficeMind\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Registry]
; .flow workflows and .omb backups open with OfficeMind and show its logo
Root: HKA; Subkey: "Software\Classes\.flow"; ValueType: string; ValueName: ""; ValueData: "OfficeMind.Flow"; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\Classes\OfficeMind.Flow"; ValueType: string; ValueName: ""; ValueData: "OfficeMind workflow"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\OfficeMind.Flow\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\_internal\assets\filetypes\flow.ico"
Root: HKA; Subkey: "Software\Classes\OfficeMind.Flow\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#MyAppExeName}"" ""%1"""
Root: HKA; Subkey: "Software\Classes\.omb"; ValueType: string; ValueName: ""; ValueData: "OfficeMind.Backup"; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\Classes\OfficeMind.Backup"; ValueType: string; ValueName: ""; ValueData: "OfficeMind backup"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\OfficeMind.Backup\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\_internal\assets\filetypes\omb.ico"
Root: HKA; Subkey: "Software\Classes\OfficeMind.Backup\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#MyAppExeName}"" ""%1"""

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "Launch OfficeMind"; Flags: nowait postinstall skipifsilent
