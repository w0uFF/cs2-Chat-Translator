#define AppName "CS2 Chat Translator"
#define AppVersion "19.5"
[Setup]
AppId={{E5F9EF21-42D3-4DFC-AB45-F54F63917E20}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=CS2 Chat Translator
DefaultDirName={localappdata}\Programs\CS2 Chat Translator
DefaultGroupName=CS2 Chat Translator
DisableProgramGroupPage=yes
DisableDirPage=auto
UsePreviousAppDir=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
AllowRootDirectory=no
AllowUNCPath=no
AllowNetworkDrive=no
WizardStyle=modern
Compression=lzma2
SolidCompression=yes
OutputDir=..\dist
OutputBaseFilename=Chat_Translator_Setup_V19
SetupLogging=yes
AppMutex=Local\MultilingualChatPilotOffline
SetupMutex=Local\CS2ChatTranslatorSetupV19
UninstallDisplayIcon={app}\ChatTranslator.exe

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Additional shortcuts:"; Flags: unchecked

[Files]
Source: "provision.ps1"; Flags: dontcopy
Source: "..\check_python.py"; Flags: dontcopy
Source: "..\requirements.txt"; Flags: dontcopy
Source: "..\local_translate.py"; Flags: dontcopy
Source: "..\native_core.py"; Flags: dontcopy
Source: "..\chat_discovery.py"; Flags: dontcopy
Source: "..\local_translate.py"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\native_core.py"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\native_chat.py"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\chat_send.py"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\chat_discovery.py"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\overlay_input.py"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\chat_echo.py"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\v19_chat.py"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\windows_hotkeys.py"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\windows_tray.py"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\update_check.py"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\native_cfg_delivery.py"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\requirements.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "ChatTranslator.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "install-marker.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\README.md"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\CS2 Chat Translator"; Filename: "{app}\ChatTranslator.exe"; WorkingDir: "{app}"
Name: "{userdesktop}\CS2 Chat Translator"; Filename: "{app}\ChatTranslator.exe"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\ChatTranslator.exe"; Description: "Launch CS2 Chat Translator"; Flags: nowait postinstall skipifsilent

[Code]
var
  PreparationPage: TOutputProgressWizardPage;

procedure InitializeWizard;
begin
  PreparationPage := CreateOutputProgressPage('Preparing translation resources',
    'Existing language models are preserved. Internet access may be required during setup.');
end;

procedure PreparationLog(const S: String; const Error, FirstLine: Boolean);
var
  Tail: String;
  Sep, N: Integer;
begin
  Log(S);
  if Pos('STAGE:', S) = 1 then
  begin
    Tail := Copy(S, 7, Length(S));
    Sep := Pos(':', Tail);
    if Sep > 0 then
    begin
      N := StrToIntDef(Copy(Tail, 1, Sep - 1), 0);
      PreparationPage.SetProgress(N, 100);
      PreparationPage.SetText(Copy(Tail, Sep + 1, Length(Tail)), '');
    end;
  end
  else if (Pos('Preparing ', S) = 1) or (Pos('Checking ', S) = 1) then
    PreparationPage.SetText('Preparing offline languages', S);
end;

function SafeInstallFolder: Boolean;
var
  Dir: String;
  Marker: AnsiString;
  F: TFindRec;
begin
  Dir := ExpandConstant('{app}');
  Result := True;
  if not DirExists(Dir) then Exit;
  if LoadStringFromFile(Dir + '\install-marker.txt', Marker) then
    if Trim(Marker) = 'CS2 Chat Translator V19 installation' then Exit;
  if FindFirst(Dir + '\*', F) then
  begin
    try
      repeat
        if (F.Name <> '.') and (F.Name <> '..') then
        begin
          Result := False;
          Exit;
        end;
      until not FindNext(F);
    finally
      FindClose(F);
    end;
  end;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  ExitCode: Integer;
  Params: String;
begin
  Result := '';
  if not SafeInstallFolder then
  begin
    Result := 'Choose an empty folder or an existing CS2 Chat Translator installation. V18 and old test folders are not overwritten.';
    Exit;
  end;
  ExtractTemporaryFile('provision.ps1');
  ExtractTemporaryFile('check_python.py');
  ExtractTemporaryFile('requirements.txt');
  ExtractTemporaryFile('local_translate.py');
  ExtractTemporaryFile('native_core.py');
  ExtractTemporaryFile('chat_discovery.py');
  Params := '-NoLogo -NoProfile -NonInteractive -ExecutionPolicy RemoteSigned -File "' +
    ExpandConstant('{tmp}\provision.ps1') + '" -DataDir "' +
    ExpandConstant('{localappdata}\MultilingualChatPilot') + '"';
  PreparationPage.SetText('Checking components', '');
  PreparationPage.SetProgress(0, 100);
  PreparationPage.Show;
  try
    if not ExecAndLogOutput(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'),
      Params, ExpandConstant('{tmp}'), SW_HIDE, ewWaitUntilTerminated, ExitCode, @PreparationLog) then
      Result := 'Could not start component preparation. See the setup log.'
    else if ExitCode <> 0 then
      Result := 'Component preparation failed. Existing application files have not been replaced. See the setup log and retry.';
  finally
    PreparationPage.Hide;
  end;
end;
