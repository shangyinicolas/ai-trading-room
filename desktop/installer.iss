; Windows installer: iscc /DVersion=0.2.0 desktop\installer.iss
#define Name "AI Trading Room"

[Setup]
AppId={{7B0B6F0E-7C0B-4B57-9E0A-5F2B5C0C6B11}
AppName={#Name}
AppVersion={#Version}
AppPublisher=shangyinicolas
AppPublisherURL=https://github.com/shangyinicolas/ai-trading-room
DefaultDirName={autopf}\{#Name}
DisableProgramGroupPage=yes
; For this user only, so it needs no administrator.
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
LicenseFile=..\LICENSE
OutputDir=..\dist
OutputBaseFilename=AI-Trading-Room-{#Version}-windows-setup
UninstallDisplayIcon={app}\{#Name}.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
; Closing the app from here would skip its question about automatic stops.
CloseApplications=no

[InstallDelete]
; Files a newer version no longer has.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\dist\{#Name}\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{autoprograms}\{#Name}"; Filename: "{app}\{#Name}.exe"
Name: "{autodesktop}\{#Name}"; Filename: "{app}\{#Name}.exe"; Tasks: desktopicon

[Tasks]
Name: desktopicon; Description: "{cm:CreateDesktopIcon}"

[Run]
Filename: "{app}\{#Name}.exe"; Description: "{cm:LaunchProgram,{#Name}}"; Flags: nowait postinstall skipifsilent

[Code]
function CanWrite(Path: String): Boolean;
var
  Stream: TFileStream;
begin
  Result := False;
  try
    Stream := TFileStream.Create(Path, fmOpenReadWrite or fmShareExclusive);
    Stream.Free;
    Result := True;
  except
  end;
end;

function IsRunning(): Boolean;
var
  Service: String;
  Round: Integer;
begin
  Service := ExpandConstant('{app}\trading-room-service.exe');
  Result := FileExists(Service);
  { Windows refuses to open a running program for writing. A virus scanner also
    holds a new file for a while, so ask again before believing it. }
  for Round := 1 to 20 do
    if Result then
    begin
      if CanWrite(Service) then
        Result := False
      else
        Sleep(500);
    end;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := '';
  if IsRunning() then
    Result := 'AI Trading Room is running. Quit it from its icon next to the clock, then try again.';
end;

function InitializeUninstall(): Boolean;
begin
  Result := not IsRunning();
  if not Result then
    SuppressibleMsgBox('AI Trading Room is running. Quit it from its icon next to the clock, then try again.', mbError, MB_OK, IDOK);
end;
