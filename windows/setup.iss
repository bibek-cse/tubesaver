[Setup]
AppId=TubeSaver.Desktop
AppName=TubeSaver
AppVersion=1.0
DefaultDirName={localappdata}\Programs\TubeSaver
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableReadyPage=yes
DisableWelcomePage=yes
DisableFinishedPage=yes
OutputDir=..
OutputBaseFilename=TubeSaver-Setup
Compression=lzma2/fast
SolidCompression=yes
UninstallDisplayIcon={app}\pythonw.exe
[Files]
Source: "..\payload\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion
[Icons]
Name: "{userdesktop}\TubeSaver"; Filename: "{app}\pythonw.exe"; Parameters: """{app}\start.pyw"""; WorkingDir: "{app}"
Name: "{userprograms}\TubeSaver"; Filename: "{app}\pythonw.exe"; Parameters: """{app}\start.pyw"""; WorkingDir: "{app}"
[Run]
Filename: "{app}\pythonw.exe"; Parameters: """{app}\start.pyw"""; WorkingDir: "{app}"; Flags: nowait
