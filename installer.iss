; =====================================================================
;  SoloTalk Zhongkao - Inno Setup installer script
;  Run after build_pyinstaller.bat produces build_pyi\SoloTalkZhongKao
;  Keep this ASCII-safe for the exe paths; Chinese display text only in
;  the [Setup]/AppName etc. values. File MUST be UTF-8 with BOM so Inno
;  renders Chinese correctly.
; =====================================================================

#define MyAppName "SoloTalk 中考版"
#define MyAppVersion "2.8.1"
#define MyAppPublisher "SoloTalk"
#ifndef MyAppExeName
  #define MyAppExeName "SoloTalkZhongKao.exe"
#endif

; 应用目录可由构建方覆盖：优先取 /DSrcDir=<路径>（本地 build_pyinstaller.bat / CI 用），
; 未指定时使用 build_pyi\SoloTalkZhongKao（PyInstaller 产物，最低支持 Windows 7）。
#ifndef SrcDir
  #define SrcDir "build_pyi\SoloTalkZhongKao"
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

[Code]
// =====================================================================
//  卸载选项：可勾选“同时删除用户数据与缓存文件”
//
//  用户数据（不可恢复）：{app}\recordings、{app}\history、solotalk_settings.json
//  缓存/运行残留：{app}\updates、tts_cache、_solo_diag.log、运行期下载的模型组件目录、
//                 %LOCALAPPDATA%\SoloTalk、%TEMP% 下的 solotalk_tts / solotalk_* / solo_mic_*
//
//  交互卸载：在 Inno 自带确认框之前弹出“卸载选项”对话框，复选框默认不勾选（安全默认）。
//  静默卸载（/SILENT、/VERYSILENT）：不弹框，默认保留用户数据。
//
//  另外，卸载开始时（无论是否删除用户数据）都会显式解除 .solo 文件关联、
//  删除桌面快捷方式，见下方「卸载时的外壳清理」。
// =====================================================================
var
  DeleteUserData: Boolean;
  DataDeleteFailed: Boolean;
  PersonalDataPresent: Boolean;

// =====================================================================
//  卸载时的外壳清理：解除 .solo 文件关联 + 删除桌面快捷方式
//
//  [Registry] / [Icons] 里的条目本应由 Inno 按卸载日志删除，但以下情况会残留：
//    · 安装后用户在「更多 → 文件关联」里重新关联过（注册表值被程序改写，
//      与安装日志记录的不一致）；
//    · 安装时没勾选对应任务，或旧版本/管理员安装写到了 HKLM；
//    · 桌面快捷方式被改名、或被“打开方式”写进了 FileExts 选择记录。
//  所以在卸载一开始（usUninstall）显式清理一遍，静默卸载同样生效。
// =====================================================================
const
  ASSOC_PROG_ID = 'SoloTalk.SoloPackage';
  ASSOC_EXT_KEY = 'Software\Classes\.solo';
  ASSOC_PROG_KEY = 'Software\Classes\SoloTalk.SoloPackage';
  ASSOC_FEXT_KEY = 'Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts\.solo';

// 删除整个注册表项（连同子项）；项不存在视为成功
function DeleteRegTree(RootKey: Integer; const SubKey: String): Boolean;
begin
  Result := True;
  if not RegKeyExists(RootKey, SubKey) then
    Exit;
  if not RegDeleteKeyIncludingSubkeys(RootKey, SubKey) then
  begin
    Result := False;
    Log('[关联] 注册表项删除失败: ' + SubKey);
  end;
end;

// 仅当 .solo 默认值仍指向本程序的 ProgID 时才删除，避免误删别的程序的关联；
// 删完值为空则把 .solo 键本身也删掉，不留空壳键。
function RemoveSoloExtValue(RootKey: Integer): Boolean;
var
  Cur: String;
begin
  Result := True;
  if not RegKeyExists(RootKey, ASSOC_EXT_KEY) then
    Exit;
  if RegQueryStringValue(RootKey, ASSOC_EXT_KEY, '', Cur) then
  begin
    if CompareText(Cur, ASSOC_PROG_ID) = 0 then
    begin
      if not RegDeleteValue(RootKey, ASSOC_EXT_KEY, '') then
      begin
        Result := False;
        Log('[关联] 删除 .solo 默认值失败');
        Exit;
      end;
      Log('[关联] 已删除 .solo 默认值');
    end
    else
      Log('[关联] .solo 已指向其它程序，保留默认值: ' + Cur);
  end;
  if Result then
    RegDeleteKeyIfEmpty(RootKey, ASSOC_EXT_KEY);
