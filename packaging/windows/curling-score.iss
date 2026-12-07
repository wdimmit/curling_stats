; Inno Setup script for the Windows desktop app. Built by build.ps1, which passes
;   /DAppVersion=<version> /DStage=<dist\CurlingScore>
; Per-user, no administrator rights: the app updates yt-dlp in its own folder
; with pip, which a Program Files install would forbid.

#ifndef AppVersion
  #define AppVersion "dev"
#endif
#ifndef Stage
  #define Stage "..\..\dist\CurlingScore"
#endif

[Setup]
AppId={{B69B8C26-8409-465D-BFE2-6D5C6BBB1646}
AppName=Curling Score
AppVersion={#AppVersion}
AppPublisher=curling.dimmit.net
AppPublisherURL=https://github.com/wdimmit/curling_stats
DefaultDirName={localappdata}\Programs\CurlingScore
DisableDirPage=yes
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputBaseFilename=CurlingScore-Setup-{#AppVersion}
SetupIconFile={#Stage}\curling.ico
UninstallDisplayIcon={app}\curling.ico
; ultra64 with block threads ran ISCC out of memory on 1.5 GB of files (CI,
; 2026-12-07). max in its own process is a few percent larger and fits.
Compression=lzma2/max
SolidCompression=yes
LZMAUseSeparateProcess=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
WizardStyle=modern
CloseApplications=yes
MinVersion=10.0

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; Flags: unchecked

[Files]
Source: "{#Stage}\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{autoprograms}\Curling Score"; Filename: "{app}\python\pythonw.exe"; \
  Parameters: "-m curling_score.desktop"; WorkingDir: "{app}"; IconFilename: "{app}\curling.ico"
Name: "{autodesktop}\Curling Score"; Filename: "{app}\python\pythonw.exe"; \
  Parameters: "-m curling_score.desktop"; WorkingDir: "{app}"; IconFilename: "{app}\curling.ico"; \
  Tasks: desktopicon

[Run]
Filename: "{app}\python\pythonw.exe"; Parameters: "-m curling_score.desktop"; WorkingDir: "{app}"; \
  Description: "Start Curling Score"; Flags: nowait postinstall skipifsilent

[InstallDelete]
; The app's Python is replaced whole, not overlaid: an install over one that
; something pip-installed into (ultralytics' auto-install, before it was
; turned off) would otherwise keep that package's files.
Type: filesandordirs; Name: "{app}\python"

[UninstallDelete]
; pip's yt-dlp updates and Python's bytecode are not in the install log.
Type: filesandordirs; Name: "{app}\python"

[Code]
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Data: String;
begin
  if CurUninstallStep = usPostUninstall then
  begin
    Data := ExpandConstant('{localappdata}\CurlingScore');
    if DirExists(Data) then
      if MsgBox('Also delete your charts and downloaded videos?' + #13#10 + Data,
                mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
        DelTree(Data, True, True, True);
  end;
end;
