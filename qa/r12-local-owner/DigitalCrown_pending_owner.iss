; Full R12 owner-local install candidate. External verified admission before launch.
; No cabinet data, credentials, automatic start, services or clinical activation.
[Setup]
AppId=DigitalCrown-R12-Final-Pending
AppName=Digital Crown R12
AppVersion=12.0
DefaultDirName={localappdata}\Programs\DigitalCrown-R12-Final
OutputDir=output
OutputBaseFilename=DigitalCrown_Pending_Setup
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableStartupPrompt=yes
UsePreviousAppDir=no
CreateUninstallRegKey=yes
Uninstallable=yes
Compression=zip
SolidCompression=no
CloseApplications=no
RestartApplications=no
[Files]
Source: "dist\DigitalCrown\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
[Icons]
Name: "{userprograms}\Digital Crown R12 (Final - Pending)"; Filename: "{app}\DigitalCrown.exe"
[Code]
function GetFileAttributesW(lpFileName: String): LongWord;
  external 'GetFileAttributesW@kernel32.dll stdcall';
function SafeAncestors(P: String): Boolean;
var A: LongWord; Parent: String;
begin
  Result := False;
  repeat
    A := GetFileAttributesW(P);
    if (A = $FFFFFFFF) or ((A and $400) <> 0) or ((A and $10) = 0) then Exit;
    Parent := ExtractFileDir(P);
    if (Parent = P) or (Parent = '') then Break;
    P := Parent;
  until False;
  Result := True;
end;
function PrepareToInstall(var NeedsRestart: Boolean): String;
var P: String;
begin
  P := ExpandConstant('{localappdata}\Programs\DigitalCrown-R12-Final');
  Result := 'LOCAL OWNER INSTALL SCOPE REFUSED';
  if (CompareText(WizardDirValue,P) = 0) and SafeAncestors(ExtractFileDir(P))
     and (GetFileAttributesW(P) = $FFFFFFFF)
     and (GetFileAttributesW(ExpandConstant('{localappdata}\Programs\DigitalCrown-Platform-R12-Final')) = $FFFFFFFF) then Result := '';
end;
function InitializeUninstall(): Boolean;
begin
  Result := (CompareText(ExpandConstant('{app}'),ExpandConstant('{localappdata}\Programs\DigitalCrown-R12-Final')) = 0)
    and SafeAncestors(ExpandConstant('{app}'));
end;
