; Inno Setup script for SC4PIM-X
#ifndef MyAppVersion
  #define MyAppVersion "2026.10.0"
#endif

[Setup]
AppId={{8E5F8E2A-9B3C-4E1D-A7F0-SC4PIMX2026}
AppName=SC4PIM-X
AppVersion={#MyAppVersion}
AppPublisher=Wouanagaine & CasperVg
AppPublisherURL=https://github.com/CasperVg/SC4PIM-X
DefaultDirName={localappdata}\Programs\SC4PIM-X
DefaultGroupName=SC4PIM-X
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=..\dist
OutputBaseFilename=SC4PIMX-windows-x64-setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
UninstallDisplayIcon={app}\SC4PIMX.exe

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "..\dist\SC4PIMX\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\SC4PIM-X"; Filename: "{app}\SC4PIMX.exe"
Name: "{group}\{cm:UninstallProgram,SC4PIM-X}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\SC4PIM-X"; Filename: "{app}\SC4PIMX.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\SC4PIMX.exe"; Description: "{cm:LaunchProgram,SC4PIM-X}"; Flags: nowait postinstall skipifsilent
