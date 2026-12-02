; Inno Setup 6 - gera dist\Markshot-Setup.exe a partir de dist\markshot (PyInstaller)
#define AppName "Markshot"
#define AppVersion "1.0.0"

[Setup]
AppId={{B7A2C1D4-5E3F-4A6B-9C8D-0F1E2A3B4C5D}
AppName={#AppName}
AppVersion={#AppVersion}
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
OutputDir=..\dist
OutputBaseFilename=Markshot-Setup
SetupIconFile=..\assets\logo.ico
UninstallDisplayIcon={app}\markshot.exe
Compression=lzma2
SolidCompression=yes
PrivilegesRequired=lowest
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "brazilianportuguese"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"

[Tasks]
Name: "autostart"; Description: "Iniciar o Markshot com o Windows"; Flags: checkedonce

[Files]
Source: "..\dist\markshot\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{group}\Markshot"; Filename: "{app}\markshot.exe"; Parameters: "--settings"
Name: "{userstartup}\Markshot"; Filename: "{app}\markshot.exe"; Tasks: autostart

[Run]
Filename: "{app}\markshot.exe"; Description: "Abrir o Markshot agora"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "{app}\markshot.exe"; Parameters: "--quit"; Flags: runhidden skipifdoesntexist
