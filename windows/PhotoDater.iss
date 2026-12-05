; Inno Setup script for the Photo Dater setup program. Run via windows/build-windows.sh, which
; passes the version: ISCC /DAppVersion=1.9.0 PhotoDater.iss
;
; It installs for the current user only (in %LOCALAPPDATA%\Programs\Photo Dater), so it needs no
; administrator password, and the app can update itself: the updater runs a newer setup program with
; /VERYSILENT (and /relaunch=1 to open Photo Dater again afterwards).

#ifndef AppVersion
  #error Pass the version: ISCC /DAppVersion=X.Y.Z PhotoDater.iss
#endif

[Setup]
; Never change AppId: Windows uses it to recognise an installed Photo Dater when upgrading.
AppId={{6B0E6C1F-3D52-4B8F-9E37-5A1C0D2F7B41}
AppName=Photo Dater
AppVersion={#AppVersion}
AppVerName=Photo Dater {#AppVersion}
AppPublisher=Photo Dater
AppPublisherURL=https://github.com/gmiddleton/photo-dater
AppSupportURL=https://github.com/gmiddleton/photo-dater/issues
AppUpdatesURL=https://github.com/gmiddleton/photo-dater/releases
DefaultDirName={autopf}\Photo Dater
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=dist
OutputBaseFilename=PhotoDater-{#AppVersion}-windows-setup
SetupIconFile=..\icons\photo-dater.ico
UninstallDisplayIcon={app}\Photo Dater.exe
UninstallDisplayName=Photo Dater
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
CloseApplications=yes

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[InstallDelete]
; remove the previous version's program files first, so nothing old is left mixed in with the new
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "dist\Photo Dater\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\Photo Dater"; Filename: "{app}\Photo Dater.exe"
Name: "{autodesktop}\Photo Dater"; Filename: "{app}\Photo Dater.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\Photo Dater.exe"; Description: "{cm:LaunchProgram,Photo Dater}"; Flags: nowait postinstall; Check: ShouldLaunch

[Code]
// After a normal install the last page offers to open Photo Dater. A silent install (an update)
// opens it again only when asked to with /relaunch=1.
function ShouldLaunch: Boolean;
begin
  Result := (not WizardSilent) or (ExpandConstant('{param:relaunch|0}') = '1');
end;
