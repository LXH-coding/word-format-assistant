#ifndef AppVersion
  #define AppVersion "0.2.0"
#endif
#ifndef AppExePath
  #define AppExePath SourcePath + "..\dist\word-format-assistant.exe"
#endif
#ifndef OutputDir
  #define OutputDir SourcePath + "..\release"
#endif

[Setup]
AppId={{66300DB3-6EE7-4344-BEC9-A00B53CFF8AE}
AppName=Word 排版助手
AppVersion={#AppVersion}
AppPublisher=LXH
AppPublisherURL=https://github.com/LXH-coding/word-format-assistant
AppSupportURL=https://github.com/LXH-coding/word-format-assistant
AppUpdatesURL=https://github.com/LXH-coding/word-format-assistant
AppVerName=Word 排版助手 {#AppVersion}
VersionInfoCompany=LXH
VersionInfoDescription=Word 排版助手安装程序
VersionInfoProductName=Word 排版助手
VersionInfoVersion={#AppVersion}.0
DefaultDirName={localappdata}\Programs\word-format-assistant
DefaultGroupName=Word 排版助手
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir={#OutputDir}
OutputBaseFilename=word-format-assistant-setup-{#AppVersion}
SetupIconFile={#SourcePath}app.ico
UninstallDisplayIcon={app}\word-format-assistant.exe
UninstallDisplayName=Word 排版助手
Compression=lzma2
SolidCompression=yes
WizardStyle=modern

[Files]
Source: "{#AppExePath}"; DestDir: "{app}"; DestName: "word-format-assistant.exe"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\Word 排版助手"; Filename: "{app}\word-format-assistant.exe"; WorkingDir: "{app}"; IconFilename: "{app}\word-format-assistant.exe"

[Run]
Filename: "{app}\word-format-assistant.exe"; Description: "启动 Word 排版助手"; Flags: nowait postinstall skipifsilent