end;

procedure RemoveFileAssociation;
begin
  // 当前用户：安装器与程序运行期都写在这里（PrivilegesRequired=lowest，HKA 即 HKCU）
  if not RemoveSoloExtValue(HKEY_CURRENT_USER) then
    Log('[关联] 清理 .solo 值未成功');
  if not DeleteRegTree(HKEY_CURRENT_USER, ASSOC_PROG_KEY) then
    Log('[关联] 清理 ProgID 未成功');
  // 资源管理器的「打开方式 / 始终使用此应用」选择记录
  if not DeleteRegTree(HKEY_CURRENT_USER, ASSOC_FEXT_KEY) then
    Log('[关联] 清理 FileExts 记录未成功');

  // HKLM：旧版本或管理员安装可能写在这里，普通权限删不掉就跳过
  RemoveSoloExtValue(HKEY_LOCAL_MACHINE);
  DeleteRegTree(HKEY_LOCAL_MACHINE, ASSOC_PROG_KEY);

  Log('[关联] .solo 文件关联已解除');
end;

function DeleteShortcut(const Path: String): Boolean;
begin
  Result := True;
  if not FileExists(Path) then
    Exit;
  if DeleteFile(Path) then
    Log('[图标] 已删除桌面快捷方式: ' + Path)
  else
  begin
    Result := False;
    Log('[图标] 删除桌面快捷方式失败: ' + Path);
  end;
end;

procedure RemoveDesktopIcons;
var
  Dir: String;
begin
  // 当前用户桌面
  Dir := '';
  try
    Dir := ExpandConstant('{userdesktop}');
  except
  end;
  if Dir = '' then
    Dir := GetEnv('USERPROFILE') + '\Desktop';
  DeleteShortcut(Dir + '\{#MyAppName}.lnk');

  // 公共桌面：管理员安装时快捷方式会放到这里
  Dir := '';
  try
    Dir := ExpandConstant('{commondesktop}');
  except
  end;
  if Dir <> '' then
    DeleteShortcut(Dir + '\{#MyAppName}.lnk');

  // 开始菜单分组（正常情况下由 Inno 删除，这里兜底清掉残留文件夹）
  Dir := '';
  try
    Dir := ExpandConstant('{group}');
  except
  end;
  if (Dir <> '') and DirExists(Dir) then
    DelTree(Dir, True, True, True);
end;

// 计算文件或目录（递归）占用的字节数，不存在返回 0
function PathSize(const Path: String): Int64;
var
  FindRec: TFindRec;
  SearchPath: String;
