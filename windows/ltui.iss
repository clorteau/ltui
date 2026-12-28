; Inno Setup script for ltui. Built by windows/build.py, which passes
; AppVersion and SourceDir (the PyInstaller bundle).

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#ifndef SourceDir
  #define SourceDir "..\build\windows\dist\ltui"
#endif

[Setup]
; Keep AppId the same across versions so upgrades replace the old install.
AppId={{57EA929F-51CB-4D31-BC5F-28DEE643DE97}
AppName=ltui
AppVersion={#AppVersion}
AppVerName=ltui {#AppVersion}
AppPublisher=Clem Lorteau
AppPublisherURL=https://github.com/clorteau/ltui
AppSupportURL=https://github.com/clorteau/ltui/issues
AppComments=A terminal user interface client for Lemmy
DefaultDirName={autopf}\ltui
DefaultGroupName=ltui
DisableProgramGroupPage=yes
; Per-user install by default, no admin rights needed; all-users on request.
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
LicenseFile=..\LICENSE
OutputDir=..\dist
OutputBaseFilename=ltui-{#AppVersion}-setup
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ChangesEnvironment=yes
UninstallDisplayIcon={app}\ltui.exe
UninstallDisplayName=ltui {#AppVersion}
VersionInfoVersion={#AppVersion}
VersionInfoProductName=ltui

[Tasks]
Name: "addtopath"; Description: "Add ltui to the PATH, to run it from any terminal"

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\README.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\LICENSE"; DestDir: "{app}"; DestName: "LICENSE.txt"; Flags: ignoreversion

[InstallDelete]
; Drop files left by an older bundle before copying the new one.
Type: filesandordirs; Name: "{app}\_internal"

[Icons]
Name: "{group}\ltui"; Filename: "{app}\ltui.exe"; WorkingDir: "{userdocs}"; Comment: "Lemmy terminal client"
Name: "{group}\Uninstall ltui"; Filename: "{uninstallexe}"

[Code]
function EnvRoot: Integer;
begin
  if IsAdminInstallMode then Result := HKEY_LOCAL_MACHINE else Result := HKEY_CURRENT_USER;
end;

function EnvKey: String;
begin
  if IsAdminInstallMode then
    Result := 'SYSTEM\CurrentControlSet\Control\Session Manager\Environment'
  else
    Result := 'Environment';
end;

function PathHas(Paths, Dir: String): Boolean;
begin
  Result := Pos(';' + Uppercase(Dir) + ';', ';' + Uppercase(Paths) + ';') > 0;
end;

procedure AddToPath(Dir: String);
var
  Paths: String;
begin
  if not RegQueryStringValue(EnvRoot, EnvKey, 'Path', Paths) then Paths := '';
  if PathHas(Paths, Dir) then exit;
  if (Paths <> '') and (Paths[Length(Paths)] <> ';') then Paths := Paths + ';';
  RegWriteExpandStringValue(EnvRoot, EnvKey, 'Path', Paths + Dir);
end;

procedure RemoveFromPath(Dir: String);
var
  Paths: String;
  P: Integer;
begin
  if not RegQueryStringValue(EnvRoot, EnvKey, 'Path', Paths) then exit;
  Paths := ';' + Paths + ';';
  P := Pos(';' + Uppercase(Dir) + ';', Uppercase(Paths));
  if P = 0 then exit;
  Delete(Paths, P, Length(Dir) + 1);
  Paths := Copy(Paths, 2, Length(Paths) - 2);
  if Paths = '' then
    RegDeleteValue(EnvRoot, EnvKey, 'Path')
  else
    RegWriteExpandStringValue(EnvRoot, EnvKey, 'Path', Paths);
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if (CurStep = ssPostInstall) and WizardIsTaskSelected('addtopath') then
    AddToPath(ExpandConstant('{app}'));
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usPostUninstall then
    RemoveFromPath(ExpandConstant('{app}'));
end;
