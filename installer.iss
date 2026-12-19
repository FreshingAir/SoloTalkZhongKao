; =====================================================================
;  SoloTalk Zhongkao - Inno Setup installer script
;  Run after build_nuitka.bat produces build\main.dist
;  Keep this ASCII-safe for the exe paths; Chinese display text only in
;  the [Setup]/AppName etc. values. File MUST be UTF-8 with BOM so Inno
;  renders Chinese correctly.
; =====================================================================

#define MyAppName "SoloTalk 中考版"
#define MyAppVersion "2.8"
#define MyAppPublisher "SoloTalk"
#ifndef MyAppExeName
  #define MyAppExeName "SoloTalkZhongKao.exe"
#endif

; 应用目录可由构建方覆盖：优先取 /DSrcDir=<路径>（PyInstaller / CI 用），
; 未指定时自动识别：有 build\main.dist（Nuitka）就用它，否则用 build_pyi\SoloTalkZhongKao（PyInstaller），
; 都没有则报错提示先构建。
#ifndef SrcDir
  #if FileExists("build\main.dist\SoloTalkZhongKao.exe")
    #define SrcDir "build\main.dist"
  #elif FileExists("build_pyi_win7\SoloTalkZhongKao-Win7\SoloTalkZhongKao-Win7.exe")
    #define SrcDir "build_pyi_win7\SoloTalkZhongKao-Win7"
  #elif FileExists("build_pyi\SoloTalkZhongKao\SoloTalkZhongKao.exe")
    #define SrcDir "build_pyi\SoloTalkZhongKao"
  #else
    #define SrcDir "build\main.dist"
  #endif
#endif

[Setup]
AppId={{B7D9E3A1-5C42-4F2E-84C0-3D9A21E8F0B4}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={userpf}\{#MyAppName}
DefaultGroupName={#MyAppName}
UninstallDisplayIcon={app}\{#MyAppExeName}
OutputDir=installer
#ifndef OutBase
  #define OutBase "{#MyAppName}-Setup"
#endif
OutputBaseFilename={#OutBase}
Compression=lzma2
SolidCompression=yes
ArchitecturesAllowed=x64
ArchitecturesInstallIn64BitMode=x64
PrivilegesRequired=lowest
DisableDirPage=auto
SetupIconFile=icon.ico
DisableProgramGroupPage=yes
ChangesAssociations=yes

[Languages]
; 简体中文安装向导界面。语言文件随脚本放在同一目录（Inno Setup 6.5.0+ 官方翻译）。
Name: "chinesesimplified"; MessagesFile: "ChineseSimplified.isl"

[Files]
Source: "{#SrcDir}\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion
; 程序图标：源码运行时文件关联指向安装目录下的 icon.ico
Source: "icon.ico"; DestDir: "{app}"; Flags: ignoreversion skipifsourcedoesntexist

[InstallDelete]
Type: filesandordirs; Name: "{app}\tts_cache"

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"
Name: "{group}\卸载 {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式"; GroupDescription: "附加任务："
Name: "fileassoc"; Description: "将 .solo 题目包关联到 {#MyAppName}"; GroupDescription: "附加任务："

[Registry]
; .solo -> SoloTalk.SoloPackage；只写当前用户（PrivilegesRequired=lowest 时 HKA 即 HKCU）
Root: HKA; Subkey: "Software\Classes\.solo"; ValueType: string; ValueName: ""; ValueData: "SoloTalk.SoloPackage"; Flags: uninsdeletevalue; Tasks: fileassoc
Root: HKA; Subkey: "Software\Classes\SoloTalk.SoloPackage"; ValueType: string; ValueName: ""; ValueData: "SoloTalk 题目包"; Flags: uninsdeletekey; Tasks: fileassoc
Root: HKA; Subkey: "Software\Classes\SoloTalk.SoloPackage\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: """{app}\{#MyAppExeName}"",0"; Tasks: fileassoc
Root: HKA; Subkey: "Software\Classes\SoloTalk.SoloPackage\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#MyAppExeName}"" ""%1"""; Tasks: fileassoc

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "立即运行 {#MyAppName}"; Flags: nowait postinstall skipifsilent