; Inno Setup script for SC4PIM-X. release.yml builds it from dist/SC4PIMX.
#ifndef MyAppVersion
  #define MyAppVersion "0.0.0"
#endif

[Setup]
; Never change AppId: Windows uses it to find an installed copy for updates.
AppId={{4EA3D6F6-F246-4B7B-87B4-864AF63EAD4C}
AppName=SC4PIM-X
AppVersion={#MyAppVersion}
AppPublisher=Wouanagaine & CasperVg
AppPublisherURL=https://github.com/caspervg/SC4PIM-X
DefaultDirName={autopf}\SC4PIM-X
DefaultGroupName=SC4PIM-X
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist
OutputBaseFilename=SC4PIMX-windows-x64-setup
SetupIconFile=..\assets\icons\SC4PIMX.ico
UninstallDisplayIcon={app}\SC4PIMX.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
#ifdef Sign
; ISCC gets the "ssign" command with /S. It signs the setup and the uninstaller.
SignTool=ssign
#endif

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
