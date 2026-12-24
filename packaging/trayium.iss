; iscc /DVersion=0.2.1 packaging\trayium.iss   (after PyInstaller)
#ifndef Version
  #define Version "0.2.1"
#endif

[Setup]
AppId={{E31E83E7-5C38-45D3-B82B-F44056387DCF}
AppName=Trayium
AppVersion={#Version}
AppPublisher=Murat Emre Biçici
DefaultDirName={autopf}\Trayium
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
LicenseFile=..\LICENSE
OutputDir=..\dist
OutputBaseFilename=Trayium-{#Version}-setup
SetupIconFile=trayium.ico
UninstallDisplayIcon={app}\Trayium.exe
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern

[Languages]
Name: "en"; MessagesFile: "compiler:Default.isl"
Name: "tr"; MessagesFile: "compiler:Languages\Turkish.isl"

[InstallDelete]
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\dist\Trayium\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{autoprograms}\Trayium"; Filename: "{app}\Trayium.exe"

[Run]
; Known to the other ium programs from now on, also when it is never started on its own (Corium runs it inside itself)
Filename: "{app}\Trayium.exe"; Parameters: "--register"; Flags: runhidden waituntilterminated
Filename: "{app}\Trayium.exe"; Description: "{cm:LaunchProgram,Trayium}"; Flags: nowait postinstall skipifsilent
; A silent update: what was running runs again
Filename: "{app}\Trayium.exe"; Parameters: "--wait"; Flags: nowait; Check: WasRunning

[UninstallRun]
Filename: "{app}\Trayium.exe"; Parameters: "--quit"; RunOnceId: "Quit"; Flags: skipifdoesntexist

[UninstallDelete]
; The settings stay, the copies of the program icons go
Type: filesandordirs; Name: "{localappdata}\ium\trayium\icons"
Type: filesandordirs; Name: "{app}\_internal"

[Code]
var
  Running: Boolean;

function WasRunning(): Boolean;
begin
  if Running then
  begin
    Sleep(2000);  // Corium, if it ran the module, takes it back when it is registered; then no copy of its own is started
    if FileExists(ExpandConstant('{localappdata}\ium\trayium\running.lock')) then
      Running := False;
  end;
  Result := Running;
end;

procedure CurUninstallStepChanged(Step: TUninstallStep);
var
  Packs: String;
begin
  if Step = usPostUninstall then
  begin
    RegDeleteValue(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Run', 'Trayium');
    Packs := ExpandConstant('{localappdata}\ium\packs\trayium');
    if not FileExists(Packs + '\host.txt') then  // with it the module belongs to Corium, which goes on running it
    begin
      DelTree(Packs, True, True, True);
      DeleteFile(ExpandConstant('{localappdata}\ium\modules\trayium.json'));
    end;
  end;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Code: Integer;
begin
  if FileExists(ExpandConstant('{app}\Trayium.exe')) then
  begin
    Running := WizardSilent and FileExists(ExpandConstant('{localappdata}\ium\trayium\running.lock'));
    Exec(ExpandConstant('{app}\Trayium.exe'), '--quit', '', SW_HIDE, ewWaitUntilTerminated, Code);
    Sleep(1500);
  end;
  Result := '';
end;