begin
  Result := 0;
  if DirExists(Path) then
  begin
    SearchPath := Path + '\*';
    if not FindFirst(SearchPath, FindRec) then
      Exit;
    try
      repeat
        if (FindRec.Name <> '.') and (FindRec.Name <> '..') then
        begin
          if (FindRec.Attributes and FILE_ATTRIBUTE_DIRECTORY) <> 0 then
            Result := Result + PathSize(Path + '\' + FindRec.Name)
          else
            Result := Result + Int64(FindRec.SizeHigh) * 4294967296 + FindRec.SizeLow;
        end;
      until not FindNext(FindRec);
    finally
      FindClose(FindRec);
    end;
  end
  else if FileExists(Path) then
  begin
    if FindFirst(Path, FindRec) then
    begin
      Result := Int64(FindRec.SizeHigh) * 4294967296 + FindRec.SizeLow;
      FindClose(FindRec);
    end;
  end;
end;

function FormatSize(B: Int64): String;
begin
  if B >= Int64(1024) * 1024 * 1024 then
    Result := IntToStr(B div (Int64(1024) * 1024 * 1024)) + ' GB'
  else if B >= Int64(1024) * 1024 then
    Result := IntToStr(B div (Int64(1024) * 1024)) + ' MB'
  else if B >= 1024 then
    Result := IntToStr(B div 1024) + ' KB'
  else
    Result := IntToStr(B) + ' B';
end;

function GetTempDir: String;
begin
  Result := GetEnv('TEMP');
  if Result = '' then
    Result := GetEnv('TMP');
end;

function GetLocalAppDataDir: String;
begin
  Result := GetEnv('LOCALAPPDATA');
  if Result = '' then
    Result := ExpandConstant('{userprofile}') + '\AppData\Local';
end;

// %TEMP% 下是否有本程序留下的临时目录/音频缓存（solotalk_*、solo_mic_*.wav）
function HasTempLeftover(const TempDir: String): Boolean;
var
  FindRec: TFindRec;
begin
  Result := False;
  if TempDir = '' then
    Exit;
  if FindFirst(TempDir + '\solotalk_*', FindRec) then
  begin
    Result := True;
    FindClose(FindRec);
  end
  else if FindFirst(TempDir + '\solo_mic_*.wav', FindRec) then
  begin
    Result := True;
    FindClose(FindRec);
  end;
end;

// 是否存在需要提示用户的个人数据/缓存（用于卸载完成后提示保留位置）
function HasPersonalData: Boolean;
var
  AppDir, TempDir: String;
begin
  AppDir := ExpandConstant('{app}');
  TempDir := GetTempDir;
  Result := DirExists(AppDir + '\recordings')
    or DirExists(AppDir + '\history')
    or FileExists(AppDir + '\solotalk_settings.json')
    or DirExists(AppDir + '\updates')
    or DirExists(AppDir + '\tts_cache')
    or FileExists(AppDir + '\_solo_diag.log')
    or DirExists(GetLocalAppDataDir + '\SoloTalk')
    or DirExists(TempDir + '\solotalk_tts')
    or HasTempLeftover(TempDir);
end;

// 勾选“同时删除用户数据与缓存”时预计可释放的空间
function GetDataSize: Int64;
var
  AppDir, TempDir: String;
begin
  AppDir := ExpandConstant('{app}');
  TempDir := GetTempDir;
  Result := PathSize(AppDir + '\recordings')
    + PathSize(AppDir + '\history')
    + PathSize(AppDir + '\solotalk_settings.json')
    + PathSize(AppDir + '\updates')
    + PathSize(AppDir + '\tts_cache')
    + PathSize(AppDir + '\_solo_diag.log')
    + PathSize(AppDir + '\bge-small-en-v1.5')
    + PathSize(AppDir + '\mpv_dll')
    + PathSize(AppDir + '\vosk-model-small-en-us-0.15')
    + PathSize(GetLocalAppDataDir + '\SoloTalk')
    + PathSize(TempDir + '\solotalk_tts');
end;

// 删除单个文件或整个目录；不存在视为成功
function RemoveTarget(const Path: String): Boolean;
begin
  Result := True;
  if DirExists(Path) then
  begin
    if not DelTree(Path, True, True, True) then
      Result := False;
  end
  else if FileExists(Path) then
  begin
    if not DeleteFile(Path) then
      Result := False;
  end;
  if (not Result) or DirExists(Path) or FileExists(Path) then
  begin
    if not Result then
      Log('删除失败（可能被占用或无权限）: ' + Path)
    else begin
      // DelTree/DeleteFile 返回成功但仍有残留（例如只读文件），也记为失败
      Result := False;
      Log('删除不完整: ' + Path);
    end;
  end;
end;

// 按通配符清理 %TEMP% 下本程序的残留（目录递归删除，文件直接删除）
procedure RemoveTempByPattern(const TempDir, Pattern: String);
var
  FindRec: TFindRec;
  FullPath: String;
begin
  if TempDir = '' then
    Exit;
  if not FindFirst(TempDir + '\' + Pattern, FindRec) then
    Exit;
  try
    repeat
      if (FindRec.Name <> '.') and (FindRec.Name <> '..') then
      begin
        FullPath := TempDir + '\' + FindRec.Name;
        if (FindRec.Attributes and FILE_ATTRIBUTE_DIRECTORY) <> 0 then
        begin
          if not DelTree(FullPath, True, True, True) then
            DataDeleteFailed := True;
        end
        else if (not DeleteFile(FullPath)) and FileExists(FullPath) then
          DataDeleteFailed := True;
      end;
    until not FindNext(FindRec);
  finally
    FindClose(FindRec);
  end;
end;

procedure DeleteUserDataAndCache;
var
  AppDir, TempDir: String;
begin
  AppDir := ExpandConstant('{app}');
  TempDir := GetTempDir;
  Log('开始清理用户数据与缓存: ' + AppDir);

  // ---- 用户数据 ----
  if not RemoveTarget(AppDir + '\recordings') then DataDeleteFailed := True;
  if not RemoveTarget(AppDir + '\history') then DataDeleteFailed := True;
  if not RemoveTarget(AppDir + '\solotalk_settings.json') then DataDeleteFailed := True;

  // ---- 缓存、日志、运行期下载的模型/播放组件 ----
  if not RemoveTarget(AppDir + '\updates') then DataDeleteFailed := True;
  if not RemoveTarget(AppDir + '\tts_cache') then DataDeleteFailed := True;
  if not RemoveTarget(AppDir + '\_solo_diag.log') then DataDeleteFailed := True;
  if not RemoveTarget(AppDir + '\bge-small-en-v1.5') then DataDeleteFailed := True;
  if not RemoveTarget(AppDir + '\mpv_dll') then DataDeleteFailed := True;
  if not RemoveTarget(AppDir + '\vosk-model-small-en-us-0.15') then DataDeleteFailed := True;

  // 程序目录不可写时使用的模型缓存目录
  if not RemoveTarget(GetLocalAppDataDir + '\SoloTalk') then DataDeleteFailed := True;

  // 系统临时目录：朗读音频缓存、解压残留、麦克风测试录音、mpv 子进程日志
  if not RemoveTarget(TempDir + '\solotalk_tts') then DataDeleteFailed := True;
  RemoveTempByPattern(TempDir, 'solotalk_*');
  RemoveTempByPattern(TempDir, 'solo_mic_*.wav');

  // 早期版本回退写到用户主目录的诊断日志
  if (GetEnv('USERPROFILE') <> '') and FileExists(GetEnv('USERPROFILE') + '\_solo_diag.log') then
    DeleteFile(GetEnv('USERPROFILE') + '\_solo_diag.log');

  // 数据清完后程序目录若已空，一并移除
  if DirExists(AppDir) then
    RemoveDir(AppDir);

  if DataDeleteFailed then
    Log('用户数据/缓存清理完成，但部分内容未能删除')
  else
    Log('用户数据/缓存已清理');
end;

function InitializeUninstall: Boolean;
var
  Form: TSetupForm;
  TitleLabel, QuestionLabel, DetailLabel, HintLabel: TNewStaticText;
  ChkDelete: TNewCheckBox;
  OkButton, CancelButton: TNewButton;
  TotalSize: Int64;
  BtnWidth: Integer;
begin
  Result := True;
  DeleteUserData := False;
  DataDeleteFailed := False;
  PersonalDataPresent := HasPersonalData;

  // 静默卸载不弹框，默认保留用户数据
  if UninstallSilent then
    Exit;

  TotalSize := GetDataSize;

  // 注意：CreateCustomForm 的宽高按设计像素传入，内部会按系统 DPI / 字体自动缩放，
  // 不能再套 ScaleX/ScaleY，否则会二次放大导致窗口留白过大。
  Form := CreateCustomForm(500, 336, False, True);
  try
    Form.Caption := '卸载 {#MyAppName}';

    TitleLabel := TNewStaticText.Create(Form);
    TitleLabel.Parent := Form;
    TitleLabel.Left := ScaleX(24);
    TitleLabel.Top := ScaleY(18);
    TitleLabel.Width := Form.ClientWidth - ScaleX(48);
    TitleLabel.Height := ScaleY(26);
    TitleLabel.AutoSize := False;
    TitleLabel.Caption := '卸载选项';
    TitleLabel.Font.Size := 12;
    TitleLabel.Font.Style := [fsBold];

    QuestionLabel := TNewStaticText.Create(Form);
    QuestionLabel.Parent := Form;
    QuestionLabel.Left := ScaleX(24);
    QuestionLabel.Top := ScaleY(52);
    QuestionLabel.Width := Form.ClientWidth - ScaleX(48);
    QuestionLabel.Height := ScaleY(22);
    QuestionLabel.AutoSize := False;
    QuestionLabel.Caption := '卸载 {#MyAppName} 时，是否同时删除用户数据与缓存？';

    ChkDelete := TNewCheckBox.Create(Form);
    ChkDelete.Parent := Form;
    ChkDelete.Left := ScaleX(24);
    ChkDelete.Top := ScaleY(86);
    ChkDelete.Width := Form.ClientWidth - ScaleX(48);
    ChkDelete.Height := ScaleY(24);
    ChkDelete.Checked := False;
    if TotalSize > 0 then
      ChkDelete.Caption := '同时删除用户数据与缓存文件（约 ' + FormatSize(TotalSize) + '）'
    else
      ChkDelete.Caption := '同时删除用户数据与缓存文件';

    DetailLabel := TNewStaticText.Create(Form);
    DetailLabel.Parent := Form;
    DetailLabel.Left := ScaleX(46);
    DetailLabel.Top := ScaleY(118);
    DetailLabel.Width := Form.ClientWidth - ScaleX(70);
    DetailLabel.Height := ScaleY(118);
    DetailLabel.AutoSize := False;
    DetailLabel.WordWrap := True;
    DetailLabel.Caption :=
      '勾选后将删除：' + #13#10 +
      '· 历史记录与练习进度（history）' + #13#10 +
      '· 练习/模考录音、思维导图副本（recordings）' + #13#10 +
      '· 用户设置（solotalk_settings.json）' + #13#10 +
      '· 更新安装包缓存（updates）与朗读音频缓存' + #13#10 +
      '· 诊断日志，以及运行中下载的模型/播放组件缓存';

    HintLabel := TNewStaticText.Create(Form);
    HintLabel.Parent := Form;
    HintLabel.Left := ScaleX(24);
    HintLabel.Top := ScaleY(244);
    HintLabel.Width := Form.ClientWidth - ScaleX(48);
    HintLabel.Height := ScaleY(36);
    HintLabel.AutoSize := False;
    HintLabel.WordWrap := True;
    HintLabel.Caption := '不勾选则只卸载程序，个人数据会保留，重新安装后可继续使用；' +
      '勾选后删除的数据无法恢复。';

    OkButton := TNewButton.Create(Form);
    OkButton.Parent := Form;
    OkButton.Caption := '继续卸载';
    OkButton.Top := Form.ClientHeight - ScaleY(27 + 14);
    OkButton.Height := ScaleY(27);
    OkButton.ModalResult := mrOk;
    OkButton.Default := True;

    CancelButton := TNewButton.Create(Form);
    CancelButton.Parent := Form;
    CancelButton.Caption := '取消';
    CancelButton.Top := Form.ClientHeight - ScaleY(27 + 14);
    CancelButton.Height := ScaleY(27);
    CancelButton.ModalResult := mrCancel;
    CancelButton.Cancel := True;

    BtnWidth := Form.CalculateButtonWidth([OkButton.Caption, CancelButton.Caption]);
    OkButton.Width := BtnWidth;
    CancelButton.Width := BtnWidth;
    CancelButton.Left := Form.ClientWidth - ScaleX(24) - BtnWidth;
    OkButton.Left := CancelButton.Left - ScaleX(8) - BtnWidth;

    Form.ActiveControl := OkButton;

    if Form.ShowModal() <> mrOk then
      Result := False
    else
      DeleteUserData := ChkDelete.Checked;
  finally
    Form.Free;
  end;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  AppDir: String;
begin
  if CurUninstallStep = usUninstall then
  begin
    // 卸载一开始就解除文件关联、删除桌面图标（与是否删除用户数据无关）
    RemoveFileAssociation;
    RemoveDesktopIcons;
  end
  else if CurUninstallStep = usPostUninstall then
  begin
    if DeleteUserData then
      DeleteUserDataAndCache;
  end
  else if CurUninstallStep = usDone then
  begin
    if UninstallSilent then
      Exit;
    AppDir := ExpandConstant('{app}');
    if DataDeleteFailed then
      MsgBox('部分用户数据或缓存未能删除（可能正被其他程序占用）。' + #13#10#13#10 +
        '请手动检查并清理以下目录：' + #13#10 + AppDir,
        mbError, MB_OK)
    else if PersonalDataPresent and (not DeleteUserData) then
      MsgBox('已保留用户数据与缓存（如有），位置：' + #13#10 + AppDir + #13#10#13#10 +
        '如以后不再需要，可手动删除该目录。', mbInformation, MB_OK);
  end;
end;