; SPDX-License-Identifier: GPL-3.0-only
; Full payload includes corresponding source, notices, examples and manual.
#define AppName "InstrUser_VeloSpectra"
#define AppVersion "1.4.2"
#define AppExe "InstrUser_VeloSpectra.exe"
#ifndef Payload
#define Payload "dist\1.4.2\InstrUser_VeloSpectra"
#endif

[Setup]
AppId={{584B0811-E6C4-4926-9334-459D8C8632F6}
AppName={#AppName}
AppVersion={#AppVersion}
VersionInfoVersion={#AppVersion}.0
VersionInfoProductVersion={#AppVersion}.0
AppVerName={#AppName} {#AppVersion}
AppPublisher=InstrUser_VeloSpectra contributors
AppCopyright=Copyright (C) 2026 InstrUser_VeloSpectra contributors
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
#ifdef TESTLOW
; 只用于自动测试：不要求管理员，装到当前用户目录
PrivilegesRequired=lowest
#else
PrivilegesRequired=admin
#endif
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputDir=dist
OutputBaseFilename=InstrUser_VeloSpectra-Setup-{#AppVersion}
SetupIconFile=InstrUser_VeloSpectra.ico
UninstallDisplayIcon={app}\{#AppExe}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ShowLanguageDialog=yes
LanguageDetectionMethod=uilanguage
CloseApplications=yes

[Languages]
Name: "en"; MessagesFile: "compiler:Default.isl"
Name: "chs"; MessagesFile: "ChineseSimplified.isl"

[CustomMessages]
en.DesktopIcon=Create a desktop shortcut
chs.DesktopIcon=创建桌面快捷方式
en.MoreIcons=Additional icons
chs.MoreIcons=附加图标
en.LaunchProgram=Launch {#AppName}
chs.LaunchProgram=立即运行 {#AppName}
en.RemoveProgram=Uninstall {#AppName}
chs.RemoveProgram=卸载 {#AppName}

[Tasks]
Name: "desktopicon"; Description: "{cm:DesktopIcon}"; GroupDescription: "{cm:MoreIcons}"

[Files]
Source: "{#Payload}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\User Guide (English)"; Filename: "{app}\InstrUser_VeloSpectra User Guide.docx"
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{group}\使用说明书"; Filename: "{app}\InstrUser_VeloSpectra 使用说明书.docx"; Check: FileExists(ExpandConstant('{app}\InstrUser_VeloSpectra 使用说明书.docx'))
Name: "{group}\GPL v3"; Filename: "{app}\LICENSE.txt"
Name: "{group}\{cm:RemoveProgram}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
; 安装完成后可从当前用户会话启动
Filename: "{app}\{#AppExe}"; Description: "{cm:LaunchProgram}"; Flags: nowait postinstall skipifsilent shellexec
