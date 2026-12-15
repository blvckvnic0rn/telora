; Inno Setup script for Telora (Inno Setup 6.3 or newer).
; Built by scripts\build.ps1 after PyInstaller, which passes /DAppVersion=x.y.z.
; Per-user install: no administrator rights, files in %LOCALAPPDATA%\Programs\Telora.
; Keep this file saved as UTF-8 with BOM (it contains translated text).

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#define AppName "Telora"
#define AppExe "Telora.exe"
; Same values as telora/app.py
#define RunningMutex "Telora.Running"
#define InstancePort "47858"

[Setup]
; Never change AppId: Windows uses it to recognise updates of the same app.
AppId={{9751AEC6-1EF1-4DB4-AEAB-25107488883E}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=Telora contributors
AppPublisherURL=https://github.com/blvckvnic0rn/telora
AppSupportURL=https://github.com/blvckvnic0rn/telora/issues
VersionInfoVersion={#AppVersion}
DefaultDirName={autopf}\{#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist
OutputBaseFilename=Telora-{#AppVersion}-setup
SetupIconFile=..\telora\assets\icon.ico
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName}
WizardStyle=modern
Compression=lzma2/max
SolidCompression=yes
ShowLanguageDialog=auto
; The running app is closed by [Code] below, not by the Restart Manager.
CloseApplications=no

[Languages]
Name: "en"; MessagesFile: "compiler:Default.isl"
Name: "it"; MessagesFile: "compiler:Languages\Italian.isl"

[CustomMessages]
en.RemoveSettings=Also delete your settings (saved TVs, pictures of their screens, list of apps)?
it.RemoveSettings=Eliminare anche le impostazioni (TV salvate, immagini dei loro schermi, elenco delle app)?

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[InstallDelete]
; Updates replace the bundled runtime completely, so no stale files of an older version remain.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\dist\Telora\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
Type: dirifempty; Name: "{app}"

[Code]
function AppRunning: Boolean;
begin
  Result := CheckForMutexes('{#RunningMutex}');
end;

procedure WaitWhileRunning(Milliseconds: Integer);
var
  Waited: Integer;
begin
  Waited := 0;
  while AppRunning and (Waited < Milliseconds) do
  begin
    Sleep(250);
    Waited := Waited + 250;
  end;
end;

{ Ask the running app to quit (the "quit" message on its single-instance port, the same one
  "Telora.exe quit" sends): it closes its sessions, which puts back the HDMI-CEC settings it changed.
  If it does not answer, end it. }
procedure CloseRunningApp;
var
  Code: Integer;
begin
  if not AppRunning then
    Exit;
  Exec(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'),
    '-NoProfile -NonInteractive -Command "$c = New-Object Net.Sockets.TcpClient(''127.0.0.1'', {#InstancePort}); ' +
    '$c.GetStream().Write([Text.Encoding]::ASCII.GetBytes(''quit''), 0, 4); $c.Close()"',
    '', SW_HIDE, ewWaitUntilTerminated, Code);
  WaitWhileRunning(10000);
  if AppRunning then
  begin
    Exec(ExpandConstant('{sys}\taskkill.exe'), '/F /IM {#AppExe}', '', SW_HIDE, ewWaitUntilTerminated, Code);
    WaitWhileRunning(3000);
  end;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := '';
  CloseRunningApp;
  if AppRunning then
    Result := FmtMessage(SetupMessage(msgSetupAppRunningError), ['{#AppName}']);
end;

function InitializeUninstall: Boolean;
begin
  CloseRunningApp;
  Result := not AppRunning;
  if not Result then
    MsgBox(FmtMessage(SetupMessage(msgUninstallAppRunningError), ['{#AppName}']), mbError, MB_OK);
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usPostUninstall then
  begin
    { The key that TVs authorized (%USERPROFILE%\.android) is shared with other adb tools: it stays. }
    if SuppressibleMsgBox(CustomMessage('RemoveSettings'), mbConfirmation,
                          MB_YESNO or MB_DEFBUTTON2, IDNO) = IDYES then
      DelTree(ExpandConstant('{userappdata}\Telora'), True, True, True);
  end;
end;
