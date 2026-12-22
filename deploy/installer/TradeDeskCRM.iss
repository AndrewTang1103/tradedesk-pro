; 外贸工作台 Pro (TradeDesk CRM) · Windows 标准商业安装包编译脚本 (Inno Setup 6)
#define MyAppName "外贸工作台 Pro"
#define MyAppVersion "7.2.4"
#define MyAppPublisher "TradeDesk Commercial Edition"
#define MyAppExeName "外贸工作台.exe"

[Setup]
AppId={{7A9B4C1E-28F0-4E35-8D11-9F3C74E2A700}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={localappdata}\TradeDeskCRM
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
OutputDir=..\..\dist\releases
OutputBaseFilename=外贸工作台-Pro-v7.2.2-Windows-x64-Setup
SetupIconFile=..\..\tradedesk_app.ico
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest

[Languages]
Name: "chinesesimp"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "在桌面创建「外贸工作台 Pro」快捷方式"; GroupDescription: "桌面与启动项:"
Name: "autostart"; Description: "Windows 开机自动启动工作台（适合团队服务器/主机）"; GroupDescription: "桌面与启动项:"; Flags: unchecked

[Files]
Source: "..\..\dist\外贸工作台Pro\外贸工作台.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\..\dist\外贸工作台Pro\_internal\*"; DestDir: "{app}\_internal"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\..\config.json"; DestDir: "{app}"; Flags: onlyifdoesntexist
Source: "..\..\logo.ico"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\..\tradedesk_app.ico"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\..\web\*"; DestDir: "{app}\web"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\..\assets\26DWBXT-1.pdf"; DestDir: "{app}\assets"; Flags: ignoreversion
Source: "..\..\assets\duowei_logo.png"; DestDir: "{app}\assets"; Flags: ignoreversion
Source: "..\..\assets\app_icon_1024.png"; DestDir: "{app}\assets"; Flags: ignoreversion
Source: "..\..\assets\app_icon.svg"; DestDir: "{app}\assets"; Flags: ignoreversion
Source: "..\..\assets\renders\*"; DestDir: "{app}\assets\renders"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\..\capabilities.json"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\..\reply_templates.json"; DestDir: "{app}"; Flags: ignoreversion

[Dirs]
Name: "{app}\data"

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\tradedesk_app.ico"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\tradedesk_app.ico"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "TradeDeskCRM"; ValueData: """{app}\{#MyAppExeName}"""; Flags: uninsdeletevalue; Tasks: autostart

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "立即启动「外贸工作台 Pro」完成企业初始化"; Flags: nowait postinstall skipifsilent
